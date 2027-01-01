from datetime import datetime, timedelta, timezone as dt_timezone
from decimal import Decimal
from unittest import mock

from django.contrib.auth.models import User
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from bank.models import BankBalance, BankTransactionBatch
from groups.models import UserGroup

from player_messages.reminders import get_reminders

from .management.commands.update_leaderboard import save_leaderboard
from .models import (
    DraftPick, DraftSlot, EventEntry, GolfEvent, GolfGame, GolfGameEntry,
    Golfer, GolfPot, GolfTour, GolferScore, RolloverPot,
)
from .services.pots import get_open_pots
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

    def news(self):
        return list(self.group.news.order_by("id").values_list("text", flat=True))

    def test_news_after_each_round_and_at_the_end(self):
        for day in (1, 2):
            self.update(THURSDAY + timedelta(days=day, hours=6),
                        leaderboard(day, "In Progress", self.totals))
        cut = {"6": "cut", "7": "cut", "11": "cut"}
        self.update(THURSDAY + timedelta(days=3, hours=6),
                    leaderboard(3, "In Progress", self.totals, cut))
        self.finish(out=cut)
        self.assertEqual(self.news(), [
            "After round 1 of the Open, ann leads on -39.",
            "After round 2 of the Open, ann leads on -39.",
            "After round 3 of the Open, ann leads on -39.",
            "Missed cuts at the Open: bob 2 (£10), cat 1 (£5).",
            "ann wins the golf at the Open and takes £30.",
            "ann picked the winner of the Open, Golfer 1, and takes the £15 in fines.",
        ])

    def test_news_when_nobody_picked_the_winner(self):
        self.finish({**self.totals, "20": -30}, {"6": "cut"})
        self.assertEqual(
            self.news()[-1], "Nobody picked the winner of the Open. The £5 in fines rolls over.")

    def test_reminder_when_it_is_your_turn_in_the_draft(self):
        ann, bob = self.players[:2]
        slot = DraftSlot.objects.filter(game_entry__user=ann).first()
        slot.pick.delete()
        DraftSlot.objects.filter(pk=slot.pk).update(
            completed=False, opens_at=THURSDAY - timedelta(hours=10),
            closes_at=THURSDAY - timedelta(hours=9))
        GolfGame.objects.update(status="drafting")
        with self.at(THURSDAY - timedelta(hours=9, minutes=30)):
            self.assertEqual([r.kind for r in get_reminders(ann)], ["do"])
            self.assertEqual([r.kind for r in get_reminders(bob)], ["on"])
        with self.at(THURSDAY - timedelta(hours=8)):
            advance_drafts()
            advance_drafts()
        given = self.group.news.get(receiver=ann)
        self.assertEqual(
            given.text, "You ran out of time in the draft for the Open, so you have Golfer 1.")
        self.assertEqual(self.group.news.filter(text__contains="is finished").count(), 1)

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
        self.assertFalse(GolfPot.objects.exists())
        self.client.force_login(self.players[0])
        page = self.client.get(reverse("golf_history"))
        self.assertEqual(page.context["total_pnl"], 30)
        self.assertEqual(page.context["history"][0]["secondary_winner"], self.players[0])

    def test_everyone_eliminated_and_winner_not_picked_rolls_over(self):
        out = {str(i): "cut" for i in (3, 4, 5, 8, 9, 10, 13, 14, 15)}
        self.finish(dict(self.totals, **{"20": -30}), out=out)
        self.assertEqual(self.balances(), {"ann": -15, "bob": -15, "cat": -15})
        self.assertEqual(GolfPot.objects.get().balance, 45)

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


