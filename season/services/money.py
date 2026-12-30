# season/services/money.py
"""
Who is winning and paying what. The main page, the money page, the team tables
and the season-end payout all use this, so they can't disagree.

PrizePayout rows say what each place is worth. Who holds each place is worked
out from the league tables every time and is only the state of play: nothing is
paid until finalise_season. Monthly winners are the exception: they are saved
when the month ends (but still not paid until then).

Players who tie share the amounts of all the places they take up between them.
"""
from calendar import month_name
from dataclasses import dataclass
from decimal import Decimal

from season.models import Game, PickType, PlayerGame, PlayerPick, PrizeCategory, PrizePayout
from season.services.scoring import (
    add_up_leagues, get_scores, get_team_scores, split_money,
)
from season.utils.season_helpers import get_latest_batches_map

ZERO = Decimal("0.00")
EVERYONE_ELSE_PAYS = (PrizeCategory.LEAGUE_WINNER, PrizeCategory.MONTH_WINNER)


@dataclass
class Award:
    """One player's prize, or what they pay in if prize_value is negative."""
    prize_pool: object
    rank: str = ""
    recipient: object = None      # PlayerGame; None before there are any tables
    winning_pick: object = None   # PlayerPick, for team prizes
    points: Decimal = None
    games: int = None
    prize_value: Decimal = ZERO
    awarded_for_month: object = None

    @property
    def league(self):
        return self.prize_pool.league

    @property
    def month(self):
        return month_name[self.awarded_for_month.month] if self.awarded_for_month else ""


def game_batches(game):
    """League id -> table that counts. A finished game keeps its final tables."""
    batches = get_latest_batches_map()
    if game.status == Game.Status.FINISHED:
        for gl in game.game_leagues.select_related("last_standings_batch"):
            if gl.last_standings_batch:
                batches[gl.league_id] = gl.last_standings_batch
    return batches


def _share_places(ranking, amounts):
    """
    ranking: [(points, item)], best first. amounts: what 1st, 2nd... are worth.
    Yields (rank label, points, item, share); item is None if nobody is ranked.
    """
    if not ranking:
        for place, amount in enumerate(amounts, 1):
            yield str(place), None, None, amount
        return
    start = 0
    while start < len(ranking):
        end = start
        while end < len(ranking) and ranking[end][0] == ranking[start][0]:
            end += 1
        places = amounts[start:end]
        if any(places):
            label = f"{start + 1}=" if end - start > 1 else str(start + 1)
            shares = split_money(sum(places), end - start)
            for (points, item), share in zip(ranking[start:end], shares):
                yield label, points, item, share
        start = end


