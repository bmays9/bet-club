"""
Reads the two FPL sites. They need no login or key, but FPL doesn't officially
support them, so anything unexpected is raised as FplError.

Both games are turned into the same shape, so nothing else has to know which
game a league belongs to.
"""
import re

import requests
from django.utils.dateparse import parse_datetime

MAIN = "https://fantasy.premierleague.com/api"
DRAFT = "https://draft.premierleague.com/api"
TIMEOUT = 8


class FplError(Exception):
    """FPL could not be read. The message can be shown to the user."""


def _get(session, url):
    try:
        response = session.get(url, timeout=TIMEOUT)
    except requests.RequestException as e:
        raise FplError("FPL didn't answer. Please try again in a few minutes.") from e
    if response.status_code == 404:
        raise FplError("FPL has no league or team with that number.")
    if response.status_code != 200:
        raise FplError(f"FPL refused the request (code {response.status_code}).")
    try:
        return response.json()
    except ValueError as e:
        raise FplError("FPL sent something that isn't data. The game may be updating.") from e


def find_league_id(kind, text):
    """
    The league id in a pasted address or number. A draft league's page has no
    id in its address, so for the draft game a team's address works too.
    """
    text = text.strip()
    if text.isdecimal():
        return _checked(text)
    league = re.search(r"/leagues?/(\d+)", text)
    if league:
        return _checked(league[1])
    team = re.search(r"/entry/(\d+)", text)
    if kind == "draft" and team:
        with requests.Session() as session:
            entry = _get(session, f"{DRAFT}/entry/{_checked(team[1])}/history")
        try:
            return entry["entry"]["league_set"][0]
        except (KeyError, IndexError, TypeError) as e:
            raise FplError("That draft team isn't in a league.") from e
    raise FplError("There's no league number in that link.")


def _checked(digits):
    number = int(digits)
    if not 0 < number < 2**31:
        raise FplError("That number is too long to be an FPL league.")
    return number


def fetch_league(kind, fpl_id):
    """
    {name, created, start_event, event, event_finished, next_deadline,
     season_over, teams: [{entry_id, name, manager, rank, last_rank, total,
     scores: {event: points}, transfers: [(made_at, event, in, out)]}]}
    """
    with requests.Session() as session:
        try:
            return (_fetch_draft if kind == "draft" else _fetch_main)(session, fpl_id)
        except (KeyError, IndexError, TypeError, AttributeError, ValueError) as e:
            raise FplError("FPL's data has changed, so the league couldn't be read.") from e


def _deadline(events, number):
    for event in events:
        if event["id"] == number:
            return parse_datetime(event["deadline_time"])
    return None


def _fetch_main(session, fpl_id):
    data = _get(session, f"{MAIN}/leagues-classic/{fpl_id}/standings/")
    league = data["league"]
    if data["standings"]["has_next"]:
        raise FplError("That league has more than 50 teams, which is too many to show.")
    game = _get(session, f"{MAIN}/bootstrap-static/")
    names = {p["id"]: p["web_name"] for p in game["elements"]}
    current = next((e for e in game["events"] if e["is_current"]), None)
    following = next((e for e in game["events"] if e["is_next"]), None)
    # "Finished" comes before the last bonus points and corrections
    finished = bool(current and current["finished"] and current["data_checked"])

    teams = []
    for row in data["standings"]["results"]:
        entry = f"{MAIN}/entry/{row['entry']}"
        teams.append({
            "entry_id": row["entry"],
            "name": row["entry_name"],
            "manager": row["player_name"],
            "rank": row["rank"],
            "last_rank": row["last_rank"],
            "total": row["total"],
            "scores": {
                week["event"]: week["points"] - week["event_transfers_cost"]
                for week in _get(session, f"{entry}/history/")["current"]
            },
            "transfers": [
                _transfer(t, t["time"], names) for t in _get(session, f"{entry}/transfers/")
            ],
        })
    return {
        "name": league["name"],
        "created": league["created"],
        "start_event": league["start_event"],
        "event": current["id"] if current else None,
        "event_finished": finished,
        "next_deadline": parse_datetime(following["deadline_time"]) if following else None,
        "season_over": (
            finished and current["id"] == game["events"][-1]["id"]
            and _table_is_final(teams, league["start_event"])
        ),
        "teams": teams,
    }


def _fetch_draft(session, fpl_id):
    data = _get(session, f"{DRAFT}/league/{fpl_id}/details")
    league = data["league"]
    if league["scoring"] != "c":
        raise FplError("That is a head to head league. Only total points leagues can be shown.")
    # Player ids are not the same as in the main game
    game = _get(session, f"{DRAFT}/bootstrap-static")
    names = {p["id"]: p["web_name"] for p in game["elements"]}
    now = _get(session, f"{DRAFT}/game")
    moves = _get(session, f"{DRAFT}/draft/league/{fpl_id}/transactions")["transactions"]
    # The table uses one id for a team, and the team's own pages use another
    places = {row["league_entry"]: row for row in data["standings"]}

    teams = []
    for entry in data["league_entries"]:
        if not entry["entry_id"]:
            continue  # FPL's stand-in for a missing team
        place = places.get(entry["id"], {})
        history = _get(session, f"{DRAFT}/entry/{entry['entry_id']}/history")["history"]
        teams.append({
            "entry_id": entry["entry_id"],
            "name": entry["entry_name"],
            "manager": f"{entry['player_first_name']} {entry['player_last_name']}".strip(),
            "rank": place.get("rank") or 0,
            "last_rank": place.get("last_rank") or 0,
            "total": place.get("total") or 0,
            "scores": {week["event"]: week["points"] for week in history},
            "transfers": [
                _transfer(t, t["added"], names) for t in moves
                # Bids that failed are listed too: only "a" went through
                if t["entry"] == entry["entry_id"] and t["result"] == "a"
            ],
        })
    finished = bool(now["current_event_finished"])
    return {
        "name": league["name"],
        "created": min(e["joined_time"] for e in data["league_entries"]),
        "start_event": league["start_event"],
        "event": now["current_event"],
        "event_finished": finished,
        "next_deadline": _deadline(game["events"]["data"], now["next_event"]),
        "season_over": (
            finished and now["current_event"] == game["events"]["data"][-1]["id"]
            and _table_is_final(teams, league["start_event"])
        ),
        "teams": teams,
    }


def _table_is_final(teams, start_event):
    """FPL updates its tables after the scores, so check that the two agree."""
    return all(
        team["rank"] and team["total"] == sum(
            points for event, points in team["scores"].items() if event >= start_event
        )
        for team in teams
    )


def _transfer(row, made_at, names):
    return (
        parse_datetime(made_at), row["event"],
        names.get(row["element_in"], "Unknown"), names.get(row["element_out"], "Unknown"),
    )