class GolfPotTests(TestCase):
    """Rollover pots across several tournaments. ann made the group."""

    def setUp(self):
        self.users = {
            n[0].upper(): User.objects.create_user(n)
            for n in ("ann", "bob", "cat", "dan", "eve", "fay")
        }
        self.group = UserGroup.objects.create(name="G", created_by=self.users["A"])
        self.group.members.add(*self.users.values())
        self.tour = GolfTour.objects.create(season_id=2026, tour_id=1, tour_name="PGA")
        self.count = 0

    def open_game(self, name, days=7):
        self.count += 1
        start = timezone.now() + timedelta(days=days)
        event = GolfEvent.objects.create(
            tourn_id=str(self.count), name=name, tour=self.tour, year=2026,
            status="Scheduled", start_date=start, end_date=start + timedelta(days=3),
        )
        return GolfGame.objects.create(
            event=event, group=self.group, created_by=self.users["B"],
            entry_fee=0, missed_cut_fine=5, scoring_picks=1,
        )

    def post(self, who, name, *args, **data):
        self.client.force_login(self.users[who])
        return self.client.post(reverse(name, args=args), data, follow=True)

    def assign(self, game, pot, who="A"):
        page = self.post(who, "golf_set_pot", game.id, pot=pot.id if pot else "")
        game.refresh_from_db()
        return page

    def play(self, game, fines, winners=""):
        """fines: player letter -> missed cuts. winners: letters who picked a winner."""
        number = 0

        def pick(entry, status, position):
            nonlocal number
            number += 1
            golfer = Golfer.objects.create(
                golfer_id=f"{game.id}-{number}", first_name="Golfer", last_name=str(number)
            )
            EventEntry.objects.create(event=game.event, golfer=golfer, status=status)
            GolferScore.objects.create(
                event=game.event, golfer=golfer, round=2 if status else 4,
                score=70, total_score=number, position=position,
            )
            if entry:
                slot = DraftSlot.objects.create(
                    game=game, game_entry=entry, round_number=number,
                    pick_number=number, completed=True,
                )
                DraftPick.objects.create(
                    game=game, game_entry=entry, slot=slot, golfer=golfer,
                    round_number=number,
                )

        for position, (letter, cuts) in enumerate(fines.items(), 1):
            entry = GolfGameEntry.objects.create(
                game=game, user=self.users[letter], draft_position=position
            )
            pick(entry, "", "1" if letter in winners else "9")
            for _ in range(cuts):
                pick(entry, "cut", "CUT")
        if not winners:
            pick(None, "", "1")
        event = game.event
        event.start_date = timezone.now() - timedelta(days=4)
        event.end_date = timezone.now() - timedelta(days=1)
        event.status, event.current_round = "Official", 4
        event.save()
        GolfGame.objects.filter(pk=game.pk).update(status=GolfGame.Status.ACTIVE)
        self.assertTrue(settle_game(game))
        self.check_books()

    def balances(self):
        return {
            letter: int(b.balance) for letter, u in self.users.items()
            for b in BankBalance.objects.filter(user=u, group=self.group)
        }

    def check_books(self):
        """Every pound missing from the balances is in an open pot."""
        pots = sum(p.balance for p in GolfPot.objects.filter(status="open"))
        self.assertEqual(sum(b.balance for b in BankBalance.objects.all()) + pots, 0)
        for pot in GolfPot.objects.all():
            paid = sum(c.amount for c in pot.contributions.all())
            self.assertEqual(paid + pot.unrecorded, pot.balance)

    def can_win(self, pot):
        return "".join(sorted(
            c.user.username[0].upper() for c in pot.contributions.all()
        ))

    def two_pots(self):
        self.play(self.open_game("Major 1"), {"A": 2, "B": 1, "C": 1})
        self.play(self.open_game("Minor 1"), {"C": 2, "D": 2, "E": 2, "F": 2})
        return GolfPot.objects.order_by("id")

    def test_barrys_five_tournament_example(self):
        pot1, pot2 = self.two_pots()
        self.assertEqual((pot1.balance, self.can_win(pot1)), (20, "ABC"))
        self.assertEqual((pot2.balance, self.can_win(pot2)), (40, "CDEF"))

        # 3: B wins but is new to pot 2, so gets only this week's fines
        game = self.open_game("Minor 2")
        self.assign(game, pot2)
        before = self.balances()["B"]
        self.play(game, {"B": 0, "C": 1, "D": 1, "E": 1}, winners="B")
        self.assertEqual(self.balances()["B"] - before, 15)
        pot2.refresh_from_db()
        self.assertEqual((pot2.balance, pot2.status), (40, "open"))
        self.assertEqual(set(self.can_win(pot2)), set("BCDEF"))
        result = game.results.get(user=self.users["B"])
        self.assertEqual(result.secondary_pot_won, 15)

        # 4: F sat out tournament 3 but can still win everything
        game = self.open_game("Minor 3")
        self.assign(game, pot2)
        before = self.balances()["F"]
        self.play(game, dict.fromkeys("ABCDEF", 1), winners="F")
        self.assertEqual(self.balances()["F"] - before, 40 + 30 - 5)
        pot2.refresh_from_db()
        self.assertEqual((pot2.status, pot2.balance), ("won", 40))
        self.assertEqual(pot2.outcome, "Won by fay at Minor 3 (2026)")
        self.assertEqual(
            game.results.get(user=self.users["F"]).secondary_pot_won, 70
        )

        # 5: pot 1 is untouched, and D can't win it but A can
        pot1.refresh_from_db()
        self.assertEqual((pot1.status, pot1.balance), ("open", 20))
        game = self.open_game("Major 2")
        self.assign(game, pot1)
        self.play(game, {"A": 0, "D": 1}, winners="A")
        pot1.refresh_from_db()
        self.assertEqual(pot1.status, "won")

    def test_unwon_fines_join_the_pot_and_everyone_can_win_it_next(self):
        pot1, pot2 = self.two_pots()
        game = self.open_game("Major 2")
        self.assign(game, pot1)
        self.play(game, {"A": 1, "D": 0})
        pot1.refresh_from_db()
        self.assertEqual(pot1.balance, 25)
        self.assertEqual(set(self.can_win(pot1)), set("ABCD"))
        self.assertEqual(GolfPot.objects.count(), 2)

    def test_no_pot_when_there_are_no_fines(self):
        self.play(self.open_game("Quiet"), {"A": 0, "B": 0})
        self.assertFalse(GolfPot.objects.exists())

    def test_tied_winners_share_fines_but_only_past_players_share_the_pot(self):
        pot1, _ = self.two_pots()
        game = self.open_game("Major 2")
        self.assign(game, pot1)
        before = self.balances()
        self.play(game, {"A": 0, "D": 0, "E": 2}, winners="AD")
        after = self.balances()
        self.assertEqual((after["A"] - before["A"], after["D"] - before["D"]), (25, 5))

    def test_only_the_group_creator_chooses_and_only_before_the_draft(self):
        pot1, _ = self.two_pots()
        game = self.open_game("Major 2")
        self.assertContains(self.assign(game, pot1, who="B"), "Only the group")
        self.assertIsNone(game.pot)
        self.assertContains(self.assign(game, pot1), "now plays for the Major 1 (2026) pot")
        self.assertEqual(game.pot, pot1)
        self.assign(game, None)
        self.assertIsNone(game.pot)
        GolfGame.objects.filter(pk=game.pk).update(status="drafting")
        self.assign(game, pot1)
        self.assertIsNone(game.pot)

    def test_a_pot_is_in_one_unfinished_tournament_at_a_time(self):
        pot1, _ = self.two_pots()
        first, second = self.open_game("Major 2"), self.open_game("Major 3", days=14)
        self.assign(first, pot1)
        self.assertContains(self.assign(second, pot1), "is already in Major 2")
        self.assertIsNone(second.pot)
        # Major 2 starts without a draft, so it can't play for the pot any more
        GolfEvent.objects.filter(pk=first.event_id).update(start_date=timezone.now())
        self.assign(second, pot1)
        first.refresh_from_db()
        self.assertEqual((first.pot, second.pot), (None, pot1))

    def test_pot_from_another_group_is_refused(self):
        pot1, _ = self.two_pots()
        other = UserGroup.objects.create(name="Other", created_by=self.users["A"])
        GolfPot.objects.filter(pk=pot1.pk).update(group=other)
        game = self.open_game("Major 2")
        self.assertContains(self.assign(game, pot1), "no longer open")
        self.assertIsNone(game.pot)

    def test_refund_gives_back_what_each_player_paid(self):
        pot1, _ = self.two_pots()
        game = self.open_game("Major 2")
        self.assign(game, pot1)
        self.assertContains(self.post("A", "golf_refund_pot", pot1.id), "can&#x27;t be refunded now")
        self.assign(game, None)
        self.assertContains(self.post("B", "golf_refund_pot", pot1.id), "Only the group")
        before = self.balances()
        page = self.post("A", "golf_refund_pot", pot1.id)
        self.assertContains(page, "Refunded by ann")
        after = self.balances()
        self.assertEqual({k: after[k] - before[k] for k in "ABC"}, {"A": 10, "B": 5, "C": 5})
        self.check_books()
        # The payout message must not say the refund was a win
        home = self.client.get(reverse("index"))
        self.assertContains(home, "Golf Pot Refund - Major 1 (2026) pot")
        self.assertNotContains(home, "🏆")
        # A second click pays nothing
        self.post("A", "golf_refund_pot", pot1.id)
        self.assertEqual(self.balances(), after)

    def test_old_pot_is_carried_over_once_and_needs_contributors(self):
        old = RolloverPot.objects.create(group=self.group, balance=Decimal("45"))
        self.assertEqual([p.balance for p in get_open_pots(self.group)], [45])
        pot = get_open_pots(self.group)[0]
        self.assertEqual(GolfPot.objects.count(), 1)
        old.refresh_from_db()
        self.assertEqual(old.balance, 0)

        game = self.open_game("Major")
        self.assertContains(self.assign(game, pot), "Record who paid")
        self.assertContains(self.post("A", "golf_refund_pot", pot.id), "Record who paid")
        a, b, c = (f"amount_{self.users[x].id}" for x in "ABC")
        page = self.post("A", "golf_record_pot", pot.id, **{a: "30", b: "10"})
        self.assertContains(page, "add up to £40.00")
        self.assertFalse(pot.contributions.exists())
        for bad in ("-5", "x", "NaN", "1.234"):
            page = self.post("A", "golf_record_pot", pot.id, **{a: bad})
            self.assertContains(page, "valid amount for ann")
        self.assertContains(
            self.post("B", "golf_record_pot", pot.id, **{a: "45"}), "Only the group"
        )
        self.post("A", "golf_record_pot", pot.id, **{a: "30", b: "15", c: "0"})
        self.assertEqual(self.can_win(pot), "ABC")
        self.assign(game, pot)
        self.assertEqual(game.pot, pot)

    def test_pages_say_what_each_player_can_win(self):
        pot1, pot2 = self.two_pots()
        game = self.open_game("Major 2")
        self.assign(game, pot1)
        for letter in "AD":
            GolfGameEntry.objects.create(game=game, user=self.users[letter])
        url = reverse("golf_game_detail", args=[game.id])
        self.client.force_login(self.users["D"])
        page = self.client.get(url)
        self.assertContains(page, "first tournament with this pot")
        self.assertEqual(page.context["secondary_pot"], 20)
        info = page.context["pot_info"]
        self.assertEqual([u.username for u in info["can_win"]], ["ann"])
        self.assertEqual([u.username for u in info["fines_only"]], ["dan"])
        self.assertNotContains(page, "pot-select")
        GolfGame.objects.filter(pk=game.pk).update(status="active")
        self.assertContains(self.client.get(url, follow=True), "Fines only this time")

        home = self.client.get(reverse("index"))
        self.assertEqual([p.balance for p in home.context["golf_pots"]], [20, 40])
        self.assertContains(home, "Up for grabs in")
        pots = self.client.get(reverse("golf_pots"))
        self.assertContains(pots, "Major 1 (2026) pot")
        self.assertNotContains(pots, "Close and refund")
        outsider = User.objects.create_user("zed")
        self.client.force_login(outsider)
        self.assertEqual(
            self.client.get(reverse("golf_pots"), {"group": self.group.id}).status_code, 404
        )
        self.assertEqual(self.client.get(reverse("golf_pots")).status_code, 200)
