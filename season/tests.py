from datetime import datetime
from decimal import Decimal
from io import StringIO
from unittest import mock
from zoneinfo import ZoneInfo

from django.contrib.auth.models import User
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase
from django.urls import reverse

from bank.models import BankBalance, BankMessage, BankTransactionBatch
from bank.services import summarise_batch
from groups.models import UserGroup
from score_predict.models import Fixture

from .models import (
    Game, GameLeague, Handicap, League, PlayerGame, PlayerPick, PrizePayout,
    StandingsBatch, StandingsRow, Team,
)
from .services.create_game import create_season_game
from .services.draft import sync_overall_penalties
from .services.form import spread
from .services.money import get_awards, player_totals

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

    def result(self, league, when, home, away, home_score, away_score):
        match = self.match(league, when)
        match.home_team, match.away_team = home, away
        match.home_score, match.away_score = home_score, away_score
        match.save()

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

    def live_gap(self):
        """
        As in Barry's live game: no Championship table was saved between the
        last September match and October's first, August's winner sits on the
        prize's own row, and November was saved with no money.
        """
        ech = self.leagues[1]
        names = [t.name for t in ech.teams.order_by("sofascore_id")]

        def result(when, home, away, score):
            m = self.match(ech, when)
            Fixture.objects.filter(id=m.id).update(
                home_team=names[home], away_team=names[away],
                home_score=score[0], away_score=score[1])

        # 18 Sep table, bob's team 2 wins on 30 Sep, ann's team 1 on 1 Oct
        self.table(ech, at(9, 18), 0, [0] * 9)
        result(at(9, 30, 20), 1, 8, (2, 0))
        result(at(10, 1, 20), 0, 7, (1, 0))
        batch = self.table(ech, at(10, 2), 0, [0] * 9)
        for i, won, scored, conceded in ((1, 1, 2, 0), (8, 0, 0, 2), (0, 1, 1, 0), (7, 0, 0, 1)):
            batch.rows.filter(team__name=names[i]).update(
                played=1, wins=won, losses=1 - won, goals_for=scored, goals_against=conceded)

        pool = self.game.prize_pools.get(category="monthly_winner")
        pool.payouts.update(recipient=self.players[2], awarded_for_month=at(8, 31).date())
        PrizePayout.objects.create(
            prize_pool=pool, rank=11, amount=0, recipient=self.players[0],
            awarded_for_month=at(11, 1).date(), points=41)

    def test_missing_month_end_table_is_rebuilt_from_results(self):
        self.live_gap()
        now = at(12, 30)
        self.assertIn("rebuild_month_tables", self.monthly(now, month="2026-09"))
        with mock.patch("django.utils.timezone.now", return_value=now):
            before = StandingsBatch.objects.count()
            call_command("rebuild_month_tables", dry_run=True, stdout=StringIO())
            self.assertEqual(StandingsBatch.objects.count(), before)
            call_command("rebuild_month_tables", stdout=StringIO())
            call_command("rebuild_month_tables", stdout=StringIO())
        self.assertEqual(StandingsBatch.objects.count(), before + 1)
        self.monthly(now, month="2026-09")
        self.monthly(now, month="2026-10")
        won = {a.awarded_for_month.month: a for a in self.awards() if a.amount}
        self.assertEqual(won[9].recipient.user.username, "bob")
        self.assertEqual(won[9].points, Decimal("3.00"))
        self.assertEqual(won[10].recipient.user.username, "ann")
        self.assertEqual(won[10].amount, Decimal("10.00"))

    def test_table_is_not_rebuilt_if_a_result_is_missing(self):
        self.live_gap()
        Fixture.objects.filter(date=at(9, 30, 20)).update(home_score=None)
        out = StringIO()
        with mock.patch("django.utils.timezone.now", return_value=at(12, 30)):
            before = StandingsBatch.objects.count()
            call_command("rebuild_month_tables", stdout=out)
        self.assertIn("NOT rebuilt, results don't match", out.getvalue())
        self.assertEqual(StandingsBatch.objects.count(), before)

    def test_tables_saved_during_matches_are_skipped(self):
        # As on 31 October: the last table before the gap was saved with a
        # match being played, and so was the first one after it
        self.live_gap()
        ech = self.leagues[1]
        in_play = self.table(ech, at(9, 30, 21), 0, [0] * 9)
        in_play.rows.filter(team__name__in=["ECH2", "ECH9"]).update(played=1, draws=1)
        in_play = self.table(ech, at(10, 1, 21), 0, [0] * 9)
        in_play.rows.filter(
            team__name__in=["ECH2", "ECH9", "ECH1", "ECH8"]).update(played=1, draws=1)
        out = StringIO()
        with mock.patch("django.utils.timezone.now", return_value=at(12, 30)):
            call_command("rebuild_month_tables", stdout=out)
        self.assertIn("2026-09 Championship: rebuilt", out.getvalue())
        rebuilt = StandingsBatch.objects.get(source="rebuilt")
        self.assertEqual(
            list(rebuilt.rows.filter(played=1).order_by("position")
                 .values_list("team__name", "wins", "losses", "goals_for")),
            [("ECH2", 1, 0, 2), ("ECH9", 0, 1, 0)])

    def test_wrong_month_can_be_worked_out_again(self):
        self.live_gap()
        StandingsBatch.objects.all().delete()
        Fixture.objects.all().delete()
        self.play_october_and_november()
        now = at(12, 30)
        out = StringIO()
        with mock.patch("django.utils.timezone.now", return_value=now):
            call_command("season_prize_check", stdout=out)
        self.assertIn("saved as ann (41.00 pts); worked out now: bob 17.41 pts wins 10.00",
                      out.getvalue())
        self.assertIn("already awarded", self.monthly(now, month="2026-11"))
        self.monthly(now, month="2026-11", replace=True, dry_run=True)
        self.assertEqual(self.awards().get(rank=11).recipient, self.players[0])
        self.monthly(now, month="2026-11", replace=True)
        award = self.awards().get(awarded_for_month__month=11)
        self.assertEqual((award.recipient, award.amount), (self.players[1], 10))
        # August also holds the 5.00 a player, so it is never removed
        self.monthly(now, month="2026-08", replace=True)
        self.assertEqual(self.awards().get(awarded_for_month__month=8).recipient, self.players[2])

    # -- Creating a game ------------------------------------------------

    def create_from_page(self, **typed):
        self.client.force_login(self.users[0])
        return self.client.post(reverse("season_create_game"), {
            "name": "New", "group_id": self.group.id,
            "league_ids": [lg.id for lg in self.leagues], **typed,
        })

    def amounts(self, game, category):
        return dict(PrizePayout.objects.filter(
            prize_pool__game=game, prize_pool__category=category,
        ).values_list("rank", "amount"))

    def test_typed_amounts_are_used_up_to_the_draft(self):
        self.create_from_page(
            overall_penalty_2="-25", overall_penalty_3="45", league_per_player="0")
        game = Game.objects.get(name="New")
        for user in self.users[1:]:
            PlayerGame.objects.create(game=game, user=user)
        sync_overall_penalties(game)
        self.assertEqual(self.amounts(game, "overall"), {1: 0, 2: -25, 3: -45})
        self.assertEqual(
            set(PrizePayout.objects.filter(
                prize_pool__game=game, prize_pool__category="league_total",
            ).values_list("entry_fee_per_player", flat=True)), {0})

    def test_prizes_and_penalties_must_match(self):
        response = self.create_from_page(tw_best_1="50")
        self.assertContains(response, "They need to match")
        self.assertContains(response, 'value="50.00"')  # what was typed is kept
        self.assertFalse(Game.objects.filter(name="New").exists())
        self.create_from_page(tw_best_1="50", tw_worst_1="50")
        self.assertTrue(Game.objects.filter(name="New").exists())

    # -- Ties -----------------------------------------------------------

    def held(self, category):
        """[(username, rank, amount)] for one kind of prize."""
        return [(a.recipient.user.username, a.rank, a.prize_value)
                for a in get_awards(self.game) if a.prize_pool.category == category]

    def test_first_and_second_share_both_amounts(self):
        # ann and bob level, cat behind
        for league in self.leagues:
            self.table(league, at(10, 31), 12, [6, 6, 1, 5, 5, 5, 4, 4, 4])
        self.assertEqual(self.held("overall"), [
            ("ann", "1=", Decimal("15")),   # 50 for first, -20 for second
            ("bob", "1=", Decimal("15")),
            ("cat", "3", Decimal("-30")),
        ])
        # cat pays 10 a league, shared by the two winners
        self.assertEqual(self.held("league_total")[:2], [
            ("ann", "1=", Decimal("5")), ("bob", "1=", Decimal("5"))])
        self.assertEqual(sum(t["net"] for t in player_totals(self.game)), 0)

    def test_tie_running_past_the_last_paid_place(self):
        # Every team to lose is level: 30+20+10 and the penalties cancel out
        for league in self.leagues:
            League.objects.filter(id=league.id).update(name=f"League {league.id}")
            self.table(league, at(10, 31), 12, [9, 8, 7, 5, 5, 5, 4, 4, 4])
        lose = self.held("teams_to_lose")
        self.assertEqual(len(lose), 12)
        self.assertEqual({v for _, _, v in lose}, {Decimal("10"), Decimal("-10")})
        self.assertEqual(sum(t["net"] for t in player_totals(self.game)), 0)

    def test_nobody_holds_a_prize_before_a_ball_is_kicked(self):
        for league in self.leagues:
            self.table(league, at(8, 1), 0, [0] * 9)
        self.assertFalse(any(a.recipient for a in get_awards(self.game)))

    # -- End of season --------------------------------------------------

    def finish_season(self):
        for league, games in zip(self.leagues, (38, 46)):
            self.match(league, at(8, 22, 15))
            self.table(league, at(8, 22, 18), 1, [1, 0, 0, 0, 0, 0, 0, 0, 0])
            self.match(league, at(5, 9, 15, 2027))
            self.table(league, at(5, 9, 18, 2027), games, [20, 20, 9, 12, 12, 12, 8, 7, 6])

    def finalise(self, now, answer="y", **options):
        out = StringIO()
        with mock.patch("django.utils.timezone.now", return_value=now), \
                mock.patch("builtins.input", return_value=answer):
            call_command("finalise_season", game_id=self.game.id, stdout=out, **options)
        return out.getvalue()

    def test_season_end_pays_what_the_money_page_shows(self):
        self.finish_season()
        now = at(5, 10, year=2027)
        self.finalise(now, dry_run=True)
        self.finalise(now, answer="n")
        self.assertFalse(self.awards().exists())
        self.assertFalse(BankTransactionBatch.objects.exists())

        self.finalise(now)
        self.assertEqual(self.awards().count(), 2)  # August and May
        nets = {t["username"]: t["net"] for t in player_totals(Game.objects.get())}
        balances = {b.user.username: b.balance for b in BankBalance.objects.all()}
        self.assertEqual(balances, {u: n for u, n in nets.items() if n})
        self.assertEqual(sum(balances.values()), 0)
        self.assertEqual(Game.objects.get().status, "finished")
        summary = summarise_batch(BankMessage.objects.get().batch)
        self.assertEqual({r["user"].username: r["change"]
                          for c in summary["columns"] for r in c}, balances)
        self.client.force_login(self.users[0])
        self.assertEqual(self.client.get("/").status_code, 200)

        # Next season's tables don't change a finished game, or pay it twice
        for league in self.leagues:
            self.table(league, at(8, 20, year=2027), 1, [0, 0, 1, 0, 0, 0, 0, 0, 0])
        self.assertEqual(
            {t["username"]: t["net"] for t in player_totals(Game.objects.get())}, nets)
        with self.assertRaisesMessage(CommandError, "already finished"):
            self.finalise(now)

    def news(self):
        return list(self.group.news.order_by("id").values_list("text", flat=True))

    def test_news_when_the_leader_changes(self):
        self.play_october_and_november()
        call_command("update_season_scores", stdout=StringIO())
        self.assertEqual(self.news(), [])  # the lead when the news starts is not a change
        self.table(self.leagues[0], at(12, 9), 19, [11, 7, 19, 5, 5, 6, 4, 4, 4])
        for _ in range(2):
            call_command("update_season_scores", stdout=StringIO())
        text, = self.news()
        self.assertRegex(text, r"^cat now leads 26/27 with \d+(\.\d+)? points\.$")

    def test_news_of_the_month_and_the_end(self):
        self.play_october_and_november()
        self.monthly(at(12, 3))
        self.monthly(at(12, 3))
        self.assertEqual(self.news(), [
            "bob wins the November prize in 26/27 with 17.41 points. "
            "£10, paid at the end of the season."])
        self.group.news.all().delete()
        self.finish_season()
        self.finalise(at(5, 10, year=2027), force=True)
        last = self.group.news.filter(text__startswith="26/27 is over and has been paid out.")
        self.assertEqual(last.count(), 1)
        self.assertEqual(self.group.news.exclude(receiver=None).count(), 3)

    def test_season_end_refuses_when_not_ready_or_unbalanced(self):
        self.finish_season()
        now = at(5, 10, year=2027)
        PrizePayout.objects.filter(prize_pool__name="Teams to Win -- Best", rank=1).update(amount=99)
        with self.assertRaisesMessage(CommandError, "don't add up"):
            self.finalise(now, force=True)
        self.table(self.leagues[0], at(5, 10, 1, 2027), 37, [1] * 9)
        with self.assertRaisesMessage(CommandError, "not 38"):
            self.finalise(now)
        self.assertFalse(BankTransactionBatch.objects.exists())
        self.assertFalse(self.awards().exists())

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
            towin = self.client.get(reverse("season_teams_to_win"))
        self.assertEqual([t["prize"] for t in towin.context["teams"][:6]], [40, 30, 20, 10, 5, 0])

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
                    if it.recipient.user.username == username:
                        expected += it.prize_value
                    elif category in ("Leagues", "Monthly"):
                        expected -= it.prize_value / 2
            self.assertEqual(nets[username], expected, username)

        # Games: two leagues of 18 played, win + handicap - lose = 18 each
        self.assertEqual(rows["Overall"][0].games, 36)
        self.assertEqual([p["games_played"] for p in main.context["overall"]], [36, 36, 36])
        self.assertContains(main, '<td class="season-played wide-only">36</td>', count=3, html=True)
        self.assertEqual(rows["Leagues"][0].games, 18)
        self.assertEqual(rows["Teams to Win"][0].games, 18)
        self.assertEqual(rows["Monthly"][0].games, 10)
        self.assertContains(money, "Games")
        won = {m["date"].month: m["awards"] for m in monthly.context["months"] if m["awards"]}
        self.assertEqual([a.recipient.user.username for a in won[11]], ["bob"])
        self.assertEqual(sum(r["money"] for r in monthly.context["table"]["rows"]), 0)

    def test_league_without_saved_scores_still_counts(self):
        # The live main page had no Premier League: its newest table was saved,
        # but the step that saves each player's scores for it hadn't been done
        for league in self.leagues:
            self.table(league, at(10, 31), 12, [10, 2, 1, 5, 5, 5, 4, 4, 4])
        call_command("update_season_scores", stdout=StringIO())
        self.table(self.leagues[0], at(11, 7), 13, [10, 2, 2, 5, 5, 6, 4, 4, 4])

        self.client.force_login(self.users[0])
        main = self.client.get(reverse("season_overall")).context
        self.assertEqual(main["league_ranks"]["ann"], {"Premier League": 1, "Championship": 1})
        overall = {a.recipient.user.username: a.points for a in get_awards(self.game)
                   if a.prize_pool.category == "overall"}
        self.assertEqual({p["username"]: p["total_points"] for p in main["overall"]}, overall)
        leagues = self.client.get(reverse("season_by_league")).context["league_data"]
        self.assertEqual(leagues["Premier League"]["ann"]["games_played"], 13)
        mine = self.client.get(reverse("season_my_teams")).context["picks_data"]
        self.assertEqual(sum(p["our_points"] for p in mine), overall["ann"])

    def test_pages_before_any_tables(self):
        self.client.force_login(self.users[0])
        for name in ("season_overall", "season_money", "season_monthly",
                     "season_teams_to_win", "season_teams_to_lose",
                     "season_by_league", "season_my_teams", "season_form"):
            self.assertEqual(self.client.get(reverse(name)).status_code, 200)

    def test_ladder_gaps_follow_the_points(self):
        self.assertEqual(spread([100, 75, 50], 17), [0, 8, 16])
        # Close players are moved apart, and never off the end
        self.assertEqual(spread([100, 99, 98, 50], 17), [0, 1, 2, 16])
        self.assertEqual(spread([100, 51, 50, 50], 17), [0, 14, 15, 16])
        self.assertEqual(spread([5, 5], 17), [0, 1])
        # A league on a scale shared with the others
        self.assertEqual(spread([75], 17, high=100, low=50), [8])

    def test_week_and_last_five_games_come_from_results(self):
        epl = self.leagues[0]
        # Bob's handicap team: six wins, then a draw this week. Ann's team to
        # lose won this week.
        for day in (1, 4, 7, 10, 13, 16):
            self.result(epl, at(11, day, 15), "EPL5", "X", 1, 0)
        self.result(epl, at(11, 28, 15), "X", "EPL5", 2, 2)
        self.result(epl, at(11, 28, 15), "EPL7", "X", 3, 0)
        self.table(epl, at(11, 28, 18), 7, [0] * 9)
        self.result(epl, at(11, 30, 15), "EPL5", "X", 5, 0)  # not in the table yet
        self.client.force_login(self.users[0])
        with mock.patch("django.utils.timezone.now", return_value=at(11, 30, 17)):
            main = self.client.get(reverse("season_overall")).context
            form = self.client.get(reverse("season_form")).context
        tables = {
            t["title"]: {r["player_game"].user.username: r for r in t["rows"]}
            for t in main["form_tables"]
        }
        self.assertEqual(list(tables), ["Season", "Week", "Month", "Last 5 games"])
        week, last = tables["Week"], tables["Last 5 games"]
        # Handicap of 10 over 38 games
        self.assertEqual(week["bob"]["total"], Decimal("1.26"))
        self.assertEqual((week["ann"]["total"], week["ann"]["played"]), (-3, -1))
        self.assertIsNone(week["ann"]["per_game"])
        self.assertEqual(last["bob"]["total"], Decimal("14.32"))  # 4 x 3 + 1 + 50/38
        team = next(t for t in form["teams"] if t["team"].name == "EPL5")
        self.assertEqual("".join(m["result"] for m in team["matches"]), "WWWWD")

    def test_teams_to_lose_rank_by_points_dropped(self):
        epl = self.leagues[0]
        for day in (1, 4, 7, 10, 13):
            self.result(epl, at(11, day, 15), "EPL1", "X", 1, 0)   # to win: 15
            self.result(epl, at(11, day, 15), "EPL7", "Y", 0, 1)   # to lose: lost all
        for day in (4, 7, 10, 13):
            self.result(epl, at(11, day, 15), "EPL2", "Z", 1, 0)   # to win: 12
        self.result(epl, at(11, 13, 15), "EPL8", "Q", 0, 1)        # one game, lost
        self.table(epl, at(11, 13, 18), 5, [5, 4, 0, 0, 0, 0, 0, 0, 0])
        self.client.force_login(self.users[0])
        teams = self.client.get(reverse("season_form")).context["teams"]
        found = [t["team"].name for t in teams if t["played"]]
        self.assertEqual(found, ["EPL1", "EPL7", "EPL2", "EPL8"])
        self.assertEqual(teams[1]["points"], 0)  # still shows its own points

    def test_points_history_leaves_out_last_season(self):
        for league in self.leagues:
            self.table(league, at(5, 3), 38, [20] * 9)
            self.table(league, at(8, 15), 1, [1, 0, 0, 0, 0, 0, 0, 0, 0])
            self.table(league, at(8, 22), 2, [2, 0, 0, 0, 0, 0, 1, 0, 0])
        self.client.force_login(self.users[0])
        history = self.client.get(reverse("season_overall")).context["history"]
        self.assertEqual(history["dates"], ["15 Aug", "22 Aug"])
        ann = next(p for p in history["players"] if p["name"] == "ann")
        # Two leagues, each with 10 handicap points over 38 or 46 games
        self.assertEqual(ann["points"], [6.48, 6.96])
        self.assertTrue(ann["me"])
        self.assertEqual([p["places"] for p in history["players"]], [[1, 1], [2, 2], [2, 2]])

    def test_styling_address_changes_with_the_file(self):
        self.client.force_login(self.users[0])
        page = self.client.get(reverse("season_overall"))
        self.assertRegex(page.content.decode(), r"css/custom_style\.css\?v=[0-9a-f]{8}")

    def test_player_page_adds_up_and_is_private_to_the_group(self):
        self.play_october_and_november()
        self.client.force_login(self.users[0])
        nets = {t["player_game"].id: t["net"] for t in player_totals(self.game)}
        for player in self.players:
            page = self.client.get(reverse("season_player", args=[player.id])).context
            self.assertEqual(page["net"], nets[player.id])
            self.assertEqual(sum(m["amount"] for m in page["money"]), page["net"])
            self.assertEqual(sum(t["our_points"] for t in page["squad"]["teams"]),
                             page["squad"]["points"])
        self.client.force_login(User.objects.create_user("stranger"))
        url = reverse("season_player", args=[self.players[0].id])
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_summary_shows_the_gap(self):
        for league in self.leagues:
            self.table(league, at(10, 31), 12, [10, 2, 1, 5, 5, 5, 4, 4, 4])
        found = {}
        for user in self.users:
            self.client.force_login(user)
            context = self.client.get(reverse("season_overall")).context
            found[user.username] = context["summary"]
        points = {p["username"]: p["total_points"] for p in context["overall"]}
        self.assertEqual(found["ann"]["gap"], points["ann"] - points["bob"])
        self.assertEqual(found["cat"]["gap"], points["ann"] - points["cat"])
        self.assertEqual(found["ann"]["best"]["place"], 1)
        # Each league's win and handicap games, less its lose games
        self.assertEqual(found["ann"]["season_games"], 38 + 46)
