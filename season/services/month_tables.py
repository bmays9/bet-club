# season/services/month_tables.py
"""
Rebuild a league table for the end of a month when none was saved in time.

It is worked out twice from the saved match results: forwards from the last
table before the gap and backwards from the first table after it. It is only
used if both give the same answer for every team that somebody picked.

A table saved during a match already counts it, at the score at the time, so
those tables are skipped.
"""
from datetime import timedelta

from django.db import transaction

from score_predict.models import Fixture
from season.models import PlayerPick, StandingsBatch, StandingsRow
from season.services.monthly import (
    FINISHED, MATCH_LENGTH, _month_fixtures, _start_of, month_end_table, next_month,
)

# A table saved this soon after a kick-off may hold an unfinished match
IN_PLAY = timedelta(minutes=135)
# How many tables to try on each side of the gap
TABLES_TO_TRY = 4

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


def _settled_tables(league, tables):
    """The first few of these tables that were saved with no match being played."""
    found = []
    for table in tables.iterator():
        if not Fixture.objects.filter(
            league_id=league.tournament_id,
            date__gt=table.taken_at - IN_PLAY, date__lte=table.taken_at,
        ).exists():
            found.append(table)
            if len(found) == TABLES_TO_TRY:
                break
    return found


def _work_out(league, month_end, before, after, picked):
    """
    The table at month_end from the tables either side of it.
    Returns (rows, teams): rows is [(row, values)], teams the ones where the
    two sides disagree.
    """
    added = _results(league, before.taken_at, month_end)
    removed = _results(league, month_end, after.taken_at)
    start = {r.team_id: r for r in before.rows.all()}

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
            games = f"{forwards[0]} or {backwards[0]} games" if forwards else "no earlier row"
            unsure.append(f"{name} ({games})")
        rows.append((row, dict(zip(FIELDS, backwards))))
    return rows, sorted(unsure)


def rebuild_month_end_table(league, month):
    """
    Save the league's table as it stood at the end of a month.
    Returns the new StandingsBatch, or None if a good one already exists.
    """
    if month_end_table(league, month)[1]:
        return None

    month_end = _start_of(next_month(month))
    tables = StandingsBatch.objects.filter(league=league)
    befores = _settled_tables(
        league, tables.filter(taken_at__lt=month_end).order_by("-taken_at"))
    afters = _settled_tables(
        league, tables.filter(taken_at__gte=month_end).order_by("taken_at"))
    if not befores or not afters:
        raise CannotRebuild("there must be a saved table on both sides of the gap")

    picked = set(
        PlayerPick.objects.filter(game_league__league=league)
        .values_list("team_id", flat=True)
    )
    closest = None
    # Nearest pairs first; any pair that agrees on every team will do
    for before, after in sorted(
        ((b, a) for b in befores for a in afters),
        key=lambda pair: pair[1].taken_at - pair[0].taken_at,
    ):
        rows, unsure = _work_out(league, month_end, before, after, picked)
        if not unsure:
            break
        if closest is None or len(unsure) < len(closest[2]):
            closest = (before, after, unsure)
    else:
        before, after, unsure = closest
        raise CannotRebuild(
            f"results don't match the tables for {', '.join(unsure)}. "
            f"Closest saved tables: batch {before.id} ({before.taken_at:%d %b %H:%M}) "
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
