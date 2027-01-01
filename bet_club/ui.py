"""
Small pieces of page that every game shares. In templates: {% load ui %}.
"""
from django import template
from django.utils.html import format_html

register = template.Library()

PLAYER_COLOURS = 10  # .player-1 to .player-10 in betclub.css


def member_looks(group):
    """
    {user id: (colour number, initials)} for a group's members, so that each
    player looks the same on every page. Worked out once for each group object.
    """
    if group is None:
        return {}
    looks = getattr(group, "_member_looks", None)
    if looks is None:
        members = list(group.members.order_by("id").values_list("id", "username"))
        firsts = [name[:1].upper() for _, name in members]
        looks = group._member_looks = {
            user_id: (
                n % PLAYER_COLOURS + 1,
                # Two letters where another member starts with the same one
                name[:1].upper() if firsts.count(name[:1].upper()) == 1
                else name[:1].upper() + name[1:2].lower(),
            )
            for n, (user_id, name) in enumerate(members)
        }
    return looks


@register.simple_tag
def avatar(user, group=None, size="", colour=None):
    """A player's circle. Hidden from screen readers: always show a name too."""
    found, initials = member_looks(group).get(
        user.id, (user.id % PLAYER_COLOURS + 1, user.username[:1].upper())
    )
    return format_html(
        '<span class="bc-av{} player-{}" aria-hidden="true">{}</span>',
        f" bc-av-{size}" if size else "", colour or found, initials,
    )


@register.simple_tag
def who(user, group=None, viewer=None, size=""):
    """A player's circle and name, marked if they are the person looking."""
    mine = viewer is not None and viewer.id == user.id
    return format_html(
        '<span class="bc-who">{}<span class="bc-name">{}</span>{}</span>',
        avatar(user, group, size), user.username,
        format_html('<span class="bc-you">You</span>') if mine else "",
    )


@register.simple_tag(takes_context=True)
def my_avatar(context):
    """The signed-in person's circle for the menu bar."""
    user = context["user"]
    group = context.get("selected_group") or user.joined_groups.order_by("id").first()
    return avatar(user, group)


@register.filter
def number_word(number):
    """4 -> Four. Numbers over ten stay as figures."""
    words = ["No", "One", "Two", "Three", "Four", "Five",
             "Six", "Seven", "Eight", "Nine", "Ten"]
    return words[number] if 0 <= number < len(words) else str(number)


@register.filter
def vs_par(score):
    """-3 -> -3, 0 -> E, 4 -> +4"""
    if score is None:
        return "-"
    return f"+{score}" if score > 0 else str(score) if score else "E"
