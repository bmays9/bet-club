from datetime import timedelta
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from groups.models import UserGroup
from score_predict.models import Fixture, GameTemplate

from .home import money_line, standing
from .models import BankBalance, BankMessage, BankTransaction, BankTransactionBatch
from .services import apply_batch, summarise_batch


class PayoutMessageTests(TestCase):
    def setUp(self):
        self.players = [
            User.objects.create_user(f"player{i:02d}", password="x") for i in range(12)
        ]
        self.group = UserGroup.objects.create(
            name="Test group", created_by=self.players[0]
        )
        self.group.members.add(*self.players)
        for i, player in enumerate(self.players):
            BankBalance.objects.create(
                user=player, group=self.group, balance=Decimal(i * 3 - 10)
            )

    def balances(self):
        return {b.user_id: b.balance for b in BankBalance.objects.filter(group=self.group)}

    def rows(self, batch, viewer=None):
        summary = summarise_batch(batch, viewer)
        return {r["user"].id: r for column in summary["columns"] for r in column}

    def play(self, winners, **kwargs):
        return apply_batch(
            group=self.group, entrants=self.players, winners=winners,
            entry_fee=Decimal("5"), prize_pool=Decimal("60"),
            description="LMS Settlement - Championship (#1)", **kwargs,
        )

    def test_before_and_after_match_the_real_balances(self):
        before = self.balances()
        batch = self.play([self.players[0]])
        after = self.balances()
        rows = self.rows(batch)
        self.assertEqual({k: r["before"] for k, r in rows.items()}, before)
        self.assertEqual({k: r["after"] for k, r in rows.items()}, after)
        self.assertEqual(rows[self.players[0].id]["change"], Decimal("55"))

    def test_history_is_kept_after_later_payouts(self):
        batch = self.play([self.players[0]])
        first = {k: r["after"] for k, r in self.rows(batch).items()}
        self.play([self.players[1]])
        self.assertEqual({k: r["after"] for k, r in self.rows(batch).items()}, first)

    def test_uneven_split_shows_what_each_winner_got(self):
        batch = apply_batch(
            group=self.group, winners=self.players[:3], prize_pool=Decimal("10"),
            description="Golf Secondary Pot",
        )
        wins = summarise_batch(batch)["wins"]
        self.assertEqual(
            sorted(w["amount"] for w in wins),
            [Decimal("3.33"), Decimal("3.33"), Decimal("3.34")],
        )

    def test_page_shows_summary_and_own_balance(self):
        self.play([self.players[0]])
        self.client.force_login(self.players[1])
        response = self.client.get(reverse("index"))
        self.assertContains(response, "12 players &middot; £5.00 entry")
        self.assertContains(response, "You: -£7.00 &rarr;")
        self.assertContains(response, "payout-split")
        self.assertNotContains(response, "| Processed")

    def test_page_query_count_does_not_grow_with_messages(self):
        self.client.force_login(self.players[1])
        self.play([self.players[0]])
        expected = len(self._queries())
        for _ in range(4):
            self.play([self.players[0]])
        with self.assertNumQueries(expected):
            self.client.get(reverse("index"))

    def _queries(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        with CaptureQueriesContext(connection) as ctx:
            self.client.get(reverse("index"))
        return ctx.captured_queries

    def test_fine_with_no_winner(self):
        apply_batch(
            group=self.group, entrants=[self.players[1]], entry_fee=Decimal("2"),
            description="Golf Missed Cut Fines",
        )
        self.client.force_login(self.players[0])
        response = self.client.get(reverse("index"))
        self.assertContains(response, "1 player paid £2.00")
        self.assertNotContains(response, "🏆")
        self.assertNotContains(response, "You: ")

    def test_cash_settlement_is_not_shown_as_a_win(self):
        apply_batch(
            group=self.group, entrants=[self.players[0]], winners=[self.players[1]],
            entry_fee=Decimal("5"), prize_pool=Decimal("5"),
            description="Cash settlement: player01 paid player00 GBP5.00",
        )
        self.client.force_login(self.players[0])
        response = self.client.get(reverse("index"))
        self.assertContains(response, "Cash settlement: player01 paid player00")
        self.assertNotContains(response, "🏆")

    def test_older_messages_still_show_as_text(self):
        batch = BankTransactionBatch.objects.create(group=self.group, description="Old")
        BankTransaction.objects.create(
            user=self.players[0], amount=5, batch=batch,
            transaction_type=BankTransaction.DEBIT,
        )
        BankMessage.objects.create(group=self.group, message="Old one\nEntry fee: £5.00")
        BankMessage.objects.create(group=self.group, message="Old linked", batch=batch)
        self.client.force_login(self.players[0])
        response = self.client.get(reverse("index"))
        self.assertContains(response, "Old one<br>Entry fee: £5.00")
        self.assertContains(response, "Old linked")
        self.assertNotContains(response, "payout-balances")


class HomeTopTests(TestCase):
    """The headline and the line of players at the top of the home page."""
    def setUp(self):
        self.users = [User.objects.create_user(name) for name in ("ann", "bob", "cat", "dan")]
        self.group = UserGroup.objects.create(name="Test group", created_by=self.users[0])
        self.group.members.add(*self.users)

    def balances(self, *amounts):
        return [
            BankBalance(user=user, group=self.group, balance=Decimal(amount))
            for user, amount in zip(self.users, amounts)
        ]

    def test_standing(self):
        rows = self.balances(20, 5, 5, -30)
        ann, bob, _, dan = self.users
        self.assertEqual((standing(rows, ann)["place"], standing(rows, ann)["gap"]), (1, 15))
        found = standing(rows, bob)
        self.assertEqual((found["place"], found["tied"], found["rival"]), (2, True, "ann"))
        self.assertEqual(standing(rows, dan)["gap"], 50)
        self.assertIsNone(standing(rows[1:], ann))
        self.assertNotIn("gap", standing(self.balances(0, 0), ann))

    def test_circles_never_overlap_or_leave_the_line(self):
        for amounts in ((0, 0, 0, 0), (100, 99, 98, -100), (1, 2, 3, 500), (-5, 5, -4, 4)):
            line = money_line(self.balances(*amounts), self.users[0])
            for key, count in (("x", 13), ("xs", 6)):
                spots = [p[key] for p in line["players"]]
                self.assertGreaterEqual(spots[0], 0)
                self.assertLessEqual(spots[-1], 100)
                for left, right in zip(spots, spots[1:]):
                    self.assertGreaterEqual(right - left, 100 / count - 0.02, amounts)

    def test_home_page_lists_games_waiting_for_the_player(self):
        today = timezone.localdate()
        period = GameTemplate.objects.create(
            slug="SP1", week=1, start_date=today, end_date=today + timedelta(days=3),
            game_type="weekend",
        )
        Fixture.objects.create(
            fixture_id=1, league_id=17, league_short_name="EPL", gametemplate=period,
            date=timezone.now() + timedelta(days=1), home_team="Home", away_team="Away",
        )
        for balance in self.balances(3, -3):
            balance.save()
        self.client.force_login(self.users[1])
        response = self.client.get(reverse("index"), {"group": self.group.id})
        self.assertContains(response, "You are 2nd, £6.00 behind ann")
        # In the banner, and not a second time in the page
        self.assertContains(response, "1 match to predict", 1)
        self.assertEqual(response.context["games_on"], [])
