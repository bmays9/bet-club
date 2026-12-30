from datetime import datetime
from decimal import Decimal
from io import StringIO
from unittest import mock
from zoneinfo import ZoneInfo

from django.contrib.auth.models import User
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from bank.models import BankTransactionBatch
from groups.models import UserGroup
from score_predict.models import Fixture

from .models import (
    Game, GameLeague, Handicap, League, PlayerGame, PlayerPick, PrizePayout,
    StandingsBatch, StandingsRow, Team,
)
from .services.create_game import create_season_game
from .services.draft import sync_overall_penalties

LONDON = ZoneInfo("Europe/London")


def at(month, day, hour=12, year=2026):
    return datetime(year, month, day, hour, tzinfo=LONDON)


class SeasonPrizeTests(TestCase):
    """
    Three players and two leagues. In each league ann, bob and cat pick teams
    1-3 to win, 4-6 with a handicap and 7-9 to lose.
    """

    def setUp(self):
        self.users = [User.objects.create_user(n) for n in ("ann", "bob", "cat")]
        self.group = UserGroup.objects.create(name="G", created_by=self.users[0])
        self.group.members.add(*self.users)
        self.leagues = [
            League.objects.create(name="Premier League", code="EPL",
                                  tournament_id=17, season_id=1, season_games=38),
            League.objects.create(name="Championship", code="ECH",
                                  tournament_id=18, season_id=2, season_games=46),
        ]
        self.game = create_season_game(
            "26/27", self.group, self.users[0], self.leagues, draft_date=at(8, 1)
        )
        for user in self.users[1:]:
            PlayerGame.objects.create(game=self.game, user=user)
        sync_overall_penalties(self.game)
        Game.objects.filter(id=self.game.id).update(status="active")
        self.players = [PlayerGame.objects.get(user=u) for u in self.users]

        number = 0
        for li, league in enumerate(self.leagues):
            gl = GameLeague.objects.get(game=self.game, league=league)
            for i in range(9):
                number += 1
                team = Team.objects.create(
                    league=league, name=f"{league.code}{i + 1}", sofascore_id=number
                )
                pick_type = ("win", "handicap", "lose")[i // 3]
                PlayerPick.objects.create(
                    player_game=self.players[i % 3], game_league=gl,
                    pick_type=pick_type, team=team, pick_number=number,
                )
                if pick_type == "handicap":
                    Handicap.objects.create(game_league=gl, team=team, points=10)

    def table(self, league, when, played, wins):
        """wins: wins for teams 1-9 (the rest of their games are lost)."""
        batch = StandingsBatch.objects.create(league=league, taken_at=when)
        for i, team in enumerate(league.teams.order_by("sofascore_id")):
            StandingsRow.objects.create(
                batch=batch, team=team, position=i + 1, played=played,
                wins=wins[i], draws=0, losses=played - wins[i],
            )
        return batch

    def match(self, league, when, status=100):
        return Fixture.objects.create(
            league_id=league.tournament_id, league_short_name=league.code,
            fixture_id=Fixture.objects.count() + 1, date=when,
            home_team="A", away_team="B", status_code=status,
        )

    def play_october_and_november(self):
        """
        After October ann is well ahead. In November bob gains most: 5 wins to
        ann's 1 and cat's 0 in the Premier League, none in the Championship.
        """
        epl, ech = self.leagues
        for league in self.leagues:
            self.match(league, at(10, 31, 15))
            self.match(league, at(11, 30, 20))
            self.match(league, at(12, 2, 20))
        october = [10, 2, 1, 5, 5, 5, 4, 4, 4]
        for league in self.leagues:
            self.table(league, at(10, 31, 18), 12, october)
        self.table(epl, at(11, 30, 23), 17, [11, 7, 1, 5, 5, 5, 4, 4, 4])
        self.table(ech, at(12, 1, 1), 17, october)
        # Next month's first results must not count towards November
        self.table(epl, at(12, 2, 23), 18, [11, 7, 2, 5, 5, 6, 4, 4, 4])
        self.table(ech, at(12, 2, 23), 18, [10, 2, 2, 5, 5, 6, 4, 4, 4])

    def monthly(self, now, **options):
        out = StringIO()
        with mock.patch("django.utils.timezone.now", return_value=now):
            call_command("finalise_monthly_winners", stdout=out, **options)
        return out.getvalue()

    def awards(self):
        return PrizePayout.objects.filter(awarded_for_month__isnull=False)

    # -- Monthly prize --------------------------------------------------

    def test_month_goes_to_most_points_gained_that_month(self):
        self.play_october_and_november()
        self.monthly(at(12, 3))
        award = self.awards().get()
        self.assertEqual(award.recipient.user.username, "bob")
        self.assertEqual((award.awarded_for_month.year, award.awarded_for_month.month),
                         (2026, 11))
        # 5 wins, plus 10/38 and 10/46 handicap points a game over 5 games
        self.assertEqual(award.points, Decimal("17.41"))
        self.assertEqual(award.amount, Decimal("10.00"))  # 5.00 from each loser
        # Running again changes nothing, and the bank waits for the season's end
        self.monthly(at(12, 3))
        self.assertEqual(self.awards().count(), 1)
        self.assertFalse(BankTransactionBatch.objects.exists())

    def test_updater_awards_the_month(self):
        self.play_october_and_november()
        from updater.utils import maybe_update
        with mock.patch("django.utils.timezone.now", return_value=at(12, 3)), \
                mock.patch("updater.utils._api_call"), \
                mock.patch("golf.utils.maybe_update_rankings"), \
                mock.patch("golf.utils.maybe_update_leaderboard"):
            maybe_update()
        self.assertEqual(self.awards().count(), 1)

    def test_tied_winners_share_and_january_can_be_awarded(self):
        for league in self.leagues:
            self.match(league, at(1, 30, 15, 2027))
            self.table(league, at(1, 30, 18, 2027), 5, [3, 3, 1, 1, 1, 1, 1, 1, 1])
        self.monthly(at(2, 1, year=2027))
        self.assertEqual(
            sorted((a.recipient.user.username, a.amount) for a in self.awards()),
            [("ann", Decimal("2.50")), ("bob", Decimal("2.50"))],
        )

    def test_old_months_are_only_awarded_when_named(self):
        self.play_october_and_november()
        self.assertIn("--month 2026-11", self.monthly(at(12, 30)))
        self.assertFalse(self.awards().exists())
        self.assertIn("would go to bob", self.monthly(at(12, 30), month="2026-11", dry_run=True))
        self.assertFalse(self.awards().exists())
        self.monthly(at(12, 30), month="2026-11")
        self.assertEqual(self.awards().count(), 1)

    def test_waits_for_results_and_tables(self):
        self.play_october_and_november()
        late = self.match(self.leagues[0], at(11, 30, 21), status=0)
        self.assertIn("waiting for Premier League results", self.monthly(at(12, 1)))
        late.delete()

        # No table saved between the last November match and the first after it
        gap = StandingsBatch.objects.get(league=self.leagues[1], taken_at=at(12, 1, 1))
        gap.delete()
        self.assertIn("no Championship table", self.monthly(at(12, 3)))
        self.assertFalse(self.awards().exists())
        # An admin can name the table to use instead
        StandingsBatch.objects.filter(
            league=self.leagues[1], taken_at=at(12, 2, 23)
        ).update(is_month_end=True)
        self.monthly(at(12, 3))
        self.assertEqual(self.awards().count(), 1)

    def test_last_seasons_final_table_is_ignored(self):
        for league in self.leagues:
            self.match(league, at(5, 3, 15))
            self.table(league, at(5, 3, 18), 38, [0, 30, 0, 9, 9, 9, 9, 9, 9])
            self.match(league, at(8, 29, 15))
            self.table(league, at(8, 29, 18), 4, [4, 1, 1, 1, 1, 1, 1, 1, 1])
        self.monthly(at(9, 1))
        self.assertEqual(self.awards().get().recipient.user.username, "ann")

    # -- Pages ----------------------------------------------------------

    def test_main_page_and_money_page_agree(self):
        self.play_october_and_november()
        with mock.patch("django.utils.timezone.now", return_value=at(12, 3)):
            call_command("update_season_scores", stdout=StringIO())
            call_command("finalise_monthly_winners", stdout=StringIO())
            self.client.force_login(self.users[0])
            main = self.client.get(reverse("season_overall"))
            money = self.client.get(reverse("season_money"))
            monthly = self.client.get(reverse("season_monthly"))
            call_command("season_prize_check", stdout=StringIO())

        nets = {p["username"]: p["net_total"] for p in main.context["overall"]}
        totals = {p["username"]: p for p in money.context["player_totals"]}
        self.assertEqual(nets, {u: t["net"] for u, t in totals.items()})
        self.assertEqual(sum(nets.values()), 0)

        # What the prize tables show, less a share of prizes others won
        rows = money.context["grouped_payouts"]
        for username in ("ann", "bob", "cat"):
            expected = Decimal("0")
            for category, items in rows.items():
                for it in items:
                    if it["recipient"].user.username == username:
                        expected += it["prize_value"]
                    elif category in ("Leagues", "Monthly"):
                        expected -= it["prize_value"] / 2
            self.assertEqual(nets[username], expected, username)

        # Games: two leagues of 18 played, win + handicap - lose = 18 each
        self.assertEqual(rows["Overall"][0]["games"], 36)
        self.assertEqual(rows["Leagues"][0]["games"], 18)
        self.assertEqual(rows["Teams to Win"][0]["games"], 18)
        self.assertEqual(rows["Monthly"][0]["games"], 10)
        self.assertContains(money, "Games")
        self.assertContains(monthly, "November 2026")

    def test_pages_before_any_tables(self):
        self.client.force_login(self.users[0])
        for name in ("season_overall", "season_money", "season_monthly"):
            self.assertEqual(self.client.get(reverse(name)).status_code, 200)
