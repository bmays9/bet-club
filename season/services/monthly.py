# season/services/monthly.py
"""
Monthly prize: most points gained in a calendar month, over all the game's leagues.

A winner is only recorded here. The bank is settled once, at the end of the
season, by finalise_season.
"""
from datetime import datetime, timedelta

from django.db import transaction
from django.utils import timezone

from player_messages import news
from score_predict.models import Fixture
from season.models import PrizeCategory, PrizePayout, PrizePool, StandingsBatch
from season.services.scoring import (
    add_up_leagues, get_pick_scores, get_scores, split_money,
)
from updater.models import EXCLUDED_STATUS_CODES, pending_result_fixtures

FINISHED = 100
# From kick-off until a match is over and in the league table
MATCH_LENGTH = timedelta(hours=2)
# How far past month end an admin-flagged table can be and still count for it
FLAGGED_TABLE_GRACE = timedelta(days=7)


class MonthNotReady(Exception):
    """The month can't be awarded (yet). The message says why."""


class NothingToAward(MonthNotReady):
    """There is no prize to give for this month, now or later."""


def next_month(month):
    return (month.replace(day=1) + timedelta(days=32)).replace(day=1)


def previous_month(month):
    return (month.replace(day=1) - timedelta(days=1)).replace(day=1)


def _start_of(month):
    return timezone.make_aware(datetime(month.year, month.month, 1))


def _month_fixtures(league, month):
    return Fixture.objects.filter(
        league_id=league.tournament_id,
        date__gte=_start_of(month),
        date__lt=_start_of(next_month(month)),
    )


def month_end_table(league, month):
    """
    (batch, complete) for the league's table as it stood at the end of a month:
    the last one saved before the next month's first match. complete is False
    if it was saved too early to include the month's last match.
    """
    month_end = _start_of(next_month(month))
    last_match = (
        _month_fixtures(league, month).filter(status_code=FINISHED)
        .order_by("-date").first()
    )
    next_match = (
        Fixture.objects.filter(league_id=league.tournament_id, date__gte=month_end)
        .exclude(status_code__in=[c for c in EXCLUDED_STATUS_CODES if c != FINISHED])
        .order_by("date").first()
    )

    tables = StandingsBatch.objects.filter(league=league).order_by("-taken_at")
    batch = (
        tables.filter(taken_at__lt=next_match.date) if next_match else tables
    ).first()
    if not last_match or (batch and batch.taken_at >= last_match.date + MATCH_LENGTH):
        return batch, True

    # No table was saved in the gap: use one an admin marked as month-end
    flagged = tables.filter(
        is_month_end=True,
        taken_at__gte=last_match.date + MATCH_LENGTH,
        taken_at__lt=month_end + FLAGGED_TABLE_GRACE,
    ).first()
    return (flagged, True) if flagged else (batch, False)


def _game_leagues(game):
    return [gl.league for gl in game.game_leagues.select_related("league")]


def current_month_picks(game, latest_batches):
    """What every picked team has added so far this month, as get_pick_scores()."""
    month = timezone.localdate().replace(day=1)
    since = {
        league.id: month_end_table(league, previous_month(month))[0]
        for league in _game_leagues(game)
    }
    return get_pick_scores(game, latest_batches, since)


def month_scores(game, month, season_over=False):
    """
    Points and games in a finished month, per player game id.
    Raises MonthNotReady if results or league tables are missing.
    season_over: don't wait for the calendar month to end.
    """
    if timezone.localdate() < next_month(month) and not season_over:
        raise MonthNotReady("the month is not over")

    leagues = _game_leagues(game)
    if not any(
        _month_fixtures(lg, month).filter(status_code=FINISHED).exists() for lg in leagues
    ):
        raise NothingToAward("no finished matches that month")

    end, start = {}, {}
    for league in leagues:
        if pending_result_fixtures(_month_fixtures(league, month)).exists():
            raise MonthNotReady(f"waiting for {league.name} results")
        for tables, m in ((end, month), (start, previous_month(month))):
            batch, complete = month_end_table(league, m)
            if not complete:
                raise MonthNotReady(
                    f"no {league.name} table saved between the last match of "
                    f"{m:%B %Y} and the first match after it. Run "
                    f"rebuild_month_tables to add it from the saved results"
                )
            tables[league.id] = batch
    return add_up_leagues(get_scores(game, end, start))


def month_payouts(game, month, season_over=False, recheck=False):
    """
    PrizePayout rows (not saved) for a month's winner, or winners if tied.
    recheck: work it out even if the month has already been awarded.
    """
    month = month.replace(day=1)
    pool = PrizePool.objects.filter(
        game=game, category=PrizeCategory.MONTH_WINNER, active=True
    ).first()
    if not pool:
        raise NothingToAward("no active monthly prize")

    if not recheck and pool.payouts.filter(
        awarded_for_month__year=month.year, awarded_for_month__month=month.month,
        recipient__isnull=False,
    ).exists():
        raise NothingToAward("already awarded")

    scores = month_scores(game, month, season_over)
    if not scores:
        raise MonthNotReady("no picks to score")
    best = max(s["points"] for s in scores.values())
    winners = [
        pg for pg in game.players.select_related("user")
        if pg.id in scores and scores[pg.id]["points"] == best
    ]

    # The prize is what the other players pay in, as on the money page
    per_player = pool.payouts.filter(entry_fee_per_player__gt=0).first()
    fixed = pool.payouts.filter(awarded_for_month__isnull=True, amount__gt=0).first()
    if per_player:
        total = per_player.entry_fee_per_player * (game.players.count() - len(winners))
    elif fixed:
        total = fixed.amount
    else:
        raise MonthNotReady("the monthly prize has no amount set")

    # rank stays empty: (prize_pool, rank) is unique, so using it would clash
    # with the prize's own row in January and stop tied winners being saved
    return [
        PrizePayout(
            prize_pool=pool, recipient=pg, amount=share,
            awarded_for_month=month, points=best,
        )
        for pg, share in zip(winners, split_money(total, len(winners)))
    ]


@transaction.atomic
def award_month(game, month, season_over=False, replace=False):
    """
    Record a month's winner. Raises MonthNotReady if there is nothing to do.
    replace: remove the winner recorded before, unless that row also holds the
    monthly prize's per-player amount.
    """
    # Only one web worker at a time, so a month can't be awarded twice
    list(
        PrizePool.objects.select_for_update()
        .filter(game=game, category=PrizeCategory.MONTH_WINNER)
    )
    if replace:
        PrizePayout.objects.filter(
            prize_pool__game=game, prize_pool__category=PrizeCategory.MONTH_WINNER,
            awarded_for_month__year=month.year, awarded_for_month__month=month.month,
            recipient__isnull=False, entry_fee_per_player__isnull=True,
        ).delete()
    payouts = month_payouts(game, month, season_over)
    for payout in payouts:
        payout.save()
    news.season_month_won(
        game, month, [p.recipient.user for p in payouts], payouts[0].points, payouts[0].amount,
    )
    return payouts
