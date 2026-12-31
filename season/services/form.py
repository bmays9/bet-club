# season/services/form.py
"""
Form tables, and the spacing of the leaderboards.

The season and month come from the saved league tables. The last 7 days and the
last 5 games come from match results, because tables aren't saved every week.
Points are counted as everywhere else: handicap teams get their share of the
handicap for each game, and teams to lose count against the player.
"""
from collections import defaultdict
from datetime import timedelta
from decimal import Decimal
from types import SimpleNamespace

from django.db.models import Q
from django.utils import timezone

from score_predict.models import Fixture
from season.models import Game, PickType, StandingsBatch, StandingsRow
from season.services.monthly import FINISHED, current_month_picks
from season.services.scoring import PENNY, _load, _pick_score, get_pick_scores

LAST_GAMES = 5
# Longest season the points chart covers
HISTORY_WEEKS = 46
WEEK = timedelta(days=7)
# No team goes this long without playing five games during a season
LOOK_BACK = timedelta(days=120)

# Leaderboards are this many rows tall, and more only if there are more players
LADDER_ROWS = 17


def spread(points, rows=LADDER_ROWS, high=None, low=None):
    """
    Where to put each of these points totals (best first) on a ladder with this
    many rows: 0 is the top row, rows - 1 the bottom one. The gaps match the
    gaps in points, except that rows are moved apart if they would overlap.
    """
    if not points:
        return []
    high = points[0] if high is None else high
    low = points[-1] if low is None else low
    span = high - low
    places = []
    for p in points:
        place = float((high - p) / span) * (rows - 1) if span else 0
        places.append(max(place, places[-1] + 1) if places else place)
    last = len(places) - 1
    return [round(min(p, rows - 1 - (last - i)), 2) for i, p in enumerate(places)]


def ladder_rows(count):
    return max(LADDER_ROWS, count)


def _recent_matches(picks, batches):
    """{team id: [match, ...]}, newest first, for matches the tables include."""
    now = timezone.now()
    teams = {}
    wanted = Q()
    for pick in picks:
        league = pick.game_league.league
        batch = batches.get(league.id)
        if batch:
            teams[(league.tournament_id, pick.team.name)] = pick.team_id
            wanted |= Q(
                league_id=league.tournament_id, date__lte=batch.taken_at,
                date__gte=min(batch.taken_at, now) - LOOK_BACK,
            )
    found = defaultdict(list)
    if not teams:
        return found
    for match in Fixture.objects.filter(
        wanted, status_code=FINISHED,
        home_score__isnull=False, away_score__isnull=False,
    ).order_by("-date", "-id"):
        for name, opponent, scored, conceded, at_home in (
            (match.home_team, match.away_team, match.home_score, match.away_score, True),
            (match.away_team, match.home_team, match.away_score, match.home_score, False),
        ):
            team_id = teams.get((match.league_id, name))
            if team_id:
                result = "W" if scored > conceded else "D" if scored == conceded else "L"
                found[team_id].append({
                    "date": match.date, "opponent": opponent, "at_home": at_home,
                    "scored": scored, "conceded": conceded, "result": result,
                    "points": {"W": 3, "D": 1, "L": 0}[result],
                })
    return found


def _score_matches(pick, matches, handicaps):
    row = SimpleNamespace(
        pure_points=sum(m["points"] for m in matches), played=len(matches)
    )
    points, played = _pick_score(pick, row, handicaps)
    return {
        "pick": pick, "points": points.quantize(PENNY), "played": played,
        "matches": matches,
    }


def match_form(game, batches):
    """
    (last 7 days, last 5 games) from match results, each like
    get_pick_scores() with the "matches" that were counted.
    """
    picks, handicaps, rows = _load(game, batches)
    matches = _recent_matches(picks, batches)
    week_ago = timezone.now() - WEEK
    week, last = [], []
    for pick in picks:
        row = rows.get((pick.game_league.league_id, pick.team_id))
        if not row:
            continue
        played = matches[pick.team_id]
        week.append(_score_matches(
            pick, [m for m in played if m["date"] >= week_ago], handicaps))
        # Early in the season, don't go back into the last one
        last.append(_score_matches(
            pick, played[:min(LAST_GAMES, row.played)], handicaps))
    return week, last


