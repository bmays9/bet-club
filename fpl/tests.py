from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from bank.models import BankBalance, BankTransactionBatch
from bank.views import get_game_pnl
from groups.models import UserGroup
from player_messages.reminders import get_reminders

from . import api, services
from .api import FplError
from .models import FplLeague, FplTransfer

START = timezone.now().replace(microsecond=0)


def team(entry_id, manager, rank, scores, transfers=()):
    return {"entry_id": entry_id, "name": f"Team {entry_id}", "manager": manager,
            "rank": rank, "last_rank": rank, "total": sum(scores),
            "scores": dict(enumerate(scores, 1)), "transfers": list(transfers)}


def league_data(**changes):
    return {
        "name": "Cup", "created": "2026", "start_event": 1, "event": 3,
        "event_finished": True, "next_deadline": START + timedelta(days=3), "season_over": False,
        "teams": [
            team(1, "Josh Outside", 1, [50, 60, 70]),
            team(2, "Barry M", 2, [60, 40, 50], [(START, 2, "In", "Out")]),
            team(3, "Chris P", 3, [40, 45, 50]),
            team(4, "Nick P", 4, [10, 20, 90]),
        ], **changes,
    }


class FplTests(TestCase):
    def setUp(self):
        self.users = [User.objects.create_user(n) for n in ("barry", "chris", "nick")]
        self.barry, self.chris, self.nick = self.users
        self.group = UserGroup.objects.create(name="Club", created_by=self.barry)
        self.group.members.add(*self.users)
        self.client.force_login(self.barry)
        self.league = self.add(match=True)

    def add(self, kind="main", match=False, stake=Decimal("20"), **changes):
        league = services.save_league(self.group, kind, 5, league_data(**changes))
        league.stake = stake
        league.save()
        if match:
            for entry_id, user in zip((2, 3, 4), self.users):
                league.teams.filter(entry_id=entry_id).update(user=user)
        return league

    def balances(self):
        return {b.user.username: b.balance for b in BankBalance.objects.select_related("user")}

    def page(self, **query):
        return self.client.get(reverse("fantasy"), query)

    # --- Money ---

    def test_outsider_at_the_top_is_left_out_of_the_money(self):
        pot, leaders, nets = services.money(self.league, list(self.league.teams.all()))
        self.assertEqual((pot, [t.user for t in leaders]), (40, [self.barry]))
        self.assertEqual(sorted(nets.values()), [-20, -20, 40])

    def test_losers_pay_the_winner_once_when_the_season_ends(self):
        self.assertFalse(services.settle(self.league))
        self.assertEqual(self.balances(), {})
        services.save_league(self.group, "main", 5, league_data(season_over=True))
        self.assertTrue(services.settle(self.league))
        self.assertFalse(services.settle(self.league))
        self.assertEqual(self.balances(), {"barry": 40, "chris": -20, "nick": -20})
        self.assertEqual(get_game_pnl(self.barry, self.group)["Fantasy"]["net"], 40)
        self.assertContains(self.page(), "won &pound;40")

    def test_tied_winners_share(self):
        data = league_data(season_over=True)
        data["teams"][2]["rank"] = 2
        services.save_league(self.group, "main", 5, data)
        services.settle(self.league)
        self.assertEqual(self.balances(), {"barry": 10, "chris": 10, "nick": -20})

    def test_no_payout_until_teams_are_matched(self):
        self.league.teams.update(user=None)
        services.save_league(self.group, "main", 5, league_data(season_over=True))
        self.assertFalse(services.settle(self.league))
        ids = {t.entry_id: t.id for t in self.league.teams.all()}
        self.client.post(reverse("fpl_save_teams", args=[self.league.id]), {
            "stake": "20", f"team_{ids[2]}": self.barry.id, f"team_{ids[3]}": self.chris.id,
        })
        self.assertEqual(self.balances(), {"barry": 20, "chris": -20})

    def test_matching_is_fixed_after_the_payout(self):
        services.save_league(self.group, "main", 5, league_data(season_over=True))
        services.settle(self.league)
        self.client.post(reverse("fpl_save_teams", args=[self.league.id]), {"stake": "50"})
        self.assertEqual(self.league.teams.filter(user=None).count(), 1)
        self.assertEqual(BankTransactionBatch.objects.count(), 1)

    # --- Saving ---

    def test_fetching_again_keeps_matches_and_adds_nothing_twice(self):
        data = league_data()
        data["teams"][1]["scores"][3] = 55
        services.save_league(self.group, "main", 5, data, league=self.league)
        barry = self.league.teams.get(entry_id=2)
        self.assertEqual(barry.user, self.barry)
        self.assertEqual([s.points for s in barry.scores.all()], [60, 40, 55])
        self.assertEqual(FplTransfer.objects.count(), 1)

    def test_next_seasons_league_with_the_same_id_changes_nothing(self):
        data = league_data(created="2027", teams=[team(9, "Somebody", 1, [1])])
        league = services.save_league(self.group, "main", 5, data, league=self.league)
        self.assertEqual(league.teams.count(), 4)
        self.assertFalse(services.is_due(league, START + timedelta(days=30)))
        self.assertFalse(services.settle(league))

    def news(self):
        return list(self.group.news.order_by("id").values_list("text", flat=True))

    def test_news_only_when_a_finished_gameweek_changes_the_leader(self):
        # Where things stand when the news starts is not a change
        services.report_gameweek(self.league)
        services.report_gameweek(self.league)
        self.assertEqual(
            self.news(), ["nick scored the most in gameweek 3 of the Fantasy main game, 90 points."])
        teams = league_data()["teams"][1:]
        teams = [dict(t, rank=i, total=t["total"] + 50, scores={**t["scores"], 4: 50})
                 for i, t in enumerate(teams, 1)]
        for finished in (False, True, True):
            services.report_gameweek(services.save_league(
                self.group, "main", 5, league_data(event=4, event_finished=finished, teams=teams)))
            if not finished:
                self.assertEqual(len(self.news()), 1)
        self.assertEqual(self.news()[1:], [
            "barry, chris and nick scored the most in gameweek 4 of the Fantasy main game, 50 points.",
            "barry now leads the Fantasy main game with 200 points.",
        ])

    def test_reminder_a_day_before_the_deadline(self):
        now = timezone.now()
        for hours, expected in ((30, []), (5, ["do"]), (-1, [])):
            FplLeague.objects.update(next_deadline=now + timedelta(hours=hours))
            self.assertEqual([r.kind for r in get_reminders(self.barry)], expected)
        FplLeague.objects.update(next_deadline=now + timedelta(hours=5))
        key = get_reminders(self.barry)[0].key
        self.client.post(reverse("dismiss_reminder"), {"key": key})
        self.assertEqual(get_reminders(self.barry), [])
        self.assertEqual(len(get_reminders(self.chris)), 1)

    def test_when_to_fetch(self):
        def due(hours, **changes):
            league = FplLeague(event=3, event_finished=True, checked_at=START,
                               next_deadline=START + timedelta(days=3))
            for name, value in changes.items():
                setattr(league, name, value)
            return services.is_due(league, START + timedelta(hours=hours))
        self.assertFalse(due(2))
        self.assertTrue(due(13))
        self.assertTrue(due(2, event_finished=False))
        self.assertFalse(due(0.5, event_finished=False))
        self.assertTrue(due(2, next_deadline=START + timedelta(hours=1)))
        self.assertFalse(due(99, season_over=True))

    def test_failed_fetch_waits_and_keeps_the_table(self):
        FplLeague.objects.update(checked_at=None)
        with patch.object(services, "fetch_league", side_effect=FplError("down")) as fetch:
            services.maybe_update_fpl()
            services.maybe_update_fpl()
        self.assertEqual(fetch.call_count, 1)
        self.assertEqual(self.league.teams.count(), 4)

    # --- Pages ---

    def test_page_shows_each_game(self):
        self.add("draft", stake=Decimal("10"))
        main = self.page()
        self.assertContains(main, "Josh Outside")
        self.assertContains(main, "would win &pound;40")
        self.assertEqual(main.context["history"]["players"][1]["places"], [1, 2, 2])
        draft = self.page(league="draft")
        self.assertEqual(draft.context["league"].kind, "draft")
        self.assertNotContains(draft, "would win")  # nobody matched yet

    def test_page_without_leagues_or_groups(self):
        FplLeague.objects.all().delete()
        self.assertContains(self.page(), "been added yet")
        self.client.force_login(User.objects.create_user("new"))
        self.assertContains(self.page(group="x"), "Join a group")

    def test_same_person_is_suggested_in_the_other_game(self):
        draft = self.add("draft")
        self.chris.username = "rhino"
        self.chris.save()
        suggested = services.suggest_users(draft, list(self.group.members.all()))
        names = {t.manager: suggested.get(t.id) for t in draft.teams.all()}
        self.assertEqual(names, {"Josh Outside": None, "Barry M": self.barry.id,
                                 "Chris P": self.chris.id, "Nick P": self.nick.id})
        self.assertFalse(draft.teams.filter(user__isnull=False).exists())

    def test_one_team_each(self):
        teams = list(self.league.teams.all())
        self.client.post(reverse("fpl_save_teams", args=[self.league.id]), {
            "stake": "20", f"team_{teams[0].id}": self.nick.id, f"team_{teams[1].id}": self.nick.id,
        })
        self.assertEqual(self.league.teams.get(entry_id=2).user, self.barry)

    def test_only_the_groups_creator_can_set_up(self):
        self.client.force_login(self.chris)
        self.assertEqual(self.client.get(reverse("fpl_setup", args=[self.group.id])).status_code, 403)
        for name in ("fpl_save_teams", "fpl_refresh"):
            self.assertEqual(self.client.post(reverse(name, args=[self.league.id])).status_code, 403)

    def test_adding_a_league(self):
        with patch("fpl.views.fetch_league", return_value=league_data(name="New")) as fetch:
            self.client.post(reverse("fpl_choose_league", args=[self.group.id, "main"]), {
                "link": "https://fantasy.premierleague.com/en/leagues/77/standings/c", "stake": "15"})
        fetch.assert_called_once_with("main", 77)
        page = self.page()
        self.assertEqual((page.context["league"].name, page.context["league"].stake), ("New", Decimal("15")))

    def test_links(self):
        self.assertEqual(api.find_league_id("main", " 123 "), 123)
        with patch.object(api, "_get", return_value={"entry": {"league_set": [24]}}) as get:
            self.assertEqual(api.find_league_id("draft", "https://draft.premierleague.com/en/entry/9/event/1"), 24)
        self.assertTrue(get.call_args[0][1].endswith("/entry/9/history"))
        for bad in ("https://draft.premierleague.com/en/league", "", "9" * 30):
            with self.assertRaises(FplError):
                api.find_league_id("main", bad)
