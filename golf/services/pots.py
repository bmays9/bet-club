# golf/services/pots.py
"""
Rollover pots.

When nobody picks the tournament winner, the missed cut fines become a pot (or
join the pot that tournament was playing for). The group's creator chooses
which later tournament plays for which pot.

Who can win a pot: anyone who has already entered a tournament that paid into
it or played for it. A player's first tournament with a pot only counts for
that tournament's fines. Every such entry is a GolfPotContribution row, with
amount 0 if the player paid nothing in.
"""

from datetime import timedelta
from decimal import Decimal

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from bank.services import GOLF_REFUND_PREFIX, apply_batch
from golf.models import GolfGame, GolfPot, GolfPotContribution, RolloverPot


class PotError(Exception):
    """A pot change that isn't allowed. The message is shown to the user."""


def can_manage_pots(user, group):
    """The only place that decides who may assign, record and refund pots."""
    return user.id == group.created_by_id


# ---------------------------------------------
# Reading
# ---------------------------------------------

def import_old_pot(group):
    """
    Move money from the group's old single RolloverPot into a GolfPot.

    This runs when pots are read, not in a migration, because the live site can
    still be running the old code after the migration. The old balance is
    cleared so that both versions can never pay out the same money.
    """
    if not RolloverPot.objects.filter(group=group, balance__gt=0).exists():
        return
    with transaction.atomic():
        old = RolloverPot.objects.select_for_update().get(group=group)
        if old.balance > 0:
            GolfPot.objects.create(
                group=group, source_event=old.last_event,
                balance=old.balance, unrecorded=old.balance,
            )
            old.balance = Decimal("0.00")
            old.save()


def get_open_pots(group):
    """The group's unwon pots, oldest first."""
    import_old_pot(group)
    return list(
        GolfPot.objects.filter(group=group, status=GolfPot.Status.OPEN)
        .select_related("source_event").order_by("created_at", "id")
    )


def get_pot_game(pot):
    """The unfinished game that is playing for this pot, or None."""
    from golf.utils import GIVE_UP_AFTER_DAYS

    now = timezone.now()
    return (
        pot.games
        # Leave out games that can no longer settle: never drafted before the
        # start, or still unfinished long after the end
        .filter(
            Q(status=GolfGame.Status.OPEN, event__start_date__gt=now)
            | Q(
                status__in=[GolfGame.Status.DRAFTING, GolfGame.Status.ACTIVE],
                event__end_date__gte=now - timedelta(days=GIVE_UP_AFTER_DAYS),
            )
        )
        .select_related("event")
        .first()
    )


def get_eligible_ids(pot):
    """Ids of the users who can win the whole pot."""
    return set(pot.contributions.values_list("user_id", flat=True))


def describe_pot_for_game(game, viewer):
    """What the game pages say about the pot this game plays for, or None."""
    pot = game.pot
    if (
        pot is None or pot.status != GolfPot.Status.OPEN
        or game.status == GolfGame.Status.FINISHED
    ):
        return None
    eligible = get_eligible_ids(pot)
    players = [e.user for e in game.game_entries.select_related("user")]
    return {
        "pot": pot,
        "viewer_can_win": viewer.id in eligible,
        "can_win": [p for p in players if p.id in eligible],
        "fines_only": [p for p in players if p.id not in eligible],
    }


# ---------------------------------------------
# Changes made by the group's creator
# ---------------------------------------------

def _lock_open_pot(pot_id, group):
    pot = (
        GolfPot.objects.select_for_update()
        .filter(id=pot_id, group=group, status=GolfPot.Status.OPEN).first()
    )
    if pot is None:
        raise PotError("That pot is no longer open.")
    return pot


def can_choose_pot(game):
    """The pot can change until the draft starts."""
    return game.status == GolfGame.Status.OPEN and timezone.now() < game.event.start_date


@transaction.atomic
def assign_pot(game, pot_id):
    """Make this game play for a pot, or for none if pot_id is None."""
    if not can_choose_pot(game):
        raise PotError("The pot can only be changed while the game is open for entries.")
    pot = None
    if pot_id is not None:
        pot = _lock_open_pot(pot_id, game.group)
        if pot.unrecorded > 0:
            raise PotError(f"Record who paid into the {pot.name} first.")
        other = get_pot_game(pot)
        if other and other != game:
            raise PotError(f"The {pot.name} is already in {other.event.name}.")
        # Any other game still holding it can no longer settle
        pot.games.exclude(id=game.id).exclude(
            status=GolfGame.Status.FINISHED
        ).update(pot=None)
    # The status filter stops a change landing just after the draft starts
    if not GolfGame.objects.filter(
        id=game.id, status=GolfGame.Status.OPEN
    ).update(pot=pot):
        raise PotError("The pot can only be changed while the game is open for entries.")
    return pot


