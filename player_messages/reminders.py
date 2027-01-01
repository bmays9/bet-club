"""
What is on now in a player's groups, worked out from the games each time a page
is shown. Nothing is stored, so a reminder goes as soon as it is dealt with.
The only thing saved is which ones a player has dismissed.

Each Reminder is one of three kinds:
  DO      waiting for this player, who can't get rid of it without doing it
          (unless it has a dismiss label)
  INVITE  a game they could join. They can dismiss it
  ON      a game they are in, with nothing to do. Only the home page lists these
"""
import logging
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta

from django.db.models import Count, Max, Min, Q
from django.urls import reverse
from django.utils import timezone
from django.utils.formats import date_format

from bank.models import RealMoneyPayment
from fpl.models import FplLeague, FplTeam
from golf.models import DraftSlot, GolfGame, GolfPot
from lms.models import LMSGame, LMSPick, LMSRound
from lms.services.pick_resolution import last_pick_time
from score_predict.models import GameInstance, GameTemplate
from season.models import DraftSlotSeason, Game

from .models import DismissedReminder

logger = logging.getLogger(__name__)

DO, INVITE, ON = "do", "invite", "on"
FPL_NOTICE = timedelta(hours=24)
FPL_SITES = {
    "main": "https://fantasy.premierleague.com/",
    "draft": "https://draft.premierleague.com/",
}


@dataclass
class Reminder:
    kind: str
    key: str
    icon: str
    title: str
    detail: str
    button: str
    url: str
    group: object
    due: datetime = None
    dismiss: str = ""       # label of the button that hides it
    external: bool = False
    # Pages that already say this themselves
    shown_on: list = field(default_factory=list)

    @property
    def urgency(self):
        """Nearest deadline first. Someone waiting counts as due in a day."""
        return self.kind != DO, self.due or timezone.now() + timedelta(days=1)

    @property
    def soon(self):
        return bool(self.due) and self.due - timezone.now() < timedelta(days=1)


def _when(moment):
    """today at 12:30, tomorrow at 12:30, Sat 9 Jan at 12:30"""
    local = timezone.localtime(moment)
    days = (local.date() - timezone.localdate()).days
    day = {0: "today", 1: "tomorrow"}.get(days) or date_format(local, "D j M")
    return f"{day} at {local:%H:%M}"


# ---------------------------------------------
# One function for each game. groups: {id: group}
# ---------------------------------------------

def _payments(user, groups, now):
    for payment in RealMoneyPayment.objects.filter(
        group__in=groups, receiver=user, status=RealMoneyPayment.STATUS_PENDING,
    ).select_related("payer"):
        home = reverse("index")
        yield Reminder(
            DO, f"payment:{payment.id}", "cup", "Payment to confirm",
            f"{payment.payer.username} says they paid you £{payment.amount:.2f}.",
            "Check it", f"{home}?group={payment.group_id}", groups[payment.group_id],
        )


def _scores(user, groups, now):
    # The same period as the Score Predict page shows
    today = timezone.localdate()
    period = (
        GameTemplate.objects.filter(Q(start_date__gte=today) | Q(end_date__gte=today))
        .order_by("start_date").first()
    )
    if not period:
        return
    matches = period.fixture_set.exclude(status_code__in=[60, 90]).aggregate(
        count=Count("id"), first=Min("date"))
    games = {g.group_id: g for g in GameInstance.objects.filter(template=period, group__in=groups)}
    entered = set(
        GameInstance.objects.filter(template=period, group__in=groups, players=user)
        .values_list("group_id", flat=True)
    )
    page = reverse("scores")
    for group in groups.values():
        if group.id in entered:
            yield Reminder(
                ON, f"scores:{period.id}:{group.id}", "ball", "Score Predict",
                "Your picks are in.", "See picks",
                reverse("game_detail", args=[games[group.id].id]), group,
            )
        elif matches["first"] and matches["first"] > now:
            yield Reminder(
                INVITE, f"scores:{period.id}:{group.id}", "ball", "Score Predict",
                f"{matches['count']} match{'' if matches['count'] == 1 else 'es'} to predict. Closes {_when(matches['first'])}.",
                "Enter scores", page, group, due=matches["first"],
                dismiss="Not this time", shown_on=[page],
            )


