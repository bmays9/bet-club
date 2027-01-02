import json

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from . import services
from .forms import DEFAULT_SILKS, DEFAULT_STABLES
from .models import HorseGame, HorseSeasonResult


def past(season, prize=1000, fees=200, staked=300, back=100, wins=2):
    return {"season": season, "wins": wins, "prize": prize, "fees": fees,
            "staked": staked, "back": back, "balance": 50000}


class HorseGameTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("barry", password="x")
        self.client.force_login(self.user)
        self.game = HorseGame.objects.create(
            owner=self.user, name="Test",
            stables=[{"name": n, "human": i == 0} for i, n in enumerate(DEFAULT_STABLES)],
        )

    def state(self, season=1, m=0, seasons=()):
        return {"game": {
            "v": 1, "season": season, "m": m, "horses": [{"id": 1}],
            "players": [{"name": n, "past": [past(s) for s in seasons]} for n in DEFAULT_STABLES],
        }, "ui": {}}

    def save(self, revision=0, **kwargs):
        return self.client.post(
            reverse("horse_save", args=[self.game.pk]),
            json.dumps({"revision": revision, "state": self.state(**kwargs)}),
            content_type="application/json",
        )

    def new_game(self, **changes):
        data = {"game_name": "Winter", "human_0": "on"}
        data.update({f"stable_{i}": n for i, n in enumerate(DEFAULT_STABLES)})
        for i, silks in enumerate(DEFAULT_SILKS):
            data.update(zip((f"main_{i}", f"second_{i}", f"pattern_{i}"), silks))
        data.update(changes)
        return self.client.post(reverse("horse_new"), {k: v for k, v in data.items() if v})

    def test_race_lists_line_up(self):
        data = services.race_data()
        races = services.MEETINGS * 6
        for key in ("distances", "raceclass", "racenames", "prizemoney"):
            self.assertEqual(len(data[key]), races, key)
        self.assertEqual(len(data["meetings"]), services.MEETINGS)
        self.assertEqual(len(set(data["names"])), len(data["names"]))
        self.assertEqual(len(data["names"]), 650 + 130)

    def test_big_races_leave_time_to_prepare(self):
        data = services.race_data()
        classes = data["raceclass"]
        for meeting in range(4, services.MEETINGS):
            self.assertIn(classes[meeting * 6 + 5], ("1", "2"), f"meeting {meeting + 1} ends with a big race")
        for distance in set(data["distances"]):
            rows = [(k // 6, classes[k]) for k, d in enumerate(data["distances"]) if d == distance]
            self.assertEqual([c for _, c in rows if c in "12"], ["2", "1"], distance)
            last = next(meeting for meeting, race_class in rows if race_class == "1")
            warm_ups = [c for meeting, c in rows if last - meeting in (3, 4) and c in "23"]
            self.assertTrue(warm_ups, distance)

    def test_new_game_opens(self):
        response = self.new_game(human_3="on")
        game = HorseGame.objects.get(name="Winter")
        self.assertRedirects(response, reverse("horse_play", args=[game.pk]))
        self.assertEqual([s["human"] for s in game.stables], [True, False, False, True, False, False])
        self.assertContains(self.client.get(reverse("horse_games")), "Winter")

    def test_new_game_needs_a_person_and_different_names(self):
        self.assertContains(self.new_game(human_0=""), "At least one stable")
        self.assertContains(self.new_game(stable_1="BET CLUB RACING"), "different name")
        self.assertFalse(HorseGame.objects.filter(name="Winter").exists())

    def test_silks_are_chosen_for_each_stable(self):
        self.new_game(main_0="#00FF00", second_0="#112233", pattern_0="star")
        stables = HorseGame.objects.get(name="Winter").stables
        self.assertEqual(stables[0]["silks"], ["#00ff00", "#112233", "star"])
        self.assertEqual(stables[1]["silks"], list(DEFAULT_SILKS[1]))

    def test_silks_must_be_real_and_different(self):
        same = dict(zip(("main_0", "second_0", "pattern_0"), DEFAULT_SILKS[1]))
        self.assertContains(self.new_game(**same), "same silks")
        self.assertContains(self.new_game(second_0=DEFAULT_SILKS[0][0]), "two different colours")
        self.assertContains(self.new_game(main_0='red"><script>'), "Choose a colour")
        self.assertEqual(self.new_game(pattern_0="tartan").status_code, 200)
        self.assertFalse(HorseGame.objects.filter(name="Winter").exists())

    def test_save_and_reload(self):
        self.assertEqual(self.save(season=2, m=4).json(), {"revision": 1})
        self.game.refresh_from_db()
        self.assertEqual((self.game.season, self.game.meeting), (2, 5))
        self.assertEqual(self.game.state["game"]["m"], 4)
        page = self.client.get(reverse("horse_play", args=[self.game.pk]))
        self.assertEqual(page.context["saved"]["revision"], 1)

    def test_an_old_tab_cannot_overwrite(self):
        self.save(m=3)
        self.assertEqual(self.save(revision=0, m=1).status_code, 409)
        self.game.refresh_from_db()
        self.assertEqual(self.game.meeting, 4)

    def test_finished_seasons_are_recorded_once(self):
        self.save(season=2, seasons=[1])
        self.save(revision=1, season=3, seasons=[1, 2])
        self.assertEqual(HorseSeasonResult.objects.count(), 12)
        self.assertEqual(HorseSeasonResult.objects.first().profit, 1000 - 200 + 100 - 300)

    def test_broken_saves_are_refused(self):
        url = reverse("horse_save", args=[self.game.pk])
        bodies = ["", "[]", "{}", '{"revision":0,"state":{"game":{}}}', "null",
                  json.dumps({"revision": 0, "state": self.state(m=16)}),
                  "x" * (services.MAX_SAVE_BYTES + 1)]
        for body in bodies:
            response = self.client.post(url, body, content_type="application/json")
            self.assertEqual(response.status_code, 400, body[:40])
        self.game.refresh_from_db()
        self.assertEqual(self.game.revision, 0)

    def test_games_are_private(self):
        self.client.force_login(User.objects.create_user("other", password="x"))
        self.assertEqual(self.client.get(reverse("horse_play", args=[self.game.pk])).status_code, 404)
        self.assertEqual(self.save().status_code, 404)
        self.assertEqual(
            self.client.post(reverse("horse_delete", args=[self.game.pk])).status_code, 404)
        self.assertNotContains(self.client.get(reverse("horse_games")), "Continue")
        self.client.logout()
        self.assertEqual(self.client.get(reverse("horse_games")).status_code, 302)

    def test_delete(self):
        url = reverse("horse_delete", args=[self.game.pk])
        self.assertEqual(self.client.get(url).status_code, 405)
        self.client.post(url)
        self.assertFalse(HorseGame.objects.exists())

    def test_original_game_still_opens(self):
        self.assertEqual(self.client.get(reverse("horse")).status_code, 200)
        self.assertEqual(self.client.get(reverse("horse_hof")).status_code, 200)
