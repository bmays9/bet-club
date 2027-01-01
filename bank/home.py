"""
What the top of the home page says: where the player stands, everyone on a line
in order of balance, and the games that are waiting for them. Only reads.
"""
from django.db.models import Count, Min, Q
from django.urls import reverse
from django.utils import timezone
from django.utils.formats import date_format

from golf.models import DraftSlot, GolfGame
from lms.models import LMSGame
from score_predict.models import GameTemplate
from season.models import DraftSlotSeason, Game


def standing(balances, user):
    """How the player's balance compares, or None if they have none yet."""
    me = next((b for b in balances if b.user_id == user.id), None)
    if me is None:
        return None
    others = [b for b in balances if b is not me]
    level = [b for b in others if b.balance == me.balance]
    ahead = [b for b in others if b.balance > me.balance]
    found = {"place": 1 + len(ahead), "tied": bool(level), "alone": not others}
    if ahead:
        best = max(b.balance for b in ahead)
        leaders = [b.user.username for b in ahead if b.balance == best]
        found["gap"] = best - me.balance
        found["rival"] = leaders[0] if len(leaders) == 1 else "the leaders"
    elif others and not level:
        found["gap"] = me.balance - max(b.balance for b in others)
        found["rival"] = max(others, key=lambda b: b.balance).user.username
    return found


def _places(values, low, high, count):
    """
    Where each value (lowest first) goes on the line, in percent. True to scale
    between low and high, except that circles are moved apart where they would
    overlap. count is how many circles fit side by side.
    """
    width = max(count, len(values))
    edge = 50 / width
    step = 100 / width
    span = float(high - low)
    spots = [
        edge + (float(v - low) / span * (100 - step) if span else (100 - step) / 2)
        for v in values
    ]
    # Groups of touching circles, each centred on where its members belong
    groups = []
    for spot in spots:
        groups.append([spot, 1])
        while len(groups) > 1:
            (a, n), (b, m) = groups[-2], groups[-1]
            if b - a >= (n + m) / 2 * step:
                break
            groups[-2:] = [[(a * n + b * m) / (n + m), n + m]]
        # Groups at the ends stay on the line
        centre, n = groups[-1]
        groups[-1][0] = max(centre, n / 2 * step)
    placed = [
        centre + (i - (n - 1) / 2) * step for centre, n in groups for i in range(n)
    ]
    # Moving a group away from the start can push it over the next one or the end
    for i in range(1, len(placed)):
        placed[i] = max(placed[i], placed[i - 1] + step)
    last = len(placed) - 1
    return [round(min(p, 100 - edge - (last - i) * step), 2) for i, p in enumerate(placed)]


def _zero(values, places, low, high, count):
    """Where nought goes, or None if a player's circle would cover it."""
    if not low < 0 < high:
        return None
    step = 100 / max(count, len(values))
    spot = step / 2 + float(-low) / float(high - low) * (100 - step)
    below = max(p for v, p in zip(values, places) if v < 0)
    above = min(p for v, p in zip(values, places) if v >= 0)
    if spot - below < 0.6 * step or above - spot < 0.6 * step:
        return None
    return round(spot, 2)


def money_line(balances, user):
    """Everyone's place on the line, for wide screens (x) and phones (xs)."""
    rows = sorted(balances, key=lambda b: b.balance)
    if len(rows) < 2:
        return None
    values = [b.balance for b in rows]
    low, high = values[0], values[-1]
    wide, phone = (_places(values, low, high, n) for n in (13, 6))
    return {
        "players": [
            {"user": b.user, "balance": b.balance, "me": b.user_id == user.id, "x": x, "xs": xs}
            for b, x, xs in zip(rows, wide, phone)
        ],
        "zero": _zero(values, wide, low, high, 13),
        "zero_phone": _zero(values, phone, low, high, 6),
    }


def _when(moment):
    return date_format(timezone.localtime(moment), "D j M, H:i")


