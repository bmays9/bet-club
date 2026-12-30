from datetime import datetime, timedelta, timezone as dt_timezone
from decimal import Decimal
from unittest import mock

from django.contrib.auth.models import User
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from bank.models import BankBalance, BankTransactionBatch
from groups.models import UserGroup

from .management.commands.update_leaderboard import save_leaderboard
from .models import (
    DraftPick, DraftSlot, EventEntry, GolfEvent, GolfGame, GolfGameEntry,
    Golfer, GolfTour, GolferScore, RolloverPot,
)
from .services.scoring import settle_game
from .utils import advance_drafts, maybe_update_leaderboard

THURSDAY = datetime(2026, 5, 28, tzinfo=dt_timezone.utc)
FETCH = "golf.management.commands.update_leaderboard.fetch_leaderboard"


def leaderboard(round_num, status, totals, out=None, position=None):
    """API response. totals: golfer_id -> score vs par. out: golfer_id -> status."""
    out = out or {}
    rows = []
    for rank, (gid, total) in enumerate(sorted(totals.items(), key=lambda x: x[1]), 1):
        played = min(round_num, 2) if out.get(gid) == "cut" else round_num
        rows.append({
            "playerId": gid, "firstName": "Golfer", "lastName": gid,
            "status": out.get(gid, "active"),
            "position": position or ("CUT" if gid in out else str(rank)),
            "total": f"{total:+d}" if total else "E", "thru": "F",
            "rounds": [
                {"roundId": {"$numberInt": str(r)},
                 "strokes": {"$numberInt": str(72 + (total if r == 1 else 0))},
                 "scoreToPar": str(total if r == 1 else 0)}
                for r in range(1, played + 1)
            ],
        })
    data = {"roundId": {"$numberInt": str(round_num)}, "leaderboardRows": rows}
    if status is not None:
        data["status"] = status
    return data