def form_table(player_games, pick_scores):
    """One row per player from pick scores: teams for, teams against, total."""
    rows = {
        pg.id: {
            "player_game": pg, "won_played": 0, "won_points": Decimal("0.00"),
            "lost_played": 0, "lost_points": Decimal("0.00"),
        }
        for pg in player_games
    }
    for score in pick_scores:
        row = rows.get(score["pick"].player_game_id)
        if row is None:
            continue
        side = "lost" if score["pick"].pick_type == PickType.LOSE else "won"
        row[f"{side}_played"] += abs(score["played"])
        row[f"{side}_points"] += score["points"]
    for row in rows.values():
        row["played"] = row["won_played"] - row["lost_played"]
        row["total"] = row["won_points"] + row["lost_points"]
        row["per_game"] = row["total"] / row["played"] if row["played"] > 0 else None
    return sorted(
        rows.values(),
        key=lambda r: (-r["total"], r["player_game"].user.username.lower()),
    )


def ranking_points(score):
    """
    What a team's recent games are worth when ranking teams against each other.
    A team to lose counts the points it dropped, so losing all five ranks level
    with a team to win winning all five.
    """
    if score["pick"].pick_type == PickType.LOSE:
        return 3 * abs(score["played"]) + score["points"]  # points is negative
    return score["points"]


def places_gained(season, week):
    """
    Places each player has gained (or lost, if negative) in the last 7 days:
    {player game id: places}. season and week are form tables. Empty if nobody
    had played before then.
    """
    recent = {r["player_game"].id: r for r in week}
    before = {}
    any_played = False
    for row in season:
        last = recent[row["player_game"].id]
        before[row["player_game"].id] = row["total"] - last["total"]
        any_played |= row["won_played"] > last["won_played"]
    if not any_played:
        return {}

    def place(points, everyone):
        return 1 + sum(p > points for p in everyone)

    now = {r["player_game"].id: r["total"] for r in season}
    return {
        pg_id: place(before[pg_id], before.values()) - place(now[pg_id], now.values())
        for pg_id in now
    }


def points_history(game, batches):
    """
    Every player's points week by week, oldest first, from the saved tables:
    (dates, {player game id: [points, ...]}). Weeks count back from the latest
    table. Empty until there are two weeks to compare.
    """
    picks, handicaps, rows = _load(game, batches)
    leagues = {p.game_league.league_id for p in picks} & set(batches)
    if not leagues:
        return [], {}
    latest = max(batches[i].taken_at for i in leagues)
    dates = [latest - WEEK * k for k in range(HISTORY_WEEKS)]

    tables = defaultdict(list)  # league id -> [(taken_at, batch id)], newest first
    for league_id, taken_at, batch_id in StandingsBatch.objects.filter(
        league_id__in=leagues, taken_at__lte=latest,
    ).order_by("-taken_at").values_list("league_id", "taken_at", "id"):
        tables[league_id].append((taken_at, batch_id))
    chosen = {
        (league_id, k): next((b for taken, b in found if taken <= day), None)
        for league_id, found in tables.items() for k, day in enumerate(dates)
    }
    saved = {
        (batch_id, team_id): SimpleNamespace(pure_points=3 * wins + draws, played=played)
        for batch_id, team_id, wins, draws, played in StandingsRow.objects.filter(
            batch_id__in={b for b in chosen.values() if b},
            team_id__in={p.team_id for p in picks},
        ).values_list("batch_id", "team_id", "wins", "draws", "played")
    }

    history = defaultdict(lambda: [Decimal("0.00")] * len(dates))
    played_by = [0] * len(dates)
    for pick in picks:
        league_id = pick.game_league.league_id
        after = None
        for k in range(len(dates)):
            row = saved.get((chosen.get((league_id, k)), pick.team_id))
            # More games than a week later means it's last season's table
            if not row or (after is not None and row.played > after):
                break
            after = row.played
            played_by[k] += row.played
            points, _ = _pick_score(pick, row, handicaps)
            history[pick.player_game_id][k] += points.quantize(PENNY)

    weeks = sum(1 for played in played_by if played)
    if weeks < 2:
        return [], {}
    weeks = min(weeks + 1, len(dates))  # start from nil
    return dates[:weeks][::-1], {
        pg_id: points[:weeks][::-1] for pg_id, points in history.items()
    }


def form_tables(game, player_games, batches):
    """The form tables for the main page: [{"title", "note", "rows"}]."""
    week, last = match_form(game, batches)
    tables = [
        ("Season", "", get_pick_scores(game, batches)),
        (f"Last {LAST_GAMES} games", "Each team's latest games", last),
    ]
    # A finished game has no current week or month
    if game.status != Game.Status.FINISHED:
        tables[1:1] = [
            ("Week", "The last 7 days", week),
            ("Month", f"{timezone.localdate():%B} so far",
             current_month_picks(game, batches)),
        ]
    return [
        {"title": title, "note": note, "rows": form_table(player_games, scores)}
        for title, note, scores in tables
    ]