def your_turn(user, group):
    """
    The group's games that are on now, the ones waiting for this player first.
    Each: icon, title, detail, button, url, and waiting (True if it needs them).
    """
    now = timezone.now()
    items = []

    def add(icon, title, detail, button, url, waiting=True):
        items.append({"icon": icon, "title": title, "detail": detail,
                      "button": button, "url": url, "waiting": waiting})

    # Score Predict: the same period as its own page shows
    today = timezone.localdate()
    period = (
        GameTemplate.objects.filter(Q(start_date__gte=today) | Q(end_date__gte=today))
        .order_by("start_date").first()
    )
    if period:
        matches = period.fixture_set.exclude(status_code__in=[60, 90]).aggregate(
            count=Count("id"), first=Min("date"))
        game = period.instances.filter(group=group).first()
        entered = game and game.players.filter(id=user.id).exists()
        if entered:
            add("ball", "Score Predict", "Your picks are in.", "See picks",
                reverse("game_detail", args=[game.id]), waiting=False)
        elif matches["first"] and matches["first"] > now:
            add("ball", "Score Predict",
                f"{matches['count']} fixtures, first kick-off {_when(matches['first'])}.",
                "Enter scores", reverse("scores"))

    # Last Man Standing
    for game in LMSGame.objects.filter(group=group, active=True).prefetch_related(
        "rounds", "entries"
    ).order_by("created_at"):
        entry = next((e for e in game.entries.all() if e.user_id == user.id), None)
        rounds = sorted((r for r in game.rounds.all() if not r.completed),
                        key=lambda r: r.round_number)
        current = rounds[0] if rounds else None
        if not current or (entry and not entry.alive):
            continue
        name = game.get_league_display()
        # With the later deadline a round stays open until its last match starts
        closed = now >= current.start_date and (
            game.deadline_mode == LMSGame.DEADLINE_FIRST_GAME or now >= current.end_date
        )
        if entry is None:
            if current.round_number == 1 and now < current.start_date:
                add("man", "Last Man Standing",
                    f"New {name} game, round 1 starts {_when(current.start_date)}.",
                    "Join and pick", reverse("lms_pick", args=[game.id, current.id]))
        elif entry.picks.filter(round=current).exists():
            add("man", "Last Man Standing",
                f"{name}, round {current.round_number}. Your pick is in.",
                "See game", reverse("lms_game_detail", args=[game.id]), waiting=False)
        elif not closed:
            add("man", "Last Man Standing",
                f"{name}, round {current.round_number}. You haven't picked. "
                f"First kick-off {_when(current.start_date)}.",
                "Make pick", reverse("lms_pick", args=[game.id, current.id]))

    # Golf
    for game in GolfGame.objects.filter(group=group).exclude(
        status=GolfGame.Status.FINISHED
    ).select_related("event").order_by("event__start_date"):
        mine = game.game_entries.filter(user=user).exists()
        detail = reverse("golf_game_detail", args=[game.id])
        if game.status == GolfGame.Status.OPEN:
            if not mine and now < game.event.start_date:
                add("flag", "Golf", f"{game.event.name}. Entries close {_when(game.event.draft_opens)}.",
                    "See game", detail)
        elif game.status == GolfGame.Status.DRAFTING:
            turn = mine and DraftSlot.objects.filter(
                game=game, game_entry__user=user, completed=False,
                opens_at__lte=now, closes_at__gt=now,
            ).first()
            if turn:
                add("flag", "Golf", f"{game.event.name}. Your pick closes at "
                    f"{timezone.localtime(turn.closes_at):%H:%M}.", "Pick a golfer", detail)
            elif mine:
                add("flag", "Golf", f"{game.event.name}. The draft is on.",
                    "See draft", detail, waiting=False)
        elif mine:
            add("flag", "Golf", f"{game.event.name}. Play is under way.", "See scores",
                reverse("golf_leaderboard", args=[game.id]), waiting=False)

    # Season draft: whoever owns the first slot not yet used picks next
    for game in Game.objects.filter(group=group, status=Game.Status.DRAFT, players__user=user):
        slot = (
            DraftSlotSeason.objects.filter(draft__game=game, completed=False)
            .order_by("pick_number").select_related("player_game").first()
        )
        if slot and slot.player_game.user_id == user.id:
            add("cup", "Season", f"{game.name}. It's your turn in the draft.",
                "Pick a team", reverse("season_draft", args=[game.id]))

    return sorted(items, key=lambda item: not item["waiting"])


def home_context(user, group, balances):
    """Extra context for the home page."""
    balances = list(balances)
    return {
        "standing": standing(balances, user),
        "line": money_line(balances, user),
        "turns": your_turn(user, group),
    }
