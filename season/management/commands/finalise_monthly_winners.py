# season/management/commands/finalise_monthly_winners.py
from datetime import datetime

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from season.models import Game
from season.services.monthly import (
    MonthNotReady, award_month, previous_month,
)

# The automatic run only looks at a month that has just ended. Older months
# are awarded by naming them, so nothing is back-filled by surprise.
AUTO_AWARD_DAYS = 14


class Command(BaseCommand):
    help = (
        "Record the winner of a finished month. The bank is not touched: "
        "monthly prizes are settled by finalise_season."
    )

    def add_arguments(self, parser):
        parser.add_argument("--month", help="Month to award, as YYYY-MM.")
        parser.add_argument("--dry_run", action="store_true",
                            help="Show the winner without saving anything.")
        parser.add_argument("--replace", action="store_true",
                            help="Work out a month again that already has a winner. "
                                 "Needs --month.")

    def handle(self, *args, **options):
        if options["replace"] and not options["month"]:
            raise CommandError("--replace needs --month")
        if options["month"]:
            try:
                month = datetime.strptime(options["month"], "%Y-%m").date()
            except ValueError:
                raise CommandError("--month must look like 2026-11")
        else:
            today = timezone.localdate()
            month = previous_month(today)
            if today.day > AUTO_AWARD_DAYS and not options["dry_run"]:
                if options["verbosity"]:
                    self.stdout.write(
                        f"{month:%B %Y} ended a while ago. "
                        f"To award it, add --month {month:%Y-%m}"
                    )
                return

        games = Game.objects.filter(
            status__in=[Game.Status.ACTIVE, Game.Status.DRAFT]
        ).exclude(draft__phase__in=["win_lose", "handicap"])  # still picking
        for game in games:
            if not options["month"] and game.start_date and (
                game.start_date.replace(day=1) > month
            ):
                continue
            label = f"{game.name}, {month:%B %Y}"
            try:
                with transaction.atomic():
                    payouts = award_month(game, month, replace=options["replace"])
                    if options["dry_run"]:
                        transaction.set_rollback(True)
            except MonthNotReady as reason:
                if options["verbosity"]:
                    self.stdout.write(f"{label}: not awarded, {reason}.")
                continue
            for payout in payouts:
                self.stdout.write(
                    f"{label}: {'would go' if options['dry_run'] else 'awarded'} to "
                    f"{payout.recipient.user.username}, {payout.points} pts, "
                    f"GBP{payout.amount}"
                )
