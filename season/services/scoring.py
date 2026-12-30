# season/services/scoring.py
"""Points and games played, worked out from picks and saved league tables."""
from decimal import Decimal

from season.models import Handicap, PickType, PlayerPick, StandingsRow

PENNY = Decimal("0.01")


def _load(game, batches):
    """(picks, handicaps, rows) for a game. batches: league id -> batch."""
    picks = list(
        PlayerPick.objects.filter(game_league__game=game)
        .select_related("game_league__league")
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


def get_scores(game, batches, since=None):
    """
    Each player's points and games played, per league:
    {player_game_id: {league_id: {"points": Decimal, "played": int}}}

    batches and since map league id -> StandingsBatch. With since, only what
    happened between the two tables is counted.
    """
    picks, handicaps, rows = _load(game, batches)
    start_rows = _load(game, since)[2] if since else {}

    scores = {}
    for pick in picks:
        league_id = pick.game_league.league_id
        row = rows.get((league_id, pick.team_id))
        if not row:
            continue
        points, played = _pick_score(pick, row, handicaps)

        start = start_rows.get((league_id, pick.team_id))
        # A start table with more games played belongs to last season
        if start and start.played <= row.played:
            start_points, start_played = _pick_score(pick, start, handicaps)
            points -= start_points
            played -= start_played

        entry = scores.setdefault(pick.player_game_id, {}).setdefault(
            league_id, {"points": Decimal("0"), "played": 0}
        )
        entry["points"] += points
        entry["played"] += played

    for leagues in scores.values():
        for entry in leagues.values():
            entry["points"] = entry["points"].quantize(PENNY)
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
