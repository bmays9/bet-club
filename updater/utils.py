import logging
import os
import traceback

from django.core.management import call_command
from django.utils import timezone

from score_predict.models import Fixture
from season.models import League
from updater.models import LeagueUpdateTracker, pending_result_fixtures

logger = logging.getLogger(__name__)

UPDATE_INTERVAL_MINUTES = 60
UPDATE_INTERVAL_DAYS = 5
RESULTS_DELAY_HOURS = 2
TABLES_INTERVAL_MINUTES = 120


def _api_call(kind, league, command):
    """Run one API-backed command and log it, so the logs show every call."""
    print(
        f"[API] {timezone.localtime():%Y-%m-%d %H:%M:%S} pid={os.getpid()} "
        f"{kind} {league.code}"
    )
    call_command(command, league_code=league.code, verbosity=0)


def maybe_update():
    results_updated = False
    tables_updated = False

    for league in League.objects.all():
        try:
            tracker, _ = LeagueUpdateTracker.objects.get_or_create(league=league)
            fixtures = Fixture.objects.filter(league_id=league.tournament_id)

            # --- Results ---
            if tracker.should_update_results(fixtures, UPDATE_INTERVAL_MINUTES):
                pending_fixtures = pending_result_fixtures(
                    fixtures, delay_hours=RESULTS_DELAY_HOURS
                )
                if pending_fixtures.exists():
                    # Save the timestamp first: a failing call is retried next
                    # interval, not every 5-minute tick
                    tracker.last_results_check = timezone.now()
                    tracker.save(update_fields=["last_results_check"])
                    _api_call(
                        f"results ({pending_fixtures.count()} pending)",
                        league, "update_results",
                    )
                    results_updated = True

            # --- Fixtures ---
            if tracker.should_update_fixtures(fixtures, UPDATE_INTERVAL_DAYS):
                tracker.last_fixtures_check = timezone.now()
                tracker.save(update_fields=["last_fixtures_check"])
                _api_call("fixtures", league, "update_fixtures")

            # --- Tables ---
            if tracker.should_update_tables(fixtures, interval_minutes=TABLES_INTERVAL_MINUTES):
                tracker.last_tables_check = timezone.now()
                tracker.save(update_fields=["last_tables_check"])
                _api_call("tables", league, "fetch_standings")
                tables_updated = True

        except Exception:
            # One league failing must not stop the others
            print(f"[API] Update failed for {league.code}:")
            traceback.print_exc()

    # --- Run these once, after all leagues are processed (no API calls) ---
    if results_updated:
        for command in ("update_scores", "update_lms_results"):
            try:
                call_command(command, verbosity=0)
            except Exception:
                print(f"[UPDATER] {command} failed:")
                traceback.print_exc()

    # Season scores only update when standings have changed
    if tables_updated:
        try:
            call_command("update_season_scores", verbosity=0)
        except Exception:
            print("[UPDATER] update_season_scores failed:")
            traceback.print_exc()

    # --- Golf ---
    try:
        from golf.utils import (
            advance_drafts, maybe_update_rankings, maybe_update_leaderboard,
        )
        advance_drafts()                 # no API calls
        maybe_update_rankings()          # once a month
        maybe_update_leaderboard()       # once daily until the event is over, then settles
    except Exception:
        print("[UPDATER] golf update failed:")
        traceback.print_exc()

    # --- Fantasy Premier League: hourly during a gameweek, otherwise twice a day ---
    try:
        from fpl.services import maybe_update_fpl
        maybe_update_fpl()
    except Exception:
        print("[UPDATER] FPL update failed:")
        traceback.print_exc()

    # --- Season monthly prize: record the winner once a month's results are in ---
    try:
        call_command("finalise_monthly_winners", verbosity=0)
    except Exception:
        print("[UPDATER] finalise_monthly_winners failed:")
        traceback.print_exc()
