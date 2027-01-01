# fpl/services.py
import logging
from collections import Counter
from datetime import timedelta
from decimal import Decimal, ROUND_DOWN

from django.db import transaction
from django.utils import timezone

from bank.services import apply_batch
from bet_club.ui import PLAYER_COLOURS, member_looks
from player_messages import news
from season.templatetags.dict_extras import ordinal

from .api import FplError, fetch_league
from .models import FplLeague, FplScore, FplTeam, FplTransfer

logger = logging.getLogger(__name__)

PLAYING_INTERVAL = timedelta(hours=1)
# Between gameweeks only draft signings can change
QUIET_INTERVAL = timedelta(hours=12)
LAST_GAMES = 5


# -------------------------------------------------------
# Fetching and saving
# -------------------------------------------------------

def current_leagues(group):
    """{kind: league}: the league of each kind the group chose last."""
    return {league.kind: league for league in group.fpl_leagues.order_by("chosen_at", "id")}


@transaction.atomic
def save_league(group, kind, fpl_id, data, league=None):
    """Save what fetch_league returned. Teams keep the user they're matched to."""
    if league is None:
        league, _ = FplLeague.objects.get_or_create(
            group=group, kind=kind, fpl_id=fpl_id, fpl_created=data["created"],
            defaults={"name": data["name"]},
        )
    elif league.fpl_created != data["created"]:
        # A new season's league with the same id. Keep what we have.
        league.replaced = True
        league.save(update_fields=["replaced"])
        return league

    for field in ("name", "start_event", "event", "event_finished", "next_deadline", "season_over"):
        setattr(league, field, data[field])
    league.updated_at = league.checked_at = timezone.now()
    league.save(update_fields=[
        "name", "start_event", "event", "event_finished", "next_deadline",
        "season_over", "updated_at", "checked_at",
    ])

    for row in data["teams"]:
        team, _ = FplTeam.objects.update_or_create(
            league=league, entry_id=row["entry_id"],
            defaults={k: row[k] for k in ("name", "manager", "rank", "last_rank", "total")},
        )
        FplScore.objects.bulk_create(
            [FplScore(team=team, event=event, points=points)
             for event, points in row["scores"].items()],
            update_conflicts=True, unique_fields=["team", "event"], update_fields=["points"],
        )
        FplTransfer.objects.bulk_create(
            [FplTransfer(team=team, made_at=made_at, event=event, player_in=new, player_out=old)
             for made_at, event, new, old in row["transfers"]],
            ignore_conflicts=True,
        )
    # Somebody left the league
    league.teams.exclude(entry_id__in=[row["entry_id"] for row in data["teams"]]).delete()
    return league


def refresh(league):
    return save_league(
        league.group, league.kind, league.fpl_id,
        fetch_league(league.kind, league.fpl_id), league=league,
    )


def is_due(league, now):
    if league.season_over or league.replaced:
        return False
    if league.checked_at is None:
        return True
    playing = league.event and not league.event_finished
    started = league.next_deadline and now >= league.next_deadline
    return now - league.checked_at >= (PLAYING_INTERVAL if playing or started else QUIET_INTERVAL)


def maybe_update_fpl():
    """Called every few minutes. Fetches each league shown on the site when due."""
    now = timezone.now()
    shown = {}
    for league in FplLeague.objects.select_related("group").order_by("chosen_at", "id"):
        shown[league.group_id, league.kind] = league
    for league in shown.values():
        if not is_due(league, now):
            continue
        # Claim it first: several servers share the database, and a failed
        # call should wait for the next interval
        claimed = FplLeague.objects.filter(
            pk=league.pk, checked_at=league.checked_at,
        ) if league.checked_at else FplLeague.objects.filter(pk=league.pk, checked_at=None)
        if not claimed.update(checked_at=now):
            continue
        try:
            league = refresh(league)
            print(f"[FPL] updated {league.name}")
            report_gameweek(league)
            settle(league)
        except FplError as e:
            print(f"[FPL] {league.name} not updated: {e}")
        except Exception:
            logger.exception("[FPL] %s not updated", league.name)


