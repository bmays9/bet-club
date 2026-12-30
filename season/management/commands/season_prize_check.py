# season/management/commands/season_prize_check.py
from django.core.management.base import BaseCommand
from django.utils import timezone

from season.models import Game, PrizePayout
from season.services.money import player_totals, prize_value
from season.services.monthly import (
    MonthNotReady, month_payouts, next_month, previous_month,
)


class Command(BaseCommand):
    help = "Print how a season game's prizes are set up. Reads only, changes nothing."

    def add_arguments(self, parser):
        parser.add_argument("--game_id", type=int)

    def handle(self, *args, **options):
        games = Game.objects.exclude(status=Game.Status.ARCHIVED)
        if options["game_id"]:
            games = games.filter(id=options["game_id"])
        for game in games.order_by("id"):
            self.report(game)

    def report(self, game):
        out = self.stdout.write
        players = game.players.count()
        out(f"\n=== {game.id}: {game.name} | {game.status} | {players} players "
            f"| started {game.start_date} | entry fee {game.entry_fee} ===")

        payouts = list(
            PrizePayout.objects.filter(prize_pool__game=game)
            .select_related("prize_pool", "recipient__user", "winning_pick__team")
            .order_by("prize_pool__category", "prize_pool_id", "rank", "id")
        )
        pool_id = None
        for p in payouts:
            if p.prize_pool_id != pool_id:
                pool_id = p.prize_pool_id
                out(f"\n[{p.prize_pool.category}] {p.prize_pool.name}"
                    f"{'' if p.prize_pool.active else ' (inactive)'}")
            out(f"  rank={p.rank} amount={p.amount} per_player={p.entry_fee_per_player} "
                f"month={p.awarded_for_month} worth={prize_value(p, payouts, players)} "
                f"player={p.recipient.user.username if p.recipient else None} "
                f"team={p.winning_pick.team.name if p.winning_pick else None} "
                f"points={p.points}")

        out("\nIf the season ended now:")
        totals = player_totals(game)
        for t in totals:
            out(f"  {t['username']}: won {t['won']:.2f}, paid {t['paid']:.2f}, "
                f"total {t['net']:.2f}")
        out(f"  All players together: {sum(t['net'] for t in totals):.2f} (should be 0.00)")

        out("\nFinished months:")
        this_month = timezone.localdate().replace(day=1)
        month = (game.start_date or previous_month(this_month)).replace(day=1)
        while month < this_month:
            try:
                result = ", ".join(
                    f"{p.recipient.user.username} {p.points} pts wins {p.amount}"
                    for p in month_payouts(game, month)
                )
            except MonthNotReady as reason:
                result = str(reason)
            out(f"  {month:%Y-%m}: {result}")
            month = next_month(month)
