# season/management/commands/finalise_season.py
from decimal import Decimal

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from bank.services import apply_batch
from player_messages.utils import create_message
from season.models import Game, StandingsRow
from season.services.money import get_awards, player_totals
from season.services.monthly import (
    MonthNotReady, NothingToAward, award_month, next_month,
)
from season.utils.season_helpers import get_latest_batches_map


class Command(BaseCommand):
    help = (
        "Pay out a season game: every prize, including the monthly ones, goes "
        "to the bank in one go, using the same amounts as the money page."
    )

    def add_arguments(self, parser):
        parser.add_argument("--game_id", type=int, required=True)
        parser.add_argument("--force", action="store_true",
                            help="Pay out even if tables or months are incomplete.")
        parser.add_argument("--dry_run", action="store_true",
                            help="Preview only, no changes.")

    def handle(self, *args, **options):
        # Work it all out, show it, and undo it
        with transaction.atomic():
            shown = self.prepare(options["game_id"], options["force"], show=True)
            transaction.set_rollback(True)
        if options["dry_run"]:
            self.stdout.write(self.style.SUCCESS("\nDry run complete, nothing saved."))
            return

        self.stdout.write("\nProceed with settlement? [y/N]: ", ending="")
        if input().strip().lower() != "y":
            self.stdout.write(self.style.WARNING("Settlement cancelled."))
            return

        # All or nothing: a failure part way leaves the game and bank untouched
        with transaction.atomic():
            game, totals = self.prepare(options["game_id"], options["force"])
            if [(t["username"], t["net"]) for t in totals] != shown:
                raise CommandError("The amounts changed since the preview. Run it again.")
            self.settle(game, totals)
        self.send_messages(game, totals)
        self.stdout.write(self.style.SUCCESS(f"\nGame '{game.name}' finalised."))

    def prepare(self, game_id, force, show=False):
        """
        Check the game, record any months still to be awarded and work out the
        totals. Returns (game, totals), or just the net amounts when showing.
        """
        game = Game.objects.select_for_update().filter(id=game_id).first()
        if not game:
            raise CommandError(f"Game {game_id} not found.")
        if game.status == Game.Status.FINISHED:
            raise CommandError(f"Game '{game.name}' is already finished.")

        problems = self.check_tables(game) + self.award_months(game)
        if problems and show:
            for problem in problems:
                self.stdout.write(self.style.ERROR(f"  {problem}"))
        if problems and not force:
            raise CommandError("Not ready: " + "; ".join(problems) + ". Fix these or use --force.")

        awards = get_awards(game)
        totals = player_totals(game, awards)
        if show:
            self.show(game, awards, totals)
        balance = sum((t["net"] for t in totals), Decimal("0"))
        if balance:
            raise CommandError(
                f"The prizes don't add up: the players' totals come to GBP{balance:.2f} "
                f"instead of 0. Check the prize amounts with season_prize_check."
            )
        return [(t["username"], t["net"]) for t in totals] if show else (game, totals)

    def check_tables(self, game):
        batches = get_latest_batches_map()
        leagues = [gl.league for gl in game.game_leagues.select_related("league")]
        if not leagues:
            raise CommandError("No leagues configured for this game.")
        problems = []
        for league in leagues:
            played = set(
                StandingsRow.objects.filter(batch=batches.get(league.id))
                .values_list("played", flat=True)
            )
            if played != {league.season_games}:
                problems.append(
                    f"{league.name}: teams have played {sorted(played) or 'nothing'}, "
                    f"not {league.season_games}"
                )
        return problems

    def award_months(self, game):
        """Record every month of the season that has no winner yet."""
        problems = []
        this_month = timezone.localdate().replace(day=1)
        month = (game.start_date or this_month).replace(day=1)
        while month <= this_month:
            try:
                award_month(game, month, season_over=True)
            except NothingToAward:
                pass
            except MonthNotReady as reason:
                problems.append(f"{month:%B %Y} prize: {reason}")
            month = next_month(month)
        return problems

    def show(self, game, awards, totals):
        self.stdout.write(f"\n{game.name} | {game.group.name} | {len(totals)} players\n")
        for a in awards:
            if a.recipient:
                team = f" ({a.winning_pick.team.name})" if a.winning_pick else ""
                self.stdout.write(
                    f"  {a.prize_pool.name} {a.rank}{a.month}{team}: "
                    f"{a.recipient.user.username} {a.prize_value:+.2f}"
                )
        self.stdout.write("\nPlayer totals (league and monthly prizes are paid by the others)")
        for t in totals:
            self.stdout.write(f"  {t['username']}: {t['net']:+.2f}")

    def settle(self, game, totals):
        won = {t["player_game"].user: t["net"] for t in totals if t["net"] > 0}
        lost = {t["player_game"].user: -t["net"] for t in totals if t["net"] < 0}
        if won:
            apply_batch(
                group=game.group,
                entrants=list(lost), charges=lost,
                winners=list(won), amounts=won, prize_pool=sum(won.values()),
                description=f"Season final result - {game.name}",
            )

        # Keep the final tables, so next season's don't change the result
        batches = get_latest_batches_map()
        for gl in game.game_leagues.all():
            gl.last_standings_batch = batches.get(gl.league_id)
            gl.save(update_fields=["last_standings_batch"])

        game.status = Game.Status.FINISHED
        game.end_date = timezone.localdate()
        game.save(update_fields=["status", "end_date"])

    def send_messages(self, game, totals):
        for t in totals:
            user = t["player_game"].user
            try:
                create_message(
                    code="SE-END",
                    context={"User": user, "game": game.name, "net": f"GBP{t['net']:+.2f}"},
                    group=game.group, receiver=user, actor=user, link="season_overall",
                )
            except Exception as e:
                self.stdout.write(self.style.WARNING(f"  No message to {user.username}: {e}"))