def _lms(user, groups, now):
    games = list(
        LMSGame.objects.filter(group__in=groups, active=True)
        .prefetch_related("rounds", "entries").order_by("created_at")
    )
    current = {}
    for game in games:
        rounds = [r for r in game.rounds.all() if not r.completed]
        if rounds:
            current[game.id] = min(rounds, key=lambda r: r.round_number)
    if not current:
        return
    round_ids = [r.id for r in current.values()]
    picked = set(
        LMSPick.objects.filter(round__in=round_ids, entry__user=user)
        .values_list("round_id", flat=True)
    )
    # A match can move after the round is made, so the matches decide
    kick_offs = {
        r.id: (r.first, r.last) for r in LMSRound.objects.filter(id__in=round_ids)
        .annotate(first=Min("fixtures__date"), last=Max("fixtures__date"))
    }
    for game in games:
        round_obj = current.get(game.id)
        entry = next((e for e in game.entries.all() if e.user_id == user.id), None)
        if not round_obj or (entry and not entry.alive):
            continue
        first, last = kick_offs[round_obj.id]
        first, last = first or round_obj.start_date, last_pick_time(round_obj, last)
        league, number = game.get_league_display(), round_obj.round_number
        group = groups[game.group_id]
        page = reverse("lms_game_detail", args=[game.id])
        pick_page = reverse("lms_pick", args=[game.id, round_obj.id])
        pages = [page, pick_page]
        if entry is None:
            if number == 1 and now < first:
                yield Reminder(
                    INVITE, f"lms:{game.id}", "man", "Last Man Standing",
                    f"New {league} game. Join before it starts {_when(first)}.",
                    "Join and pick", pick_page, group, due=first,
                    dismiss="Not this time", shown_on=pages,
                )
        elif round_obj.id in picked:
            yield Reminder(
                ON, f"lms:{game.id}", "man", "Last Man Standing",
                f"{league}, round {number}. Your pick is in.", "See game", page, group,
            )
        elif game.deadline_mode == LMSGame.DEADLINE_FIRST_GAME and now < first:
            yield Reminder(
                DO, f"lms:{round_obj.id}", "man", "Last Man Standing",
                f"Pick your {league} team for round {number}. Closes {_when(first)}.",
                "Make pick", pick_page, group, due=first, shown_on=pages,
            )
        elif game.deadline_mode != LMSGame.DEADLINE_FIRST_GAME and now < last:
            # With this deadline a team can be picked until it kicks off
            yield Reminder(
                DO, f"lms:{round_obj.id}", "man", "Last Man Standing",
                f"Pick your {league} team for round {number}. "
                f"{'The first' if now < first else 'The last'} match starts "
                f"{_when(first if now < first else last)}.",
                "Make pick", pick_page, group, due=first if now < first else last,
                shown_on=pages,
            )


def _golf(user, groups, now):
    games = GolfGame.objects.filter(group__in=groups).exclude(
        status=GolfGame.Status.FINISHED
    ).select_related("event").prefetch_related("game_entries").order_by("event__start_date")
    for game in games:
        event, group = game.event, groups[game.group_id]
        players = [e.user_id for e in game.game_entries.all()]
        mine = user.id in players
        page = reverse("golf_game_detail", args=[game.id])

        if game.status == GolfGame.Status.OPEN:
            # After this the page no longer lets a draft start
            closes = timezone.make_aware(datetime.combine(event.start_date.date(), time.min))
            if now >= closes:
                continue
            if not mine:
                yield Reminder(
                    INVITE, f"golf:{game.id}", "flag", "Golf",
                    f"{event.name}. Join before the draft, {_when(event.draft_opens)}."
                    if now < event.draft_opens else
                    f"{event.name}. You can still join until the draft starts.",
                    "See game", page, group, due=max(event.draft_opens, now),
                    dismiss="Not this time", shown_on=[page],
                )
            elif (
                user.id == game.created_by_id and now >= event.draft_opens and len(players) > 1
            ):
                yield Reminder(
                    DO, f"golf-start:{game.id}", "flag", "Golf",
                    f"{event.name}. Start the draft today: without one, the game is off.",
                    "Start draft", page, group, due=closes, shown_on=[page],
                )
            else:
                yield Reminder(
                    ON, f"golf:{game.id}", "flag", "Golf",
                    f"{event.name}. You're in. The draft can start {_when(event.draft_opens)}."
                    if now < event.draft_opens else
                    f"{event.name}. You're in. Waiting for the draft to start.",
                    "See game", page, group,
                )
        elif game.status == GolfGame.Status.DRAFTING:
            turn = mine and DraftSlot.objects.filter(
                game=game, game_entry__user=user, completed=False,
                opens_at__lte=now, closes_at__gt=now,
            ).first()
            if turn:
                yield Reminder(
                    DO, f"golf-pick:{turn.id}", "flag", "Golf",
                    f"{event.name}. It's your turn in the draft, until "
                    f"{timezone.localtime(turn.closes_at):%H:%M}.",
                    "Pick a golfer", page, group, due=turn.closes_at, shown_on=[page],
                )
            elif mine:
                yield Reminder(ON, f"golf:{game.id}", "flag", "Golf",
                               f"{event.name}. The draft is on.", "See draft", page, group)
        elif mine:
            yield Reminder(
                ON, f"golf:{game.id}", "flag", "Golf", f"{event.name}. Play is under way."
                if now >= event.start_date else f"{event.name}. Your team is set.",
                "See scores" if now >= event.start_date else "See teams",
                reverse("golf_leaderboard", args=[game.id]), group,
            )

    for pot in GolfPot.objects.filter(
        group__in=groups, group__created_by=user,
        status=GolfPot.Status.OPEN, unrecorded__gt=0,
    ).select_related("source_event"):
        page = reverse("golf_pots")
        yield Reminder(
            DO, f"golf-pot:{pot.id}", "flag", "Golf",
            f"Say who paid into the {pot.name}, so it can be played for.",
            "Open pots", f"{page}?group={pot.group_id}", groups[pot.group_id],
            shown_on=[page],
        )