class GolfGameTests(TestCase):
    """Three players: ann has golfers 1-5, bob 6-10, cat 11-15."""

    def setUp(self):
        self.players = [User.objects.create_user(n) for n in ("ann", "bob", "cat")]
        self.group = UserGroup.objects.create(name="G", created_by=self.players[0])
        self.group.members.add(*self.players)
        tour = GolfTour.objects.create(season_id=2026, tour_id=1, tour_name="PGA")
        self.event = GolfEvent.objects.create(
            tourn_id="014", name="Open", tour=tour, year=2026, status="Scheduled",
            start_date=THURSDAY, end_date=THURSDAY + timedelta(days=3),
        )
        self.game = GolfGame.objects.create(
            event=self.event, group=self.group, created_by=self.players[0],
            status=GolfGame.Status.ACTIVE,
        )
        number = 0
        for position, user in enumerate(self.players, 1):
            entry = GolfGameEntry.objects.create(
                game=self.game, user=user, draft_position=position
            )
            for rnd in range(1, 6):
                number += 1
                golfer = Golfer.objects.create(
                    golfer_id=str(number), first_name="Golfer", last_name=str(number)
                )
                EventEntry.objects.create(event=self.event, golfer=golfer)
                slot = DraftSlot.objects.create(
                    game=self.game, game_entry=entry, round_number=rnd,
                    pick_number=number, completed=True,
                )
                DraftPick.objects.create(
                    game=self.game, game_entry=entry, slot=slot, golfer=golfer,
                    round_number=rnd,
                )
        # ann's best three: -14 -13 -12. Golfer 20 is on nobody's team.
        self.totals = {str(i): i - 15 for i in range(1, 16)}
        Golfer.objects.create(golfer_id="20", first_name="Golfer", last_name="20")

    def at(self, moment):
        return mock.patch("django.utils.timezone.now", return_value=moment)

    def update(self, moment, data):
        """Run the updater's golf step at a moment; returns how many API calls it made."""
        with self.at(moment), mock.patch(FETCH, return_value=data) as fetch:
            maybe_update_leaderboard()
        self.game.refresh_from_db()
        self.event.refresh_from_db()
        return fetch.call_count

    def finish(self, totals=None, out=None):
        """One update on the Monday morning with the final result."""
        return self.update(
            THURSDAY + timedelta(days=4, hours=6),
            leaderboard(4, "Official", totals or self.totals, out),
        )

    def balances(self):
        return {b.user.username: b.balance for b in BankBalance.objects.all()}

    # -- When scores are fetched ---------------------------------------

    def test_one_fetch_each_morning_until_confirmed_over(self):
        calls = []

        def fetch(event):
            day = (clock - THURSDAY).days
            calls.append(clock)
            # The result is only confirmed on the Tuesday
            status = "Official" if day >= 5 else "In Progress"
            return leaderboard(min(day, 4), status, self.totals)

        clock = THURSDAY - timedelta(days=1)
        while clock < THURSDAY + timedelta(days=9):
            with self.at(clock), mock.patch(FETCH, side_effect=fetch):
                maybe_update_leaderboard()
            clock += timedelta(minutes=30)

        self.assertEqual(
            calls, [THURSDAY + timedelta(days=d, hours=6) for d in (1, 2, 3, 4, 5)]
        )
        self.game.refresh_from_db()
        self.assertEqual(self.game.status, GolfGame.Status.FINISHED)

    def test_gives_up_a_week_after_the_end(self):
        data = leaderboard(4, "Official", self.totals)
        self.assertEqual(self.update(THURSDAY + timedelta(days=11), data), 0)
        self.assertEqual(self.game.status, GolfGame.Status.ACTIVE)

    def test_no_fetch_without_an_active_game(self):
        GolfGame.objects.update(status=GolfGame.Status.OPEN)
        self.assertEqual(self.finish(), 0)

    def test_failed_fetch_does_not_settle(self):
        self.update(THURSDAY + timedelta(days=4, hours=6), None)
        self.assertEqual(self.game.status, GolfGame.Status.ACTIVE)
        self.assertFalse(BankTransactionBatch.objects.exists())

    def test_official_status_before_the_last_day_does_not_settle(self):
        self.update(
            THURSDAY + timedelta(days=2, hours=6),
            leaderboard(2, "Official", self.totals),
        )
        self.assertEqual(self.game.status, GolfGame.Status.ACTIVE)

    def test_missing_status_does_not_crash_or_settle(self):
        self.update(
            THURSDAY + timedelta(days=4, hours=6), leaderboard(4, None, self.totals)
        )
        self.assertEqual(self.event.status, "In Progress")
        self.assertEqual(self.game.status, GolfGame.Status.ACTIVE)

    def test_no_winner_position_yet_does_not_settle(self):
        self.update(
            THURSDAY + timedelta(days=4, hours=6),
            leaderboard(4, "Official", self.totals, position="-"),
        )
        self.assertEqual(self.game.status, GolfGame.Status.ACTIVE)

    # -- Money ---------------------------------------------------------

    def test_fines_charged_once_per_golfer_and_only_at_the_end(self):
        out = {"4": "cut", "5": "cut", "9": "wd"}
        self.update(
            THURSDAY + timedelta(days=3, hours=6),
            leaderboard(3, "In Progress", self.totals, out),
        )
        self.assertFalse(BankTransactionBatch.objects.exists())
        fines = {e.user.username: e.total_fines for e in self.game.game_entries.all()}
        self.assertEqual(fines, {"ann": 10, "bob": 5, "cat": 0})

        self.finish(out=out)
        # ann: -10 entry, +30 main pot, -10 fines, +15 winner pot
        self.assertEqual(self.balances(), {"ann": 25, "bob": -15, "cat": -10})
        self.assertEqual(sum(self.balances().values()), 0)

    def test_eliminated_player_cannot_win(self):
        # ann has the winner but only two golfers left
        self.finish(out={"3": "cut", "4": "cut", "5": "dq"})
        ranks = {e.user.username: (e.final_rank, e.final_score)
                 for e in self.game.game_entries.all()}
        self.assertEqual(ranks["bob"][0], 1)
        self.assertEqual(ranks["ann"], (3, None))
        # ann: -10 entry, -15 fines, +15 winner pot
        self.assertEqual(self.balances(), {"ann": -10, "bob": 20, "cat": -10})

    def test_everyone_eliminated_winner_pot_still_goes_to_the_picker(self):
        # ann holds the tournament winner, but nobody has three golfers left
        out = {str(i): "cut" for i in (3, 4, 5, 8, 9, 10, 13, 14, 15)}
        self.finish(out=out)
        self.assertEqual(self.game.status, GolfGame.Status.FINISHED)
        # No entry fees. ann: -15 fines, +45 winner pot
        self.assertEqual(self.balances(), {"ann": 30, "bob": -15, "cat": -15})
        self.assertEqual(RolloverPot.objects.get(group=self.group).balance, 0)
        self.client.force_login(self.players[0])
        page = self.client.get(reverse("golf_history"))
        self.assertEqual(page.context["total_pnl"], 30)
        self.assertEqual(page.context["history"][0]["secondary_winner"], self.players[0])

    def test_everyone_eliminated_and_winner_not_picked_rolls_over(self):
        out = {str(i): "cut" for i in (3, 4, 5, 8, 9, 10, 13, 14, 15)}
        self.finish(dict(self.totals, **{"20": -30}), out=out)
        self.assertEqual(self.balances(), {"ann": -15, "bob": -15, "cat": -15})
        self.assertEqual(RolloverPot.objects.get(group=self.group).balance, 45)

    def test_withdrawing_is_fined_only_after_playing_a_shot(self):
        data = leaderboard(4, "Official", self.totals, {"4": "wd", "5": "wd", "9": "dq"})
        rows = {r["playerId"]: r for r in data["leaderboardRows"]}
        # 4 never started and has no rounds; 9 has an empty round with a tee time
        rows["4"]["rounds"] = []
        rows["9"].update(thru="8:10am", rounds=[{"roundId": 1, "strokes": 0}])
        # 5 pulled out three holes into round 1
        rows["5"].update(thru="3", rounds=[{"roundId": 1, "strokes": None}])
        self.update(THURSDAY + timedelta(days=4, hours=6), data)
        fines = {r.user.username: r.fines_paid for r in self.game.results.all()}
        self.assertEqual(fines, {"ann": 5, "bob": 0, "cat": 0})

    def test_golfer_who_never_started_cannot_count(self):
        data = leaderboard(1, "In Progress", self.totals, {str(i): "wd" for i in (1, 2, 3)})
        for row in data["leaderboardRows"]:
            if row["playerId"] in ("1", "2", "3"):
                row.update(rounds=[{"roundId": 1, "strokes": 0}], thru="", total="E")
        self.update(THURSDAY + timedelta(days=1, hours=6), data)
        self.client.force_login(self.players[0])
        page = self.client.get(reverse("golf_leaderboard", args=[self.game.id]))
        last = page.context["player_rows"][-1]
        self.assertEqual(last["entry"].user.username, "ann")
        self.assertTrue(last["eliminated_from_main"])
        self.assertEqual(last["fines"], 0)
        self.assertContains(page, "Tournament Winner Pot")

    def test_tie_splits_the_main_pot(self):
        totals = dict(self.totals, **{"6": -14, "7": -13, "8": -12})
        self.finish(totals)
        ranks = {r.user.username: r.final_rank for r in self.game.results.all()}
        self.assertEqual(ranks, {"ann": 1, "bob": 1, "cat": 3})
        won = {r.user.username: r.main_pot_won for r in self.game.results.all()}
        self.assertEqual(won, {"ann": 15, "bob": 15, "cat": 0})

    def test_secondary_pot_rolls_over_then_is_paid_once(self):
        # Golfer 20 wins and nobody picked them
        self.finish(dict(self.totals, **{"20": -30}), out={"15": "cut"})
        pot = RolloverPot.objects.get(group=self.group)
        self.assertEqual(pot.balance, 5)

        event = GolfEvent.objects.create(
            tourn_id="015", name="Next", tour=self.event.tour, year=2026,
            start_date=THURSDAY, end_date=THURSDAY + timedelta(days=3),
        )
        # The note on the game must not be paid on top of the pot itself
        GolfGame.objects.filter(pk=self.game.pk).update(
            event=event, status=GolfGame.Status.ACTIVE, rollover_amount=Decimal("5"),
            include_rollover=True,
        )
        before = sum(self.balances().values())
        self.finish()
        self.assertEqual(sum(self.balances().values()) - before, 5)
        pot.refresh_from_db()
        self.assertEqual(pot.balance, 0)

    def hold_pot(self, amount, include):
        self.game.include_rollover = include
        self.game.save()
        return RolloverPot.objects.create(group=self.group, balance=Decimal(amount))

    def test_held_pot_is_not_paid_out(self):
        pot = self.hold_pot("45", include=False)
        # ann picked the winner and takes only this game's 5 fine
        self.finish(out={"15": "cut"})
        self.assertEqual(self.balances(), {"ann": 25, "bob": -10, "cat": -15})
        pot.refresh_from_db()
        self.assertEqual((pot.balance, pot.last_event), (45, None))
        self.game.refresh_from_db()
        self.assertEqual(self.game.rollover_amount, 0)

    def test_held_pot_grows_when_nobody_picks_the_winner(self):
        pot = self.hold_pot("45", include=False)
        self.finish(dict(self.totals, **{"20": -30}), out={"15": "cut"})
        pot.refresh_from_db()
        self.assertEqual((pot.balance, pot.last_event), (50, self.event))

    def test_included_pot_is_paid_with_the_fines(self):
        pot = self.hold_pot("45", include=True)
        self.finish(out={"15": "cut"})
        self.assertEqual(self.balances(), {"ann": 70, "bob": -10, "cat": -15})
        pot.refresh_from_db()
        self.assertEqual(pot.balance, 0)
        self.assertEqual(self.game.rollover_amount, 45)

    def test_only_creators_can_move_the_pot_and_only_while_open(self):
        self.hold_pot("45", include=False)
        GolfGame.objects.update(status=GolfGame.Status.OPEN, created_by=self.players[1])
        url = reverse("golf_set_rollover", args=[self.game.id])

        def choose(player, value, moment=THURSDAY - timedelta(days=5)):
            self.client.force_login(player)
            with self.at(moment):
                self.client.post(url, {"include": value})
                page = self.client.get(reverse("golf_game_detail", args=[self.game.id]))
            self.game.refresh_from_db()
            return self.game.include_rollover, page

        ann, bob, cat = self.players  # ann made the group, bob made the game
        included, page = choose(cat, "1")
        self.assertFalse(included)
        self.assertNotContains(page, url)
        self.assertEqual(page.context["secondary_pot"], 0)
        included, page = choose(bob, "1")
        self.assertTrue(included)
        self.assertContains(page, "Hold for a later tournament")
        self.assertEqual(page.context["secondary_pot"], 45)
        self.assertFalse(choose(ann, "0")[0])
        # Too late: the tournament has started, or the draft has
        self.assertFalse(choose(ann, "1", THURSDAY + timedelta(hours=1))[0])
        GolfGame.objects.update(status=GolfGame.Status.DRAFTING)
        self.assertFalse(choose(ann, "1")[0])

    def test_money_list_shows_the_pot_and_balances_add_up(self):
        self.finish(dict(self.totals, **{"20": -30}), out={"15": "cut", "9": "cut"})
        self.client.force_login(self.players[0])
        page = self.client.get(reverse("index"))
        self.assertEqual(sum(self.balances().values()) + page.context["golf_pot"], 0)
        self.assertContains(page, "Golf rollover pot")
        self.assertContains(page, "Held for a later tournament")

        major = GolfEvent.objects.create(
            tourn_id="016", name="Major", tour=self.event.tour, year=2026,
            start_date=THURSDAY + timedelta(days=14), end_date=THURSDAY + timedelta(days=17),
        )
        GolfGame.objects.create(
            event=major, group=self.group, created_by=self.players[0], include_rollover=True
        )
        with self.at(THURSDAY + timedelta(days=5)):
            self.assertEqual(
                self.client.get(reverse("index")).context["golf_pot_game"].event, major
            )
        # A game that never drafted is not going to play for it
        with self.at(THURSDAY + timedelta(days=15)):
            self.assertIsNone(self.client.get(reverse("index")).context["golf_pot_game"])

    def test_money_list_without_a_pot(self):
        self.client.force_login(self.players[0])
        self.assertNotContains(self.client.get(reverse("index")), "Golf rollover pot")

    def test_settling_twice_pays_once(self):
        self.finish()
        before = self.balances()
        with self.at(THURSDAY + timedelta(days=5)):
            self.assertFalse(settle_game(self.game))
        self.assertEqual(self.balances(), before)

    # -- Pages, drafts and next season ---------------------------------

    def test_page_shows_the_same_order_as_the_payout(self):
        self.client.force_login(self.players[0])
        url = reverse("golf_leaderboard", args=[self.game.id])
        out = {"3": "cut", "4": "cut", "5": "cut"}
        self.update(
            THURSDAY + timedelta(days=3, hours=6),
            leaderboard(3, "In Progress", self.totals, out),
        )
        page = self.client.get(url)
        order = [r["entry"].user.username for r in page.context["player_rows"]]
        self.assertEqual(order, ["bob", "cat", "ann"])
        self.assertEqual(page.context["secondary_pot"], 15)

        self.finish(out=out)
        ranked = self.game.game_entries.order_by("final_rank")
        self.assertEqual([e.user.username for e in ranked], order)
        self.assertEqual(self.client.get(url).status_code, 200)
        self.assertEqual(self.client.get(reverse("golf_history")).status_code, 200)

    def test_nobody_eliminated_while_golfers_wait_to_tee_off(self):
        with self.at(THURSDAY + timedelta(hours=12)):
            save_leaderboard(self.event, leaderboard(1, "In Progress", {"1": -2}))
        self.client.force_login(self.players[0])
        page = self.client.get(reverse("golf_leaderboard", args=[self.game.id]))
        self.assertFalse(any(r["eliminated_from_main"] for r in page.context["player_rows"]))

    def test_position_kept_once_the_api_moves_to_the_next_round(self):
        data = leaderboard(2, "In Progress", self.totals)
        data["roundId"] = 3
        save_leaderboard(self.event, data)
        score = GolferScore.objects.get(golfer__golfer_id="1", round=2)
        self.assertEqual((score.position, score.thru), ("1", "F"))

    def test_draft_finishes_without_anyone_opening_the_page(self):
        pick = DraftPick.objects.get(golfer__golfer_id="15")
        slot = pick.slot
        pick.delete()
        slot.completed = False
        slot.opens_at = THURSDAY - timedelta(hours=10)
        slot.closes_at = THURSDAY - timedelta(hours=9)
        slot.save()
        GolfGame.objects.update(status=GolfGame.Status.DRAFTING)
        with self.at(THURSDAY - timedelta(hours=1)):
            advance_drafts()
        self.game.refresh_from_db()
        self.assertEqual(self.game.status, GolfGame.Status.ACTIVE)
        self.assertEqual(DraftPick.objects.count(), 15)

    def test_schedule_refresh_keeps_old_events_and_status(self):
        GolfEvent.objects.update(status="Official")

        def schedule(url, params, **kwargs):
            day = {"$date": {"$numberLong": "1811462400000"}}
            rows = [{"tournId": "014", "name": "Open",
                     "date": {"start": day, "end": day}}] if params["orgId"] == "1" else []
            return mock.Mock(json=lambda: {"schedule": rows})

        with mock.patch("requests.get", side_effect=schedule):
            call_command("fetch_golf_events", year=2026, verbosity=0)
            call_command("fetch_golf_events", year=2027, verbosity=0)
        self.assertEqual(
            list(GolfEvent.objects.order_by("year").values_list("year", "status")),
            [(2026, "Official"), (2027, "Scheduled")],
        )
        self.game.refresh_from_db()
        self.assertEqual(self.game.event.year, 2026)
        page = self.client.get(reverse("event_entries", args=["014"]))
        self.assertEqual(page.context["event"].year, 2027)