def report_gameweek(league):
    """News once a gameweek is finished: the best score, and any new leader."""
    if league.replaced or not league.event_finished:
        return
    teams = list(league.teams.select_related("user").prefetch_related("scores"))
    week = {
        team: s.points for team in teams for s in team.scores.all() if s.event == league.event
    }
    placed = [team for team in teams if team.rank]
    if not week or not placed:
        return

    def people(found):
        return [team.user or team.manager for team in found]

    points = max(week.values())
    first = min(team.rank for team in placed)
    leaders = [team for team in placed if team.rank == first]
    news.fantasy_gameweek(
        league, league.event, people(t for t in week if week[t] == points), points,
        people(leaders), leaders[0].total,
    )


# -------------------------------------------------------
# What the page shows
# -------------------------------------------------------

def colours(leagues):
    """
    {manager: colour}: one person has the same colour in both games. Members
    keep the colour they have on the rest of the site, if there's one for each.
    """
    teams = [team for league in leagues for team in league.teams.all()]
    managers = sorted({team.manager for team in teams}, key=str.lower)
    looks = member_looks(leagues[0].group) if leagues else {}
    members = {
        team.manager: looks[team.user_id][0] for team in teams if team.user_id in looks
    }
    free = [c for c in range(1, PLAYER_COLOURS + 1) if c not in members.values()]
    others = [manager for manager in managers if manager not in members]
    if len(set(members.values())) < len(members) or len(others) > len(free):
        return {manager: 1 + i % PLAYER_COLOURS for i, manager in enumerate(managers)}
    return members | dict(zip(others, free))


def headline(table):
    """The user's place in a league, in a few words. None if they aren't in it."""
    rows = table["rows"]
    me = next((row for row in rows if row["me"]), None)
    if not me or len(rows) < 2 or not table["weeks"]:
        return None
    others = [row for row in rows if row is not me]
    top = max(others, key=lambda row: row["team"].total)
    gap = me["team"].total - top["team"].total
    points = f"{abs(gap)} point{'' if abs(gap) == 1 else 's'}"
    if me["team"].rank == 1:
        return f"You lead by {points}" if gap > 0 else "You are level on points at the top"
    place = f"{'joint ' if me['tied'] else ''}{ordinal(me['team'].rank)}"
    name = top["team"].user.username if top["team"].user else top["team"].manager
    return f"You are {place}, {points} behind {name}"


def money(league, teams):
    """
    The best placed team wins, and every other team pays it the stake. Only
    teams matched to a user count: others neither pay nor win.
    Returns (amount won, winning teams, {team id: gain or loss}).
    """
    players = [team for team in teams if team.user_id]
    if not players:
        return Decimal("0"), [], {}
    best = min(team.rank for team in players)
    leaders = [team for team in players if team.rank == best]
    pot = league.stake * (len(players) - len(leaders))
    share = (pot / len(leaders)).quantize(Decimal("0.01"), rounding=ROUND_DOWN)
    return pot, leaders, {
        team.id: share if team in leaders else -league.stake for team in players
    }


def settle(league):
    """
    Once the season is over, each losing player pays the winner. Runs after
    every fetch and every change to the matching, and pays only once.
    """
    with transaction.atomic():
        league = FplLeague.objects.select_for_update().get(pk=league.pk)
        if not league.season_over or league.settled_at:
            return False
        teams = list(league.teams.select_related("user"))
        pot, leaders, _ = money(league, teams)
        losers = [team.user for team in teams if team.user_id and team not in leaders]
        if not pot:
            return False
        league.settled_at = timezone.now()
        league.save(update_fields=["settled_at"])
        apply_batch(
            group=league.group,
            entrants=losers, charges={user: league.stake for user in losers},
            winners=[team.user for team in leaders], prize_pool=pot,
            description=f"Fantasy Premier League - {league.get_kind_display()} game",
        )
        news.fantasy_won(league, [team.user for team in leaders], pot)
    return True


