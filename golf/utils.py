# golf/utils.py
from django.utils import timezone
from datetime import timedelta, datetime, timezone as dt_timezone


GOLF_EVENT_REFRESH_DAYS = 7
GOLF_RANKINGS_REFRESH_DAYS = 30

# 06:00 UTC is after play ends in the US, including the west coast and Hawaii
LEADERBOARD_CHECK_HOUR_UTC = 6
GIVE_UP_AFTER_DAYS = 7


def maybe_fetch_golf_events():
    """
    Fetch upcoming golf events from the API at most once per week.
    Also re-fetches automatically if the calendar year has changed since last fetch.
    """
    from updater.models import UpdateTracker
    from django.core.management import call_command

    tracker, _ = UpdateTracker.objects.get_or_create(pk=1)
    current_year = datetime.now().year

    last_check = tracker.last_golf_events_check
    year_changed = last_check and last_check.year < current_year
    interval_passed = last_check and (
        timezone.now() - last_check >= timedelta(days=GOLF_EVENT_REFRESH_DAYS)
    )

    if not last_check or interval_passed or year_changed:
        try:
            call_command("fetch_golf_events", year=current_year, verbosity=0)
            tracker.last_golf_events_check = timezone.now()
            tracker.save(update_fields=["last_golf_events_check"])
            print(f"[golf] fetched {current_year} events OK")
            return True
        except Exception as e:
            print(f"[golf] fetch_golf_events failed: {e}")
            return False

    return False


def maybe_update_rankings():
    """
    Update world rankings at most once per month.
    Called from updater/utils.py as part of the regular update cycle.
    """
    from updater.models import UpdateTracker
    from django.core.management import call_command

    tracker, _ = UpdateTracker.objects.get_or_create(pk=1)
    last_check = tracker.last_golf_rankings_check

    if not last_check or (
        timezone.now() - last_check >= timedelta(days=GOLF_RANKINGS_REFRESH_DAYS)
    ):
        try:
            call_command("update_world_rankings", verbosity=0)
            tracker.last_golf_rankings_check = timezone.now()
            tracker.save(update_fields=["last_golf_rankings_check"])
            print("[golf] world rankings updated OK")
            return True
        except Exception as e:
            print(f"[golf] update_world_rankings failed: {e}")
            return False

    return False


def latest_leaderboard_slot(event, current):
    """
    The most recent daily check time for this event, or None if there isn't one.
    The first is the morning after round 1, so each check sees a finished round.
    """
    slot = current.astimezone(dt_timezone.utc).replace(
        hour=LEADERBOARD_CHECK_HOUR_UTC, minute=0, second=0, microsecond=0
    )
    if slot > current:
        slot -= timedelta(days=1)
    first_day = event.start_date.astimezone(dt_timezone.utc).date() + timedelta(days=1)
    return slot if slot.date() >= first_day else None


def maybe_update_leaderboard():
    """
    Fetch scores once a day, after play, for events that have an active game.
    After the last round this repeats every day until the API confirms the event
    is over, which settles the games. It gives up a week after the end date.
    """
    import traceback
    from django.db.models import Q
    from golf.models import GolfEvent, GolfGame
    from golf.management.commands.update_leaderboard import (
        fetch_leaderboard, save_leaderboard,
    )
    from golf.services.scoring import process_active_games

    current = timezone.now()
    events = GolfEvent.objects.filter(
        start_date__lte=current,
        end_date__gte=current - timedelta(days=GIVE_UP_AFTER_DAYS),
        golf_games__status=GolfGame.Status.ACTIVE,
    ).select_related("tour").distinct()

    for event in events:
        slot = latest_leaderboard_slot(event, current)
        if slot is None:
            continue

        # Claim today's check in one step, so two running copies of the site
        # can't both call the API
        claimed = GolfEvent.objects.filter(
            Q(last_leaderboard_check__isnull=True) | Q(last_leaderboard_check__lt=slot),
            pk=event.pk,
        ).update(last_leaderboard_check=current)
        if not claimed:
            continue

        try:
            print(f"[API] golf leaderboard {event.name}")
            data = fetch_leaderboard(event)
            if not data or not save_leaderboard(event, data):
                print(f"[golf] no scores for {event.name}, trying again tomorrow")
                continue
            games = GolfGame.objects.filter(
                event=event, status=GolfGame.Status.ACTIVE
            ).select_related("event", "group")
            for game in process_active_games(games):
                print(f"[golf] settled {game}")
        except Exception:
            print(f"[golf] leaderboard update failed for {event.name}:")
            traceback.print_exc()


def advance_drafts():
    """
    Auto-pick expired draft slots and move finished drafts to active, so a game
    doesn't depend on someone opening its page. Makes no API calls.
    """
    import traceback
    from golf.models import GolfGame
    from golf.services.draft import process_expired_slots, draft_is_complete

    games = GolfGame.objects.filter(
        status=GolfGame.Status.DRAFTING,
        event__end_date__gte=timezone.now(),
    ).select_related("event", "group")
    for game in games:
        try:
            process_expired_slots(game)
            if draft_is_complete(game):
                game.status = GolfGame.Status.ACTIVE
                game.save(update_fields=["status"])
        except Exception:
            print(f"[golf] draft update failed for {game}:")
            traceback.print_exc()