@transaction.atomic
def record_contributors(pot_id, group, amounts):
    """
    Say who paid into a pot carried over from before contributors were tracked.
    amounts: user -> what they paid, 0 for someone who entered without a fine.
    """
    pot = _lock_open_pot(pot_id, group)
    if pot.unrecorded <= 0:
        raise PotError("Who paid into this pot is already recorded.")
    total = sum(amounts.values(), Decimal("0.00"))
    if total != pot.unrecorded:
        raise PotError(
            f"The amounts add up to £{total:.2f}, but they need to add up to "
            f"£{pot.unrecorded:.2f}."
        )
    GolfPotContribution.objects.bulk_create(
        GolfPotContribution(pot=pot, user=user, amount=amount)
        for user, amount in amounts.items()
    )
    pot.unrecorded = Decimal("0.00")
    pot.save(update_fields=["unrecorded"])
    return pot


@transaction.atomic
def refund_pot(pot_id, group, refunded_by):
    """Close a pot nobody will win and give each player back what they paid in."""
    pot = _lock_open_pot(pot_id, group)
    if pot.unrecorded > 0:
        raise PotError(f"Record who paid into the {pot.name} first.")
    game = get_pot_game(pot)
    if game:
        raise PotError(
            f"The {pot.name} is in {game.event.name}, so it can't be refunded now."
        )
    paid = {}
    for row in pot.contributions.filter(amount__gt=0).select_related("user"):
        paid[row.user] = paid.get(row.user, Decimal("0.00")) + row.amount
    if sum(paid.values()) != pot.balance:
        raise PotError("The recorded payments don't match the pot, so nothing was refunded.")
    apply_batch(
        group=group, winners=list(paid), amounts=paid, prize_pool=pot.balance,
        description=f"{GOLF_REFUND_PREFIX} - {pot.name}",
    )
    _close(pot, GolfPot.Status.REFUNDED, f"Refunded by {refunded_by.username}")
    return pot


def _close(pot, status, outcome):
    pot.status = status
    pot.outcome = outcome[:255]
    pot.closed_at = timezone.now()
    pot.save(update_fields=["status", "outcome", "closed_at"])


# ---------------------------------------------
# Settlement (called inside settle_game's transaction)
# ---------------------------------------------

def lock_pot_for_settlement(game):
    if game.pot_id is None:
        return None
    return (
        GolfPot.objects.select_for_update()
        .filter(id=game.pot_id, status=GolfPot.Status.OPEN).first()
    )


def update_pot_after_game(game, pot, fines_by_user, somebody_won, pot_winners):
    """
    pot: the pot this game played for, or None.
    somebody_won: True if anyone picked the winner, so the fines are paid out.
    pot_winners: the winners who were also able to win the pot.
    """
    if pot_winners:
        names = ", ".join(u.username for u in pot_winners)
        _close(pot, GolfPot.Status.WON, f"Won by {names} at {game.event}")
        return
    fines = Decimal("0.00") if somebody_won else sum(fines_by_user.values())
    if pot is None:
        if fines <= 0:
            return
        pot = GolfPot.objects.create(group=game.group, source_event=game.event)
    # Everyone who entered can win this pot from their next tournament
    GolfPotContribution.objects.bulk_create(
        GolfPotContribution(
            pot=pot, game=game, user=user,
            amount=Decimal("0.00") if somebody_won else amount,
        )
        for user, amount in fines_by_user.items()
    )
    pot.balance += fines
    pot.save(update_fields=["balance"])


# ---------------------------------------------
# The Golf pots page
# ---------------------------------------------

def describe_pots(group):
    """Every pot in the group with its players and history: open first, then newest."""
    import_old_pot(group)
    pots = list(
        GolfPot.objects.filter(group=group)
        .select_related("source_event")
        .prefetch_related("contributions__user", "contributions__game__event")
        .order_by("-created_at", "-id")
    )
    pots.sort(key=lambda p: p.status != GolfPot.Status.OPEN)
    for pot in pots:
        players, tournaments = {}, {}
        for row in sorted(pot.contributions.all(), key=lambda r: r.id):
            players[row.user] = players.get(row.user, Decimal("0.00")) + row.amount
            step = tournaments.setdefault(row.game_id, {
                "name": str(row.game.event) if row.game else "Before contributors were tracked",
                "added": Decimal("0.00"), "players": 0,
            })
            step["added"] += row.amount
            step["players"] += 1
        pot.players = sorted(
            players.items(), key=lambda p: (-p[1], p[0].username.lower())
        )
        pot.history = list(tournaments.values())
        pot.current_game = get_pot_game(pot) if pot.is_open else None
    return pots