def build_table(league, teams, team_colours, user):
    """Rows for the league table, with the scores of the last few gameweeks."""
    weeks = sorted({s.event for t in teams for s in t.scores.all()})[-LAST_GAMES:]
    pot, leaders, nets = money(league, teams)
    ties = Counter(team.rank for team in teams)
    rows = []
    for team in teams:
        scores = {s.event: s.points for s in team.scores.all()}
        rows.append({
            "team": team,
            "colour": team_colours[team.manager],
            "me": team.user_id == user.id,
            "tied": ties[team.rank] > 1,
            # Up is positive. FPL gives 0 before there is a last place
            "moved": team.last_rank - team.rank if team.last_rank else 0,
            "scores": [scores.get(week) for week in weeks],
            "form": sum(scores.get(week, 0) for week in weeks),
            "net": nets.get(team.id),
            "net_size": abs(nets.get(team.id, 0)),
        })
    # The best score of each gameweek is picked out
    best = [max((r["scores"][i] for r in rows if r["scores"][i] is not None), default=None)
            for i in range(len(weeks))]
    for row in rows:
        row["scores"] = [
            {"points": points, "best": points is not None and points == best[i]}
            for i, points in enumerate(row["scores"])
        ]
    return {"weeks": weeks, "rows": rows, "pot": pot, "leaders": leaders}


def build_history(league, teams, team_colours, user):
    """
    Data for static/js/season/chart.js, or None before the second gameweek.
    FPL doesn't give past places, so they come from the running totals.
    """
    weeks = sorted({
        s.event for t in teams for s in t.scores.all() if s.event >= league.start_event
    })
    if len(weeks) < 2:
        return None
    totals = {}
    for team in teams:
        scores = {s.event: s.points for s in team.scores.all()}
        running, totals[team.id] = 0, []
        for week in weeks:
            running += scores.get(week, 0)
            totals[team.id].append(running)
    return {
        "dates": [f"GW{week}" for week in weeks],
        "decimals": 0,
        "players": [
            {
                "name": team.user.username if team.user else team.manager,
                "colour": team_colours[team.manager],
                "me": team.user_id == user.id,
                "points": totals[team.id],
                "places": [
                    1 + sum(other[i] > totals[team.id][i] for other in totals.values())
                    for i in range(len(weeks))
                ],
            }
            for team in teams
        ],
    }


def build_transfers(teams, team_colours):
    """One row for each team and gameweek, newest first."""
    rows = {}
    for team in teams:
        for t in team.transfers.all():  # newest first
            row = rows.setdefault((team.id, t.event), {
                "team": team, "colour": team_colours[team.manager],
                "event": t.event, "latest": t.made_at, "moves": [],
            })
            row["moves"].append(t)
    return sorted(rows.values(), key=lambda r: (r["event"], r["latest"]), reverse=True)


# -------------------------------------------------------
# Matching teams to users
# -------------------------------------------------------

def suggest_users(league, members):
    """
    {team id: user id} for teams without a user: whoever has the same manager's
    name in the group's other leagues, or the only member with that first name.
    """
    taken = {t.user_id for t in league.teams.all() if t.user_id}
    known = dict(
        FplTeam.objects.filter(league__group=league.group, user__in=members)
        .exclude(league=league).values_list("manager", "user_id")
    )
    suggestions = {}
    for team in league.teams.all():
        if team.user_id:
            continue
        guess = known.get(team.manager)
        if guess is None and team.manager:
            first = team.manager.split()[0].lower()
            same = [m.id for m in members
                    if m.username.lower().startswith(first) or m.first_name.lower() == first]
            guess = same[0] if len(same) == 1 else None
        if guess and guess not in taken:
            suggestions[team.id] = guess
            taken.add(guess)
    return suggestions
