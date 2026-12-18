# updater/models.py
from django.db import models
from django.utils import timezone

# 100=finished, 90=abandoned, 60=postponed, 110=cancelled, 70=suspended
EXCLUDED_STATUS_CODES = [100, 90, 60, 110, 70]

# A fixture that kicked off more than this long ago and still has no final
# status is treated as stale (e.g. rescheduled, old date still stored).
# It stops triggering hourly results calls; the 5-day fixture refresh fixes it.
RESULTS_STALE_AFTER_DAYS = 3


def pending_result_fixtures(fixtures, delay_hours=0):
    """Fixtures that kicked off (at least delay_hours ago), recently, with no final status."""
    now_ts = timezone.now()
    return fixtures.filter(
        date__lte=now_ts - timezone.timedelta(hours=delay_hours),
        date__gte=now_ts - timezone.timedelta(days=RESULTS_STALE_AFTER_DAYS),
    ).exclude(status_code__in=EXCLUDED_STATUS_CODES)


class UpdateTracker(models.Model):
    last_fixtures_check = models.DateTimeField(null=True, blank=True)
    last_results_check = models.DateTimeField(null=True, blank=True)
    last_tables_check = models.DateTimeField(null=True, blank=True)
    last_golf_events_check = models.DateTimeField(null=True, blank=True)
    last_golf_rankings_check = models.DateTimeField(null=True, blank=True)

    def should_update_results(self, interval_minutes=60):
        if not self.last_results_check:
            return True
        return (
            timezone.now() - self.last_results_check
            >= timezone.timedelta(minutes=interval_minutes)
        )

    def should_update_fixtures(self, interval_days=10):
        if not self.last_fixtures_check:
            return True
        return (
            timezone.now() - self.last_fixtures_check
            >= timezone.timedelta(days=interval_days)
        )

    def should_update_tables(self, interval_minutes=60):
        if not self.last_tables_check:
            return True
        return (
            timezone.now() - self.last_tables_check
            >= timezone.timedelta(minutes=interval_minutes)
        )


class LeagueUpdateTracker(models.Model):
    league = models.OneToOneField("season.League", on_delete=models.CASCADE)
    last_fixtures_check = models.DateTimeField(null=True, blank=True)
    last_results_check = models.DateTimeField(null=True, blank=True)
    last_tables_check = models.DateTimeField(null=True, blank=True)

    def should_update_results(self, fixtures, interval_minutes=60):
        """
        Only call results API if:
        - There are recent fixtures that have kicked off with no final status
          (same rule as the pending list in maybe_update)
        - AND enough time has passed since last check
        """
        if not pending_result_fixtures(fixtures).exists():
            return False

        if not self.last_results_check:
            return True

        return (
            timezone.now() - self.last_results_check
            >= timezone.timedelta(minutes=interval_minutes)
        )

    def should_update_fixtures(self, fixtures, interval_days=5):
        """
        Refresh the fixture list every `interval_days`, whatever the fixture count.
        Exception: skip it if there are no fixtures in the next 14 days (off season).
        A refresh triggered by LMS round creation also updates last_fixtures_check,
        so it restarts this 5-day timer.
        """
        if not self.last_fixtures_check:
            return True

        interval_passed = (
            timezone.now() - self.last_fixtures_check
            >= timezone.timedelta(days=interval_days)
        )
        if not interval_passed:
            return False

        # Off season: no point refreshing if nothing is scheduled in the next 14 days
        has_upcoming = fixtures.filter(
            date__gt=timezone.now(),
            date__lt=timezone.now() + timezone.timedelta(days=14),
        ).exists()
        return has_upcoming

    def should_update_tables(self, fixtures, interval_minutes=120):
        """
        Only fetch standings if:
        - At least one fixture has finished
        - Results have been fetched since the last standings fetch
          (catches every game, whatever time it kicked off)
        - AND enough time has passed since last check
        """
        if not fixtures.filter(status_code=100).exists():
            return False

        if not self.last_tables_check:
            return True

        if not self.last_results_check or self.last_results_check <= self.last_tables_check:
            return False

        return (
            timezone.now() - self.last_tables_check
            >= timezone.timedelta(minutes=interval_minutes)
        )