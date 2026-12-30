# season/services/month_tables.py
"""
Rebuild a league table for the end of a month when none was saved in time.

It is worked out twice from the saved match results: forwards from the last
table before the gap and backwards from the first table after it. It is only
used if both give the same answer for every team that somebody picked.
"""
from datetime import timedelta

from django.db import transaction

from score_predict.models import Fixture
from season.models import PlayerPick, StandingsBatch, StandingsRow
from season.services.monthly import (
    FINISHED, MATCH_LENGTH, _month_fixtures, _start_of, month_end_table, next_month,
)

FIELDS = ("played", "wins", "draws", "losses", "goals_for", "goals_against")


class CannotRebuild(Exception):
    """The table can't be worked out for certain. The message says why."""


def _results(league, since, before):
    """{team name: [played, wins, draws, losses, for, against]} between two times."""
    found = {}
    for match in Fixture.objects.filter(
        league_id=league.tournament_id, status_code=FINISHED,
        date__gte=since, date__lt=before,
        home_score__isnull=False, away_score__isnull=False,
    ):
        for team, scored, conceded in (
            (match.home_team, match.home_score, match.away_score),
            (match.away_team, match.away_score, match.home_score),
        ):
            result = (1, scored > conceded, scored == conceded, scored < conceded,
                      scored, conceded)
            total = found.setdefault(team, [0] * 6)
            found[team] = [a + int(b) for a, b in zip(total, result)]
    return found


def rebuild_month_end_table(league, month):
    """
    Save the league's table as it stood at the end of a month.
    Returns the new StandingsBatch, or None if a good one already exists.
    """
    before, complete = month_end_table(league, month)
    if complete:
        return None

    month_end = _start_of(next_month(month))
    after = (
        StandingsBatch.objects.filter(league=league, taken_at__gte=month_end)
        .order_by("taken_at").first()
    )
    if not before or not after:
        raise CannotRebuild("there must be a saved table on both sides of the gap")

    added = _results(league, before.taken_at - MATCH_LENGTH, month_end)
    removed = _results(league, month_end, after.taken_at - MATCH_LENGTH)
    start = {r.team_id: r for r in before.rows.all()}
    picked = set(
        PlayerPick.objects.filter(game_league__league=league)
        .values_list("team_id", flat=True)
    )

    rows, unsure = [], []
    for row in after.rows.select_related("team"):
        name = row.team.name
        backwards = [
            getattr(row, f) - n for f, n in zip(FIELDS, removed.get(name, [0] * 6))
        ]
        old = start.get(row.team_id)
        forwards = old and [
            getattr(old, f) + n for f, n in zip(FIELDS, added.get(name, [0] * 6))
        ]
        if min(backwards) < 0 or (row.team_id in picked and forwards != backwards):
            unsure.append(name)
        rows.append((row, dict(zip(FIELDS, backwards))))
    if unsure:
        raise CannotRebuild(
            f"results don't match the tables for {', '.join(sorted(unsure))}. "
            f"Nearest saved tables: batch {before.id} ({before.taken_at:%d %b %H:%M}) "
            f"and batch {after.id} ({after.taken_at:%d %b %H:%M})"
        )

    rows.sort(key=lambda r: (
        -(3 * r[1]["wins"] + r[1]["draws"]),
        r[1]["goals_against"] - r[1]["goals_for"], -r[1]["goals_for"],
    ))
    last_match = (
        _month_fixtures(league, month).filter(status_code=FINISHED).latest("date")
    )
    with transaction.atomic():
        batch = StandingsBatch.objects.create(
            league=league, source="rebuilt", is_month_end=True,
            taken_at=last_match.date + MATCH_LENGTH + timedelta(minutes=1),
        )
        StandingsRow.objects.bulk_create([
            StandingsRow(batch=batch, team=row.team, position=position, **values)
            for position, (row, values) in enumerate(rows, 1)
        ])
    return batch