def _season(user, groups, now):
    games = Game.objects.filter(
        group__in=groups, status__in=[Game.Status.OPEN, Game.Status.DRAFT]
    ).prefetch_related("players").order_by("created_at")
    for game in games:
        group = groups[game.group_id]
        players = [p.user_id for p in game.players.all()]
        page = reverse("season_overall")
        link = f"{page}?group={group.id}"
        if game.status == Game.Status.OPEN:
            if user.id not in players:
                yield Reminder(
                    INVITE, f"season:{game.id}", "cup", "Season",
                    f"{game.name} is open to join."
                    + (f" The draft is {_when(game.draft_date)}."
                       if game.draft_date and game.draft_date > now else ""),
                    "See game", link, group, due=game.draft_date,
                    dismiss="Not this time", shown_on=[page],
                )
            elif (
                user.id == game.created_by_id and len(players) > 1
                and game.draft_date and now >= game.draft_date
            ):
                order = reverse("season_manage_draft_order", args=[game.id])
                yield Reminder(
                    DO, f"season-start:{game.id}", "cup", "Season",
                    f"{game.name}. It's time to start the draft.",
                    "Start draft", order, group, shown_on=[order],
                )
            continue
        if user.id not in players:
            continue
        # Whoever owns the first slot not yet used picks next
        slot = (
            DraftSlotSeason.objects.filter(draft__game=game, completed=False)
            .order_by("pick_number").select_related("player_game__user").first()
        )
        draft = reverse("season_draft", args=[game.id])
        if slot and slot.player_game.user_id == user.id:
            yield Reminder(
                DO, f"season-pick:{slot.id}", "cup", "Season",
                f"{game.name}. It's your turn in the draft.",
                "Pick a team", draft, group, shown_on=[draft],
            )
        elif slot:
            yield Reminder(
                ON, f"season:{game.id}", "cup", "Season",
                f"{game.name}. Waiting for {slot.player_game.user.username} to pick.",
                "See draft", draft, group,
            )


def _fantasy(user, groups, now):
    """A day's notice of the FPL deadline. FPL doesn't say who has set a team."""
    shown = {}
    for league in FplLeague.objects.filter(group__in=groups).order_by("chosen_at", "id"):
        shown[league.group_id, league.kind] = league
    due = {
        league.id: league for league in shown.values()
        if league.next_deadline and now < league.next_deadline <= now + FPL_NOTICE
        and not league.season_over and not league.replaced
    }
    if not due:
        return
    seen = set()  # a league can be in more than one group
    for team in FplTeam.objects.filter(league__in=due, user=user).order_by("id"):
        league = due[team.league_id]
        if (league.kind, team.entry_id) in seen:
            continue
        seen.add((league.kind, team.entry_id))
        name = "draft" if league.kind == "draft" else "main"
        yield Reminder(
            DO, f"fantasy:{league.kind}:{league.next_deadline:%Y%m%d%H%M}", "ball", "Fantasy",
            f"Check your team in the {name} game. The deadline is {_when(league.next_deadline)}.",
            "Open FPL", FPL_SITES[league.kind], groups[league.group_id],
            due=league.next_deadline, dismiss="Done", external=True,
        )


GAMES = (_payments, _scores, _lms, _golf, _season, _fantasy)


# ---------------------------------------------
# For the pages
# ---------------------------------------------

def get_reminders(user):
    """Everything on now in all the player's groups, the most urgent first."""
    groups = {group.id: group for group in user.joined_groups.all()}
    if not groups:
        return []
    now = timezone.now()
    found = []
    for game in GAMES:
        try:
            found += game(user, groups, now)
        except Exception:
            # This runs on every page: one game's fault must not take them all down
            logger.exception("Reminders failed: %s", game.__name__)
    dismissed = set()
    if any(r.dismiss for r in found):
        dismissed = set(DismissedReminder.objects.filter(
            user=user, key__in=[r.key for r in found if r.dismiss]
        ).values_list("key", flat=True))
    kept = []
    for reminder in found:
        if reminder.dismiss and reminder.key in dismissed:
            if reminder.kind == DO:
                continue
            # A game they said no to is still listed on the home page
            reminder.kind, reminder.dismiss = ON, ""
        kept.append(reminder)
    return sorted(kept, key=lambda r: r.urgency)


def reminders_for(request):
    """get_reminders(), worked out once for each page."""
    if not hasattr(request, "_reminders"):
        request._reminders = get_reminders(request.user)
    return request._reminders
