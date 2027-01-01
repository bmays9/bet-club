# lms/services/pick_resolution.py
from django.db.models import Max, Min
from django.utils import timezone
from lms.models import LMSPick, LMSEntry
from player_messages import news


def assign_missing_picks(game, round_obj):
    """
    Assign auto-picks to alive entries who failed to pick
    once the picking deadline has passed.

    Handles both no_pick_rule values:
    - 'elimination': no auto-pick assigned; elimination handled
      separately in update_lms_results
    - 'random_team': assign pre-defined auto-pick team
    """
    # Only applies to random_team rule -- elimination is handled
    # in update_lms_results by marking entry.alive = False
    if game.no_pick_rule == "elimination":
        return

    if not round_deadline_passed(round_obj):
        return

    # Auto-pick teams in priority order
    # auto_pick_team is the primary one for missing picks
    # auto_pick_team1/2/3 are backups for postponed fixtures
    auto_teams = [
        round_obj.auto_pick_team,
        round_obj.auto_pick_team1,
        round_obj.auto_pick_team2,
        round_obj.auto_pick_team3,
    ]
    auto_teams = [t for t in auto_teams if t]

    if not auto_teams:
        return

    alive_entries = LMSEntry.objects.filter(game=game, alive=True)

    for entry in alive_entries:
        if LMSPick.objects.filter(entry=entry, round=round_obj).exists():
            continue  # Already has a pick

        # Find first auto team this entry hasn't used before
        for team in auto_teams:
            if LMSPick.objects.filter(entry=entry, team_name=team).exists():
                continue  # Already used this team in a previous round

            fixture = (
                round_obj.fixtures.filter(away_team=team).first()
                or round_obj.fixtures.filter(home_team=team).first()
            )

            if not fixture:
                continue

            LMSPick.objects.create(
                entry=entry,
                round=round_obj,
                fixture=fixture,
                team_name=team,
                auto_assigned=True,
                result="PENDING",
            )
            news.lms_team_given(game, round_obj, entry.user, team)
            break


def handle_unresolved_postponed_picks(game, round_obj):
    """
    After the round end date, resolve any picks still pending
    due to postponed or cancelled fixtures.
    Reassigns them to the best available auto-pick backup.
    """
    POSTPONED_STATUS_CODES = (60, 90)
    FINAL_STATUS_CODES = (100,)

    if not round_obj.end_date:
        return

    if timezone.now() <= round_obj.end_date:
        return  # Too early

    pending_picks = round_obj.picks.filter(result="PENDING")
    if not pending_picks.exists():
        return

    # Backup auto-picks for postponed replacements
    auto_picks = [
        round_obj.auto_pick_team1,
        round_obj.auto_pick_team2,
        round_obj.auto_pick_team3,
    ]

    # Build team -> fixture map for this round
    round_fixtures = {}
    for fx in round_obj.fixtures.all():
        round_fixtures[fx.home_team] = fx
        round_fixtures[fx.away_team] = fx

    for pick in pending_picks:
        fixture = pick.fixture
        if not fixture:
            continue

        # Skip if fixture actually finished
        if fixture.status_code in FINAL_STATUS_CODES:
            continue

        # Only reassign postponed/cancelled fixtures
        if fixture.status_code not in POSTPONED_STATUS_CODES:
            continue

        # Find a valid replacement from auto-picks
        for team in auto_picks:
            if not team:
                continue

            # Don't assign a team the entry already used
            if LMSPick.objects.filter(
                entry=pick.entry, team_name=team
            ).exclude(id=pick.id).exists():
                continue

            new_fixture = round_fixtures.get(team)
            if not new_fixture:
                continue

            if new_fixture.status_code in POSTPONED_STATUS_CODES:
                continue  # Replacement also postponed

            postponed = pick.team_name
            pick.team_name = team
            pick.fixture = new_fixture
            pick.result = "PENDING"
            pick.auto_assigned = True
            pick.save(update_fields=["team_name", "fixture", "result", "auto_assigned"])
            news.lms_team_given(game, round_obj, pick.entry.user, team, postponed=postponed)
            break


def last_pick_time(round_obj, last_kick_off):
    """
    When picks close with the extended deadline: the last kick-off. A match put
    back beyond the end of the round doesn't hold the round open.
    """
    return min(last_kick_off or round_obj.end_date, round_obj.end_date)


def round_deadline_passed(round_obj):
    """Returns True if the pick deadline for this round has passed."""
    kick_offs = round_obj.fixtures.aggregate(first=Min("date"), last=Max("date"))
    if round_obj.game.deadline_mode == "first_game":
        deadline = kick_offs["first"]
    else:
        deadline = last_pick_time(round_obj, kick_offs["last"])
    return bool(deadline and timezone.now() >= deadline)
