# season/services/scoring.py
"""Points and games played, worked out from picks and saved league tables."""
from decimal import Decimal

from season.models import Handicap, PickType, PlayerPick, StandingsRow

PENNY = Decimal("0.01")


def _load(game, batches):
    """(picks, handicaps, rows) for a game. batches: league id -> batch."""
    picks = list(
        PlayerPick.objects.filter(game_league__game=game)
        .select_related("game_league__league", "team")
    )
    handicaps = {
        (h.game_league_id, h.team_id): h.points
        for h in Handicap.objects.filter(game_league__game=game)
    }
    rows = {
        (r.batch.league_id, r.team_id): r
        for r in StandingsRow.objects.filter(
            batch__in=[b for b in batches.values() if b]
        ).select_related("batch")
    }
    return picks, handicaps, rows


def _pick_score(pick, row, handicaps):
    """
    (points, games played) one pick adds to its player's total.
    Teams to lose count against the player, for points and for games.
    """
    points = Decimal(row.pure_points)
    if pick.pick_type == PickType.LOSE:
        return -points, -row.played
    if pick.pick_type == PickType.HANDICAP:
        handicap = handicaps.get((pick.game_league_id, pick.team_id), 0)
        points += Decimal(handicap) * row.played / pick.game_league.league.season_games
    return points, row.played


def get_pick_scores(game, batches, since=None):
    """
    What every picked team adds to its player's total:
    [{"pick", "points", "played"}], both negative for teams to lose.

    batches and since map league id -> StandingsBatch. With since, only what
    happened between the two tables is counted.
    """
    picks, handicaps, rows = _load(game, batches)
    start_rows = _load(game, since)[2] if since else {}

    found = []
    for pick in picks:
        key = (pick.game_league.league_id, pick.team_id)
        row = rows.get(key)
        if not row:
            continue
        points, played = _pick_score(pick, row, handicaps)

        start = start_rows.get(key)
        # A start table with more games played belongs to last season
        if start and start.played <= row.played:
            start_points, start_played = _pick_score(pick, start, handicaps)
            points -= start_points
            played -= start_played
        found.append({"pick": pick, "points": points.quantize(PENNY), "played": played})
    return found


def get_scores(game, batches, since=None):
    """
    Each player's points and games played, per league:
    {player_game_id: {league_id: {"points": Decimal, "played": int}}}
    """
    scores = {}
    for score in get_pick_scores(game, batches, since):
        pick = score["pick"]
        entry = scores.setdefault(pick.player_game_id, {}).setdefault(
            pick.game_league.league_id, {"points": Decimal("0.00"), "played": 0}
        )
        entry["points"] += score["points"]
        entry["played"] += score["played"]
    return scores


def add_up_leagues(scores):
    """{player_game_id: {"points", "played"}} from get_scores()."""
    return {
        pg_id: {
            "points": sum((e["points"] for e in leagues.values()), Decimal("0")),
            "played": sum(e["played"] for e in leagues.values()),
        }
        for pg_id, leagues in scores.items()
    }


def get_league_places(scores):
    """{player_game_id: {league_id: place}} from get_scores(). Ties share a place."""
    by_league = {}
    for leagues in scores.values():
        for league_id, entry in leagues.items():
            by_league.setdefault(league_id, []).append(entry["points"])
    return {
        pg_id: {
            league_id: 1 + sum(p > entry["points"] for p in by_league[league_id])
            for league_id, entry in leagues.items()
        }
        for pg_id, leagues in scores.items()
    }


def get_team_scores(game, batches):
    """
    Every picked team with its games played and the points used to rank it:
    [{"pick", "points", "played"}]

    Handicap teams get their handicap in proportion to games played. Teams
    picked to win or lose have Premier League points scaled up from 38 games
    to 46, so they compare with the other leagues.
    """
    picks, handicaps, rows = _load(game, batches)
    teams = []
    for pick in picks:
        league = pick.game_league.league
        row = rows.get((league.id, pick.team_id))
        if not row:
            continue
        points, _ = _pick_score(pick, row, handicaps)
        points = abs(points) if pick.pick_type == PickType.LOSE else points
        if pick.pick_type != PickType.HANDICAP and league.name == "Premier League":
            points = points * 46 / 38
        teams.append({
            "pick": pick, "points": points.quantize(PENNY), "played": row.played,
        })
    return teams


def split_money(total, ways):
    """Split an amount equally to the penny. Odd pennies go to the first shares."""
    pennies = int((abs(total) / PENNY).to_integral_value())
    sign = -1 if total < 0 else 1
    return [
        sign * PENNY * (pennies // ways + (1 if i < pennies % ways else 0))
        for i in range(ways)
    ]
