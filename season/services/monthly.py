# season/services/monthly.py
"""
Monthly prize: most points gained in a calendar month, over all the game's leagues.

A winner is only recorded here. The bank is settled once, at the end of the
season, by finalise_season.
"""
from datetime import datetime, timedelta
from decimal import Decimal, ROUND_DOWN

from django.db import transaction
from django.utils import timezone

from score_predict.models import Fixture
from season.models import PrizeCategory, PrizePayout, PrizePool, StandingsBatch
from season.services.scoring import PENNY, add_up_leagues, get_scores
from updater.models import EXCLUDED_STATUS_CODES, pending_result_fixtures

FINISHED = 100
MATCH_LENGTH = timedelta(minutes=105)
# How far past month end an admin-flagged table can be and still count for it
FLAGGED_TABLE_GRACE = timedelta(days=7)


class MonthNotReady(Exception):
    """The month can't be awarded (yet). The message says why."""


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


def current_month_scores(game, latest_batches):
    """Points and games so far this month, per player game id."""
    month = timezone.localdate().replace(day=1)
    since = {
        league.id: month_end_table(league, previous_month(month))[0]
        for league in _game_leagues(game)
    }
    return add_up_leagues(get_scores(game, latest_batches, since))


def month_scores(game, month):
    """
    Points and games in a finished month, per player game id.
    Raises MonthNotReady if results or league tables are missing.
    """
    if timezone.localdate() < next_month(month):
        raise MonthNotReady("the month is not over")

    leagues = _game_leagues(game)
    if not any(
        _month_fixtures(lg, month).filter(status_code=FINISHED).exists() for lg in leagues
    ):
        raise MonthNotReady("no finished matches that month")

    end, start = {}, {}
    for league in leagues:
        if pending_result_fixtures(_month_fixtures(league, month)).exists():
            raise MonthNotReady(f"waiting for {league.name} results")
        for tables, m in ((end, month), (start, previous_month(month))):
            batch, complete = month_end_table(league, m)
            if not complete:
                raise MonthNotReady(
                    f"no {league.name} table saved between the last match of "
                    f"{m:%B %Y} and the first match after it. Mark the closest "
                    f"standings batch as month-end in admin to use that one"
                )
            tables[league.id] = batch
    return add_up_leagues(get_scores(game, end, start))


def _split(total, ways):
    """Split an amount equally, giving any odd pennies to the first shares."""
    share = (total / ways).quantize(PENNY, rounding=ROUND_DOWN)
    pennies = int((total - share * ways) / PENNY)
    return [share + (PENNY if i < pennies else 0) for i in range(ways)]


def month_payouts(game, month):
    """PrizePayout rows (not saved) for a month's winner, or winners if tied."""
    month = month.replace(day=1)
    pool = PrizePool.objects.filter(
        game=game, category=PrizeCategory.MONTH_WINNER, active=True
    ).first()
    if not pool:
        raise MonthNotReady("no active monthly prize")

    if pool.payouts.filter(
        awarded_for_month__year=month.year, awarded_for_month__month=month.month,
        recipient__isnull=False,
    ).exists():
        raise MonthNotReady("already awarded")

    scores = month_scores(game, month)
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
        for pg, share in zip(winners, _split(total, len(winners)))
    ]


@transaction.atomic
def award_month(game, month):
    """Record a month's winner. Raises MonthNotReady if there is nothing to do."""
    # Only one web worker at a time, so a month can't be awarded twice
    list(
        PrizePool.objects.select_for_update()
        .filter(game=game, category=PrizeCategory.MONTH_WINNER)
    )
    payouts = month_payouts(game, month)
    for payout in payouts:
        payout.save()
    return payouts