def get_awards(game, batches=None):
    """Every prize and penalty as things stand, as a list of Award."""
    players = {
        pg.id: pg for pg in PlayerGame.objects.filter(game=game)
        .select_related("user").order_by("user__username")
    }
    payouts = list(
        PrizePayout.objects.filter(prize_pool__game=game)
        .select_related("prize_pool__league").order_by("rank", "id")
    )
    batches = batches or game_batches(game)
    scores = get_scores(game, batches)
    totals = add_up_leagues(scores)

    def ranked(entries):
        """[(points, player)] best first; empty until somebody's team has played."""
        found = [(entries[i]["points"], players[i]) for i in players if i in entries]
        return sorted(found, key=lambda x: -x[0]) if started else []

    teams = get_team_scores(game, batches)
    started = any(t["played"] for t in teams)
    if not started:
        teams = []

    by_category = {}
    for payout in payouts:
        by_category.setdefault(payout.prize_pool.category, []).append(payout)
    awards = []

    # --- Overall: 1st collects the penalties everyone else pays ---
    rows = {p.rank: p for p in by_category.get(PrizeCategory.OVERALL, []) if p.rank}
    if rows:
        ranking = ranked(totals)
        amounts = [
            (rows[r].amount or ZERO) if r in rows else ZERO
            for r in range(1, (len(ranking) or len(players)) + 1)
        ]
        if amounts and not amounts[0]:
            amounts[0] = -sum((a for a in amounts if a < 0), ZERO)
        pool = next(iter(rows.values())).prize_pool
        for rank, points, pg, share in _share_places(ranking, amounts):
            awards.append(Award(
                pool, rank, pg, points=points, prize_value=share,
                games=totals[pg.id]["played"] if pg else None,
            ))

    # --- Best total in each league: paid for by everyone who didn't win it ---
    for payout in by_category.get(PrizeCategory.LEAGUE_WINNER, []):
        league_id = payout.prize_pool.league_id
        entries = {
            pg_id: leagues[league_id] for pg_id, leagues in scores.items()
            if league_id in leagues
        }
        ranking = ranked(entries)
        winners = sum(1 for r in ranking if r[0] == ranking[0][0]) or 1
        if payout.entry_fee_per_player:
            total = payout.entry_fee_per_player * max(len(players) - winners, 0)
        else:
            total = payout.amount or ZERO
        for rank, points, pg, share in _share_places(ranking, [total]):
            awards.append(Award(
                payout.prize_pool, rank, pg, points=points, prize_value=share,
                games=entries[pg.id]["played"] if pg else None,
            ))

    # --- Teams: prizes from the top, penalties from the bottom ---
    for category, pick_types, best_is_high in (
        (PrizeCategory.TEAMS_TO_WIN, (PickType.WIN, PickType.HANDICAP), True),
        (PrizeCategory.TEAMS_TO_LOSE, (PickType.LOSE,), False),
    ):
        rows = [p for p in by_category.get(category, []) if p.amount]
        ranking = sorted(
            ((t["points"], t) for t in teams if t["pick"].pick_type in pick_types),
            key=lambda x: x[0], reverse=best_is_high,
        )
        prizes = sorted((p for p in rows if p.amount > 0), key=lambda p: -p.amount)
        penalties = sorted((p for p in rows if p.amount < 0), key=lambda p: p.amount)
        for places, order in ((prizes, ranking), (penalties, ranking[::-1])):
            for rank, points, team, share in _share_places(
                order, [p.amount for p in places]
            ):
                pick = team["pick"] if team else None
                awards.append(Award(
                    places[0].prize_pool, rank,
                    players[pick.player_game_id] if pick else None, pick,
                    points, team["played"] if team else None, share,
                ))

    # --- Months already won ---
    for payout in by_category.get(PrizeCategory.MONTH_WINNER, []):
        if payout.recipient_id not in players:
            continue
        value = payout.amount or ZERO
        if payout.entry_fee_per_player:
            value = payout.entry_fee_per_player * (len(players) - 1)
        awards.append(Award(
            payout.prize_pool, recipient=players[payout.recipient_id],
            points=payout.points, prize_value=value,
            awarded_for_month=payout.awarded_for_month,
        ))

    # The picks above were loaded without their team names
    named = PlayerPick.objects.select_related("team__league").in_bulk(
        [a.winning_pick.id for a in awards if a.winning_pick]
    )
    for award in awards:
        if award.winning_pick:
            award.winning_pick = named[award.winning_pick.id]
    return awards


def player_totals(game, awards=None):
    """Money each player would win and pay if the season ended now, best first."""
    awards = get_awards(game) if awards is None else awards
    players = {
        pg.id: {"player_game": pg, "username": pg.user.username, "won": ZERO, "paid": ZERO}
        for pg in PlayerGame.objects.filter(game=game).select_related("user")
    }

    shared = {}  # prizes paid for by everyone who didn't win them
    for award in awards:
        if not award.recipient:
            continue
        player = players[award.recipient.id]
        if award.prize_value > 0:
            player["won"] += award.prize_value
        else:
            player["paid"] -= award.prize_value
        if award.prize_pool.category in EVERYONE_ELSE_PAYS:
            prize = shared.setdefault(
                (award.prize_pool.id, award.awarded_for_month),
                {"total": ZERO, "winners": set()},
            )
            prize["total"] += award.prize_value
            prize["winners"].add(award.recipient.id)

    for prize in shared.values():
        payers = [p for pg_id, p in players.items() if pg_id not in prize["winners"]]
        if payers:
            for player, share in zip(payers, split_money(prize["total"], len(payers))):
                player["paid"] += share

    for player in players.values():
        player["net"] = player["won"] - player["paid"]
    return sorted(players.values(), key=lambda p: (-p["net"], p["username"].lower()))
