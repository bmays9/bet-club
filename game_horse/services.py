import json
from pathlib import Path

from django.contrib.staticfiles import finders
from django.db import transaction
from django.utils import timezone

from .models import HorseGame, HorseSeasonResult

MEETINGS = 16
MAX_SAVE_BYTES = 1_500_000  # a game is about 0.15 MB after 10 seasons
RACE_FILES = {
    "names": "horsenames", "distances": "distances", "raceclass": "raceclass",
    "racenames": "racenames", "prizemoney": "flat_jumpers/prizemoney", "meetings": "meetings",
}


class BadSave(Exception):
    pass


class OldSave(Exception):
    """The game was saved from somewhere else since this page loaded it."""


def race_data():
    """The race and name lists. All but the prizes and the extra names are shared with the original game."""
    data = {}
    for key, file in RACE_FILES.items():
        data[key] = _lines(file)
    # extra names go after the original ones, because saved games remember how much of the list they have
    data["names"] += _lines("flat_jumpers/horsenames")
    return data


def _lines(file):
    text = Path(finders.find(f"data/horse_game/{file}.txt")).read_text(encoding="utf-8-sig")
    return [line.strip() for line in text.splitlines() if line.strip()]


def _whole(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise BadSave("Expected a number.")
    return round(value)


def _season_results(game, state):
    known = {stable["name"] for stable in game.stables}
    results = []
    for player in state["players"]:
        if player["name"] not in known:
            raise BadSave("Unknown stable.")
        for past in player["past"]:
            prizes, fees = _whole(past["prize"]), _whole(past["fees"])
            betting = _whole(past["back"]) - _whole(past["staked"])
            results.append(HorseSeasonResult(
                game=game, season=_whole(past["season"]), stable=player["name"],
                wins=_whole(past["wins"]), prizes=prizes, fees=fees, betting=betting,
                profit=prizes - fees + betting,
            ))
    return results


def save_game(game, body):
    """Store what the page sent. Returns the new revision."""
    if len(body) > MAX_SAVE_BYTES:
        raise BadSave("The saved game is too big.")
    try:
        sent = json.loads(body)
        revision, state = _whole(sent["revision"]), sent["state"]
        play = state["game"]
        season, meeting = _whole(play["season"]), _whole(play["m"]) + 1
        if play["v"] != 1 or season < 1 or not 1 <= meeting <= MEETINGS:
            raise BadSave("Not a game this version can read.")
        if len(play["players"]) != len(game.stables) or not play["horses"]:
            raise BadSave("The game is incomplete.")
        results = _season_results(game, play)
    except (KeyError, TypeError, ValueError, OverflowError) as error:
        raise BadSave("The saved game could not be read.") from error

    with transaction.atomic():
        saved = HorseGame.objects.filter(pk=game.pk, revision=revision).update(
            state=state, season=season, meeting=meeting,
            revision=revision + 1, updated_at=timezone.now(),
        )
        if not saved:
            raise OldSave
        if results:
            # Finished seasons never change, so only new ones are added
            HorseSeasonResult.objects.bulk_create(results, ignore_conflicts=True)
    return revision + 1
