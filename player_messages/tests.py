from datetime import timedelta
from unittest import mock

from django.contrib.auth.models import User
from django.core.management import call_command
from django.db import DatabaseError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from bank.models import RealMoneyPayment
from groups.models import UserGroup
from lms.models import LMSEntry, LMSGame, LMSPick, LMSRound
from score_predict.models import Fixture, GameEntry, GameInstance, GameTemplate, Prediction
from season.models import DraftSlotSeason, Game, PlayerGame, SeasonDraft

from .models import News
from .reminders import get_reminders


class MessageTests(TestCase):
    """ann, bob and cat are in one group. ann created it."""

    def setUp(self):
        self.users = [User.objects.create_user(n) for n in ("ann", "bob", "cat")]
        self.ann, self.bob, self.cat = self.users
        self.group = UserGroup.objects.create(name="G", created_by=self.ann)
        self.group.members.add(*self.users)
        self.now = timezone.now()
        self.client.force_login(self.ann)

    def news(self):
        return list(News.objects.order_by("id").values_list("text", flat=True))

    def kinds(self, user):
        return [(r.kind, r.title) for r in get_reminders(user)]

    def fixture(self, number, hours, home=None, away=None, template=None):
        return Fixture.objects.create(
            fixture_id=number, league_id=17, league_short_name="EPL", gametemplate=template,
            date=self.now + timedelta(hours=hours),
            home_team=home or f"Home {number}", away_team=away or f"Away {number}",
        )

    def finish(self, fixture, home, away):
        Fixture.objects.filter(pk=fixture.pk).update(
            status_code=100, home_score=home, away_score=away,
            date=self.now - timedelta(hours=3))

    # -- Last Man Standing ---------------------------------------------

    def lms(self, hours=5, players=(), number=1, **options):
        game = LMSGame.objects.create(group=self.group, league="EPL", **options)
        for user in players:
            LMSEntry.objects.create(game=game, user=user)
        round_obj = LMSRound.objects.create(
            game=game, round_number=number, start_date=self.now + timedelta(hours=hours),
            end_date=self.now + timedelta(hours=hours + 30))
        # 100 on, so as not to clash with Score Predict's matches
        fixtures = [self.fixture(100 + i, hours + 2 * i, f"Home {i}", f"Away {i}")
                    for i in range(3)]
        round_obj.fixtures.set(fixtures)
        return game, round_obj, fixtures

    def update_lms(self):
        with mock.patch("lms.management.commands.update_lms_results.Command"
                        ".refresh_fixtures_if_stale"):
            call_command("update_lms_results", verbosity=0, stdout=mock.Mock())

    def test_lms_reminder_until_the_pick_is_made(self):
        game, round_obj, fixtures = self.lms(players=[self.ann])
        home, pick = reverse("index"), reverse("lms_pick", args=[game.id, round_obj.id])
        self.assertEqual(self.kinds(self.ann), [("do", "Last Man Standing")])
        self.assertEqual(self.kinds(self.bob), [("invite", "Last Man Standing")])
        self.assertContains(self.client.get(home), "Pick your Premier League team for round 1", 1)
        # Every page has it, except the ones that ask for the pick themselves
        self.assertContains(self.client.get(reverse("fantasy")), "bc-remind-row", 1)
        for page in (pick, reverse("lms_game_detail", args=[game.id])):
            self.assertNotContains(self.client.get(page), "bc-remind-row")

        self.client.post(pick, {"team_name": "Home 1"})
        self.assertEqual(self.kinds(self.ann), [("on", "Last Man Standing")])
        self.assertEqual(self.news(), ["ann has entered Premier League Last Man Standing."])
        self.assertContains(
            self.client.get(home), "You have entered Premier League Last Man Standing.")
        self.client.force_login(self.bob)
        self.assertContains(
            self.client.get(home), "ann has entered Premier League Last Man Standing.")

    def test_lms_entry_only_counts_with_a_pick(self):
        game, round_obj, fixtures = self.lms()
        pick = reverse("lms_pick", args=[game.id, round_obj.id])
        self.assertEqual(self.client.get(pick).status_code, 200)
        self.client.post(pick, {"team_name": ""})
        self.client.post(pick, {"team_name": "Nobody"})
        self.assertFalse(LMSEntry.objects.exists())
        self.client.post(pick, {"team_name": "Home 1"})
        self.assertEqual(LMSEntry.objects.get().picks.get().team_name, "Home 1")

    def test_lms_picks_close_at_the_deadline(self):
        # The first match has started, the other two have not
        game, round_obj, fixtures = self.lms(hours=-1, players=[self.ann])
        detail = reverse("lms_game_detail", args=[game.id])
        pick = reverse("lms_pick", args=[game.id, round_obj.id])
        for page in (detail, reverse("lms_dashboard")):
            self.assertContains(self.client.get(page), "disabled>Picks closed</button>")
            self.assertNotContains(self.client.get(page), pick)
        self.client.post(pick, {"team_name": "Home 2"})
        self.assertFalse(LMSPick.objects.exists())

        # The other deadline lets a player pick a later match, but nobody new join
        LMSGame.objects.update(deadline_mode="extended")
        self.assertContains(self.client.get(detail), pick)
        self.client.post(pick, {"team_name": "Home 0"})
        self.assertFalse(LMSPick.objects.exists())
        self.client.post(pick, {"team_name": "Home 2"})
        self.assertEqual(LMSPick.objects.count(), 1)
        self.client.force_login(self.bob)
        self.assertContains(self.client.get(detail), "disabled>Entries closed</button>")
        self.client.post(pick, {"team_name": "Home 2"})
        self.assertEqual(LMSEntry.objects.count(), 1)

    def pick(self, game, round_obj, user, fixture):
        return LMSPick.objects.create(
            entry=LMSEntry.objects.get(game=game, user=user), round=round_obj,
            fixture=fixture, team_name=fixture.home_team)

    def test_lms_extended_round_waits_for_everyone_to_pick(self):
        for rule in ("random_team", "elimination"):
            with self.subTest(rule=rule):
                Fixture.objects.all().delete()
                LMSGame.objects.all().delete()
                game, round_obj, fixtures = self.lms(
                    hours=-3, players=[self.ann, self.bob], number=2,
                    deadline_mode="extended", no_pick_rule=rule)
                LMSRound.objects.update(auto_pick_team="Away 2")
                self.pick(game, round_obj, self.ann, fixtures[0])
                self.finish(fixtures[0], 2, 0)
                self.update_lms()
                round_obj.refresh_from_db()
                self.assertFalse(round_obj.completed)
                self.assertEqual(LMSPick.objects.count(), 1)

                # The last match kicks off, before the round's end date
                Fixture.objects.filter(pk=fixtures[2].pk).update(
                    date=self.now - timedelta(minutes=5))
                self.update_lms()
                bob = LMSEntry.objects.get(user=self.bob)
                if rule == "random_team":
                    self.assertEqual(bob.picks.get().team_name, "Away 2")
                else:
                    self.assertFalse(bob.alive)

    def test_lms_picks_are_shown_after_the_deadline(self):
        game, round_obj, fixtures = self.lms(
            players=self.users, number=2, no_pick_rule="random_team")
        self.pick(game, round_obj, self.bob, fixtures[1])
        detail = reverse("lms_game_detail", args=[game.id])
        page = self.client.get(detail)
        self.assertNotContains(page, "Home 1")
        self.assertNotContains(page, "Missed Deadline")

        Fixture.objects.filter(pk=fixtures[0].pk).update(date=self.now - timedelta(minutes=5))
        page = self.client.get(detail)
        self.assertContains(page, "Home 1")
        # ann and cat, in the player list and the table, and ann's own notice
        self.assertContains(page, "Missed Deadline", count=5)
        self.assertContains(self.client.get(reverse("lms_dashboard")), "Missed Deadline")

        LMSRound.objects.update(start_date=self.now - timedelta(minutes=5), auto_pick_team="Away 2")
        self.update_lms()
        page = self.client.get(detail)
        self.assertNotContains(page, "Missed Deadline")
        self.assertContains(page, "Away 2")

    def test_lms_extended_picks_stay_hidden_until_everyone_has_picked(self):
        # Round 1 has started, so nobody new can join
        game, round_obj, fixtures = self.lms(
            hours=-1, players=[self.ann, self.bob], deadline_mode="extended")
        self.pick(game, round_obj, self.bob, fixtures[1])
        detail = reverse("lms_game_detail", args=[game.id])
        self.assertNotContains(self.client.get(detail), "Home 1")
        self.pick(game, round_obj, self.ann, fixtures[2])
        self.assertContains(self.client.get(detail), "Home 1")

    def test_lms_reminder_follows_the_deadline(self):
        game, _, fixtures = self.lms(hours=-1, players=[self.ann], number=2)
        self.assertEqual(self.kinds(self.ann), [])
        # Later kick-offs can still be picked with the other deadline
        LMSGame.objects.update(deadline_mode="extended")
        self.assertEqual(self.kinds(self.ann), [("do", "Last Man Standing")])
        LMSEntry.objects.update(alive=False)
        self.assertEqual(self.kinds(self.ann), [])

    def test_lms_round_and_winner_news(self):
        dan = User.objects.create_user("dan")
        game, round_obj, fixtures = self.lms(players=[*self.users, dan])
        for user, fixture in zip(self.users, fixtures):
            LMSPick.objects.create(
                entry=game.entries.get(user=user), round=round_obj, fixture=fixture,
                team_name=fixture.home_team)
        for fixture, score in zip(fixtures, ((2, 0), (1, 0), (1, 1))):
            self.finish(fixture, *score)
        LMSRound.objects.update(start_date=self.now - timedelta(hours=4))
        self.update_lms()
        self.update_lms()
        self.assertCountEqual(self.news(), [
            "cat is out of Premier League Last Man Standing in round 1: Home 2 drew.",
            "dan is out of Premier League Last Man Standing in round 1: no pick was made.",
            "Round 1 of Premier League Last Man Standing is over. 2 of 4 players still in.",
        ])

        News.objects.all().delete()
        last = LMSRound.objects.create(
            game=game, round_number=2, start_date=self.now - timedelta(hours=4),
            end_date=self.now - timedelta(hours=1))
        for number, user, score in ((10, self.ann, (1, 0)), (11, self.bob, (0, 1))):
            fixture = self.fixture(number, 1)
            self.finish(fixture, *score)
            last.fixtures.add(fixture)
            LMSPick.objects.create(entry=game.entries.get(user=user), round=last,
                                   fixture=fixture, team_name=fixture.home_team)
        self.update_lms()
        self.assertEqual(self.news(), [
            "bob is out of Premier League Last Man Standing in round 2: Home 11 lost.",
            "ann is the last one standing in the Premier League game and wins £20.",
        ])

    def test_lms_nobody_left(self):
        game, round_obj, fixtures = self.lms(hours=-3, players=[self.ann, self.bob])
        self.update_lms()
        self.assertEqual(self.news()[-1], "Nobody is left standing in the Premier League game, "
                                          "so it ends with no winner and nobody pays.")

    def test_lms_automatic_pick_is_private(self):
        game, round_obj, fixtures = self.lms(
            hours=-3, players=[self.ann, self.bob], no_pick_rule="random_team")
        LMSRound.objects.update(auto_pick_team="Away 2")
        self.update_lms()
        mine = News.objects.get(receiver=self.ann)
        self.assertEqual(mine.text, "You didn't pick in round 1, so you have Away 2 "
                                    "in Premier League Last Man Standing.")
        home = self.client.get(reverse("index")).content.decode()
        self.assertEqual(home.count("so you have Away 2"), 1)

    # -- Score Predict -------------------------------------------------

    def scores(self, matches=3):
        today = timezone.localdate()
        period = GameTemplate.objects.create(
            slug="SP1", week=1, start_date=today, end_date=today + timedelta(days=3),
            game_type="weekend")
        return period, [self.fixture(i, 5 + i, template=period) for i in range(matches)]

    def test_score_predict_invitation_can_be_turned_down(self):
        self.scores()
        self.assertEqual(self.kinds(self.ann), [("invite", "Score Predict")])
        page = self.client.get(reverse("fantasy"))
        self.assertContains(page, "bc-remind-calm")
        key = get_reminders(self.ann)[0].key
        response = self.client.post(
            reverse("dismiss_reminder"), {"key": key, "next": "https://example.com/"})
        self.assertRedirects(response, reverse("index"))
        self.assertNotContains(self.client.get(reverse("fantasy")), "bc-remind")
        # Still on the home page for a change of mind, and still there for others
        self.assertEqual(self.kinds(self.ann), [("on", "Score Predict")])
        self.assertEqual(self.kinds(self.bob), [("invite", "Score Predict")])

    def test_score_predict_leader_and_winner_news(self):
        period, fixtures = self.scores()
        game = GameInstance.objects.create(template=period, group=self.group)
        for user, goals in zip(self.users, (1, 2, 3)):
            GameEntry.objects.create(game=game, player=user)
            for fixture in fixtures:
                Prediction.objects.create(
                    game_instance=game, player=user, fixture=fixture,
                    predicted_home_score=goals, predicted_away_score=0)
        self.finish(fixtures[0], 1, 0)
        for _ in range(2):
            call_command("update_scores", verbosity=0, stdout=mock.Mock())
        self.assertEqual(self.news(), [
            "ann now leads Score Predict with 10 points, 1 of 3 matches played."])

        # A new leader the same day takes the place of the first message
        self.finish(fixtures[1], 2, 0)
        Prediction.objects.filter(player=self.ann, fixture=fixtures[1]).update(
            predicted_home_score=0, predicted_away_score=5)
        call_command("update_scores", verbosity=0, stdout=mock.Mock())
        self.assertEqual(self.news(), [
            "bob now leads Score Predict with 15 points, 2 of 3 matches played."])

        self.finish(fixtures[2], 2, 0)
        call_command("update_scores", verbosity=0, stdout=mock.Mock())
        self.assertEqual(self.news()[1:], ["bob wins Score Predict with 25 points "
                                           "and takes the £15 pot."])

    # -- Season draft --------------------------------------------------

    def test_season_reminders(self):
        game = Game.objects.create(
            name="26/27", group=self.group, created_by=self.ann, status="open",
            draft_date=self.now - timedelta(hours=1))
        players = [PlayerGame.objects.create(game=game, user=u) for u in self.users[:2]]
        self.assertEqual([r.button for r in get_reminders(self.ann)], ["Start draft"])
        self.assertEqual(self.kinds(self.bob), [])
        self.assertEqual(self.kinds(self.cat), [("invite", "Season")])
        Game.objects.update(status="draft")
        draft = SeasonDraft.objects.create(game=game)
        for number, player in enumerate(players, 1):
            DraftSlotSeason.objects.create(draft=draft, player_game=player, pick_number=number)
        self.assertEqual(self.kinds(self.ann), [("do", "Season")])
        self.assertEqual(
            [r.detail for r in get_reminders(self.bob)], ["26/27. Waiting for ann to pick."])

    # -- Payments ------------------------------------------------------

    def test_payment_reminder_and_answer(self):
        payment = RealMoneyPayment.objects.create(
            group=self.group, payer=self.bob, receiver=self.ann, amount=5)
        self.assertEqual(self.kinds(self.ann), [("do", "Payment to confirm")])
        self.assertEqual(self.kinds(self.bob), [])
        self.assertContains(self.client.get(reverse("fantasy")), "bob says they paid you £5.00.")
        # The home page has its own buttons for it
        self.assertNotContains(self.client.get(reverse("index")), "bc-remind-row")
        self.client.post(reverse("confirm_payment", args=[payment.id]), {"action": "confirm"})
        self.assertEqual(self.kinds(self.ann), [])
        item = News.objects.get()
        self.assertEqual((item.receiver, item.text), (self.bob, "ann confirmed your payment of £5."))
        self.assertNotContains(self.client.get(reverse("index")), "confirmed your payment")

    # -- In general ----------------------------------------------------

    def test_most_urgent_first(self):
        self.scores()
        self.lms(hours=30, players=[self.ann])
        RealMoneyPayment.objects.create(
            group=self.group, payer=self.bob, receiver=self.ann, amount=5)
        self.assertEqual(
            [r.title for r in get_reminders(self.ann)],
            ["Payment to confirm", "Last Man Standing", "Score Predict"])

    def test_a_fault_stops_neither_the_game_nor_the_page(self):
        game, round_obj, _ = self.lms(players=[self.ann])
        with mock.patch.object(News.objects, "get_or_create", side_effect=DatabaseError), \
                self.assertLogs("player_messages.news", "ERROR"):
            self.client.post(
                reverse("lms_pick", args=[game.id, round_obj.id]), {"team_name": "Home 1"})
        self.assertEqual(LMSPick.objects.count(), 1)
        with mock.patch("player_messages.templatetags.reminders.reminders_for",
                        side_effect=DatabaseError), \
                self.assertLogs("player_messages.templatetags.reminders", "ERROR"):
            self.assertEqual(self.client.get(reverse("fantasy")).status_code, 200)

    def test_pages_for_people_without_groups_or_accounts(self):
        self.client.force_login(User.objects.create_user("new"))
        self.assertContains(self.client.get(reverse("index")), "You aren't in a group yet")
        self.client.logout()
        self.assertEqual(self.client.get(reverse("scores")).status_code, 200)
