# season/management/commands/rebuild_month_tables.py
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from season.models import Game, League
from season.services.month_tables import CannotRebuild, rebuild_month_end_table
from season.services.monthly import next_month


class Command(BaseCommand):
    help = (
        "Add any missing month-end league tables for the running season games, "
        "worked out from saved results. Existing tables are not changed."
    )

    def add_arguments(self, parser):
        parser.add_argument("--dry_run", action="store_true",
                            help="Show what would be added without saving it.")

    def handle(self, *args, **options):
        games = Game.objects.filter(status=Game.Status.ACTIVE, start_date__isnull=False)
        first = min((g.start_date for g in games), default=None)
        if not first:
            self.stdout.write("No running games.")
            return
        leagues = League.objects.filter(game_leagues__game__in=games).distinct()

        with transaction.atomic():
            month = first.replace(day=1)
            while month < timezone.localdate().replace(day=1):
                for league in leagues:
                    self.stdout.write(f"{month:%Y-%m} {league.name}: {self.rebuild(league, month)}")
                month = next_month(month)
            if options["dry_run"]:
                transaction.set_rollback(True)
        if options["dry_run"]:
            self.stdout.write("Dry run, nothing saved.")

    def rebuild(self, league, month):
        try:
            batch = rebuild_month_end_table(league, month)
        except CannotRebuild as reason:
            return f"NOT rebuilt, {reason}"
        return f"rebuilt as batch {batch.id}" if batch else "ok"
