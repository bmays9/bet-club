"""
What the top of the home page says: where the player stands, everyone on a line
in order of balance, and the games they are in. Only reads.
"""
from player_messages.reminders import ON, reminders_for


def standing(balances, user):
    """How the player's balance compares, or None if they have none yet."""
    me = next((b for b in balances if b.user_id == user.id), None)
    if me is None:
        return None
    others = [b for b in balances if b is not me]
    level = [b for b in others if b.balance == me.balance]
    ahead = [b for b in others if b.balance > me.balance]
    found = {"place": 1 + len(ahead), "tied": bool(level), "alone": not others}
    if ahead:
        best = max(b.balance for b in ahead)
        leaders = [b.user.username for b in ahead if b.balance == best]
        found["gap"] = best - me.balance
        found["rival"] = leaders[0] if len(leaders) == 1 else "the leaders"
    elif others and not level:
        found["gap"] = me.balance - max(b.balance for b in others)
        found["rival"] = max(others, key=lambda b: b.balance).user.username
    return found


def _places(values, low, high, count):
    """
    Where each value (lowest first) goes on the line, in percent. True to scale
    between low and high, except that circles are moved apart where they would
    overlap. count is how many circles fit side by side.
    """
    width = max(count, len(values))
    edge = 50 / width
    step = 100 / width
    span = float(high - low)
    spots = [
        edge + (float(v - low) / span * (100 - step) if span else (100 - step) / 2)
        for v in values
    ]
    # Groups of touching circles, each centred on where its members belong
    groups = []
    for spot in spots:
        groups.append([spot, 1])
        while len(groups) > 1:
            (a, n), (b, m) = groups[-2], groups[-1]
            if b - a >= (n + m) / 2 * step:
                break
            groups[-2:] = [[(a * n + b * m) / (n + m), n + m]]
        # Groups at the ends stay on the line
        centre, n = groups[-1]
        groups[-1][0] = max(centre, n / 2 * step)
    placed = [
        centre + (i - (n - 1) / 2) * step for centre, n in groups for i in range(n)
    ]
    # Moving a group away from the start can push it over the next one or the end
    for i in range(1, len(placed)):
        placed[i] = max(placed[i], placed[i - 1] + step)
    last = len(placed) - 1
    return [round(min(p, 100 - edge - (last - i) * step), 2) for i, p in enumerate(placed)]


def _zero(values, places, low, high, count):
    """Where nought goes, or None if a player's circle would cover it."""
    if not low < 0 < high:
        return None
    step = 100 / max(count, len(values))
    spot = step / 2 + float(-low) / float(high - low) * (100 - step)
    below = max(p for v, p in zip(values, places) if v < 0)
    above = min(p for v, p in zip(values, places) if v >= 0)
    if spot - below < 0.6 * step or above - spot < 0.6 * step:
        return None
    return round(spot, 2)


def money_line(balances, user):
    """Everyone's place on the line, for wide screens (x) and phones (xs)."""
    rows = sorted(balances, key=lambda b: b.balance)
    if len(rows) < 2:
        return None
    values = [b.balance for b in rows]
    low, high = values[0], values[-1]
    wide, phone = (_places(values, low, high, n) for n in (13, 6))
    return {
        "players": [
            {"user": b.user, "balance": b.balance, "me": b.user_id == user.id, "x": x, "xs": xs}
            for b, x, xs in zip(rows, wide, phone)
        ],
        "zero": _zero(values, wide, low, high, 13),
        "zero_phone": _zero(values, phone, low, high, 6),
    }


def home_context(request, group, balances):
    """Extra context for the home page. What needs doing is in the banner."""
    balances = list(balances)
    return {
        "standing": standing(balances, request.user),
        "line": money_line(balances, request.user),
        "games_on": [
            r for r in reminders_for(request) if r.kind == ON and r.group.id == group.id
        ],
    }
