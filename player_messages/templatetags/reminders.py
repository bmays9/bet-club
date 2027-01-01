import logging

from django import template

from ..reminders import ON, DO, reminders_for

register = template.Library()
logger = logging.getLogger(__name__)


@register.inclusion_tag("player_messages/_banner.html", takes_context=True)
def reminder_banner(context):
    """
    What is waiting for the player, across the top of every page. Left out of
    the horse racing games, which are not group games, and of pages that
    already ask for the same thing.
    """
    request = context.get("request")
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated or request.path.startswith("/horse"):
        return {}
    try:
        reminders = reminders_for(request)
    except Exception:
        logger.exception("Reminder banner failed")
        return {}
    home = request.resolver_match and request.resolver_match.url_name in ("index", "home")
    group = context.get("selected_group")
    waiting = [
        r for r in reminders
        if r.kind != ON and request.path not in r.shown_on
        # The home page has its own buttons for this group's payments
        and not (home and r.key.startswith("payment:") and group and r.group.id == group.id)
    ]
    # The home page lists everything that needs doing. Elsewhere, and for games
    # to join, one is shown and the rest open with a press
    calls = [r for r in waiting if r.kind == DO]
    shown = max(len(calls), 1) if home else 1
    return {
        "request": request,
        "csrf_token": context.get("csrf_token"),
        "first": waiting[:shown],
        "rest": waiting[shown:],
        "only_invites": not any(r.kind == DO for r in waiting[shown:]),
        "calls": calls,
        "many_groups": len({g.id for g in user.joined_groups.all()}) > 1,
    }
