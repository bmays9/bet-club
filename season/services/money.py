# season/services/money.py
"""
Who is winning and paying what. The main page and the money page both use this,
so they can't disagree.
"""
from decimal import Decimal

from season.models import PlayerGame, PrizeCategory, PrizePayout

ZERO = Decimal("0.00")


def prize_value(payout, payouts, num_players):
    """
    What a prize row is worth to the player holding it (negative = they pay).
    payouts: all of the game's rows, needed for the overall winner's prize.
    """
    if payout.entry_fee_per_player:
        # Everyone except the winner pays in
        return payout.entry_fee_per_player * max(num_players - 1, 1)
    if (
        payout.prize_pool.category == PrizeCategory.OVERALL
        and payout.rank == 1
        and not payout.amount
    ):
        # The overall winner collects every other player's penalty
        return -sum(
            (
                p.amount for p in payouts
                if p.prize_pool_id == payout.prize_pool_id
                and p.amount and p.amount < 0
                and p.rank and 1 < p.rank <= num_players
            ),
            ZERO,
        )
    return payout.amount


def player_totals(game):
    """
    Money each player would win and pay if the season ended now, best first.
    League and monthly prizes are paid for by the players who didn't win them.
    """
    payouts = list(
        PrizePayout.objects.filter(prize_pool__game=game).select_related("prize_pool")
    )
    players = {
        pg.id: {"player_game": pg, "username": pg.user.username, "won": ZERO, "paid": ZERO}
        for pg in PlayerGame.objects.filter(game=game).select_related("user")
    }

    shared = {}  # prizes paid for by everyone who didn't win them
    for payout in payouts:
        player = players.get(payout.recipient_id)
        value = prize_value(payout, payouts, len(players))
        if not player or not value:
            continue
        if value > 0:
            player["won"] += value
        else:
            player["paid"] -= value
        if payout.prize_pool.category in (
            PrizeCategory.LEAGUE_WINNER, PrizeCategory.MONTH_WINNER
        ):
            key = (payout.prize_pool_id, payout.awarded_for_month)
            total, winners = shared.setdefault(key, [ZERO, set()])
            shared[key][0] = total + value
            winners.add(payout.recipient_id)

    for total, winners in shared.values():
        payers = [p for pg_id, p in players.items() if pg_id not in winners]
        for player in payers:
            player["paid"] += total / len(payers)

    for player in players.values():
        player["net"] = player["won"] - player["paid"]
    return sorted(players.values(), key=lambda p: (-p["net"], p["username"].lower()))
