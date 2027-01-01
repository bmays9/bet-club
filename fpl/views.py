# fpl/views.py
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from groups.models import UserGroup

from .api import FplError, fetch_league, find_league_id
from .models import FplLeague
from .services import (
    build_history, build_table, build_transfers, colours, current_leagues, headline,
    refresh, save_league, settle, suggest_users,
)

DEFAULT_STAKES = {FplLeague.Kind.MAIN: Decimal("20"), FplLeague.Kind.DRAFT: Decimal("10")}
SHOWN_TRANSFERS = 8


def can_manage(user, group):
    return user.is_staff or group.created_by_id == user.id


def _select_group(request):
    groups = UserGroup.objects.filter(members=request.user).order_by("id")
    chosen = request.GET.get("group", "")
    group = groups.filter(id=chosen).first() if chosen.isdecimal() else None
    return groups, group or groups.filter(fpl_leagues__isnull=False).first() or groups.first()


@login_required
def fantasy(request):
    groups, group = _select_group(request)
    context = {"user_groups": groups, "selected_group": group}
    if group is None:
        return render(request, "fpl/fantasy.html", context)

    leagues = current_leagues(group)
    kind = request.GET.get("league")
    if kind not in FplLeague.Kind.values:
        kind = FplLeague.Kind.MAIN if FplLeague.Kind.MAIN in leagues or not leagues else FplLeague.Kind.DRAFT
    league = leagues.get(kind)
    context.update({
        "kinds": FplLeague.Kind.choices, "kind": kind, "league": league,
        "can_manage": can_manage(request.user, group),
    })
    if league:
        teams = list(league.teams.select_related("user").prefetch_related("scores", "transfers"))
        team_colours = colours(list(leagues.values()))
        transfers = build_transfers(teams, team_colours)
        table = build_table(league, teams, team_colours, request.user)
        context.update({
            "table": table,
            "headline": headline(table),
            "history": build_history(league, teams, team_colours, request.user),
            "transfers": transfers[:SHOWN_TRANSFERS],
            "older_transfers": transfers[SHOWN_TRANSFERS:],
        })
    return render(request, "fpl/fantasy.html", context)


def _managed_group(request, group_id):
    group = get_object_or_404(UserGroup, id=group_id)
    if not can_manage(request.user, group):
        raise PermissionDenied
    return group


def _stake(text):
    try:
        stake = Decimal(text.strip()).quantize(Decimal("0.01"))
    except InvalidOperation:
        return None
    return stake if 0 <= stake < 10000 else None


@login_required
def setup(request, group_id):
    group = _managed_group(request, group_id)
    leagues = current_leagues(group)
    members = list(group.members.order_by("username"))
    games = []
    for kind, label in FplLeague.Kind.choices:
        league = leagues.get(kind)
        game = {"kind": kind, "label": label, "league": league, "stake": DEFAULT_STAKES[kind]}
        if league:
            suggested = suggest_users(league, members)
            game["stake"] = league.stake
            game["teams"] = [
                {"team": team, "user_id": team.user_id or suggested.get(team.id),
                 "suggested": team.id in suggested}
                for team in league.teams.all()
            ]
            game["any_suggested"] = bool(suggested)
        games.append(game)
    return render(request, "fpl/setup.html", {"group": group, "members": members, "games": games})


@login_required
@require_POST
def choose_league(request, group_id, kind):
    """Save the league that was pasted in, and read it for the first time."""
    group = _managed_group(request, group_id)
    back = redirect("fpl_setup", group_id=group.id)
    stake = _stake(request.POST.get("stake", ""))
    if kind not in FplLeague.Kind.values or stake is None:
        messages.error(request, "Please enter the amount as a number, such as 20.")
        return back
    try:
        fpl_id = find_league_id(kind, request.POST.get("link", ""))
        data = fetch_league(kind, fpl_id)
    except FplError as e:
        messages.error(request, str(e))
        return back
    league = save_league(group, kind, fpl_id, data)
    league.stake = stake
    league.chosen_at = timezone.now()
    league.save(update_fields=["stake", "chosen_at"])
    messages.success(request, f"{league.name} added. Now match its teams to your members.")
    return back


@login_required
@require_POST
def save_teams(request, league_id):
    """Save the stake and who each team belongs to."""
    league = get_object_or_404(FplLeague.objects.select_related("group"), id=league_id)
    group = _managed_group(request, league.group_id)
    back = redirect("fpl_setup", group_id=group.id)
    if league.settled_at:
        messages.error(request, f"{league.name} has been paid out, so it can't be changed.")
        return back
    stake = _stake(request.POST.get("stake", ""))
    if stake is None:
        messages.error(request, "Please enter the amount as a number, such as 20.")
        return back

    members = {str(m.id): m for m in group.members.all()}
    teams = list(league.teams.all())
    for team in teams:
        team.user = members.get(request.POST.get(f"team_{team.id}", ""))
    chosen = [team.user for team in teams if team.user]
    if len(chosen) != len(set(chosen)):
        messages.error(request, "Each member can only have one team. Nothing was saved.")
        return back

    with transaction.atomic():
        league.stake = stake
        league.save(update_fields=["stake"])
        for team in teams:
            team.save(update_fields=["user"])
    settle(league)
    messages.success(request, f"{league.name} saved.")
    return back


@login_required
@require_POST
def refresh_league(request, league_id):
    league = get_object_or_404(FplLeague.objects.select_related("group"), id=league_id)
    group = _managed_group(request, league.group_id)
    try:
        league = refresh(league)
        settle(league)
        if league.replaced or league.season_over:
            messages.info(request, f"{league.name} has finished, so this is its final table.")
        else:
            messages.success(request, f"{league.name} is up to date.")
    except FplError as e:
        messages.error(request, str(e))
    return redirect(f"{reverse('fantasy')}?group={group.id}&league={league.kind}")
