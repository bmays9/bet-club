from decimal import Decimal, ROUND_DOWN
import random
from django.db import transaction
from .models import BankBalance, BankTransaction, BankTransactionBatch, BankMessage

# Start of the batch description for real-money payments between two players
CASH_SETTLEMENT_PREFIX = "Cash settlement:"

# Start of the batch description when a golf rollover pot is given back
GOLF_REFUND_PREFIX = "Golf Pot Refund"


def apply_batch(group, entrants=None, winners=None, entry_fee=Decimal("0"), prize_pool=Decimal("0"), description="Game", amounts=None, charges=None):
    """
    Process entrants (debits) + winners (credits) in a single atomic batch.
    Creates a BankTransactionBatch, individual transactions, updates balances,
    and posts a summary BankMessage to the group.

    Winners share prize_pool equally, unless amounts (user -> Decimal) says what
    each of them gets. Entrants all pay entry_fee, unless charges
    (user -> Decimal) says what each of them pays.
    """
    entrants = entrants or []
    winners = winners or []

    with transaction.atomic():
        batch = BankTransactionBatch.objects.create(group=group, description=description)

        # 1. Deduct entry fees
        for user in entrants:
            fee = charges[user] if charges is not None else entry_fee
            balance_obj, _ = BankBalance.objects.select_for_update().get_or_create(
                user=user, group=group, defaults={"balance": 0}
            )
            balance_obj.balance -= fee
            balance_obj.save()

            BankTransaction.objects.create(
                user=user,
                transaction_type=BankTransaction.DEBIT,
                amount=fee,
                batch=batch,
                balance_after=balance_obj.balance,
            )

        # 2. Distribute winnings
        payouts = {}  # store payouts per winner (User -> Decimal)
        if winners and prize_pool > 0:
            share = (prize_pool / len(winners)).quantize(Decimal("0.01"), rounding=ROUND_DOWN)
            total_distributed = share * len(winners)
            remainder = (prize_pool - total_distributed).quantize(Decimal("0.01"))

            winners_list = list(winners)
            random.shuffle(winners_list)

            for i, user in enumerate(winners_list):
                payout = share
                if remainder > 0:
                    payout += Decimal("0.01")
                    remainder -= Decimal("0.01")
                if amounts is not None:
                    payout = amounts[user]

                balance_obj, _ = BankBalance.objects.select_for_update().get_or_create(
                    user=user, group=group, defaults={"balance": 0}
                )
                balance_obj.balance += payout
                balance_obj.save()

                BankTransaction.objects.create(
                    user=user,
                    transaction_type=BankTransaction.CREDIT,
                    amount=payout,
                    batch=batch,
                    balance_after=balance_obj.balance,
                )

                payouts[user] = payout  # ✅ use User as dict key

        # 3. Create a message for the group
        entrants_str = ", ".join([u.username for u in entrants]) if entrants else "None"
        if charges is not None:
            fee_line = "Paid in: " + (
                ", ".join(f"{u.username} (£{charges[u]:.2f})" for u in entrants) or "None"
            )
        else:
            fee_line = f"Entry fee: £{entry_fee:.2f}"
        winners_str = ", ".join([f"{u.username} (+£{payouts[u]:.2f})" for u in payouts]) if payouts else "None"

        message_text = (
            f"💰 {description} | Processed\n"
            f"{fee_line}\n"
            f"Entrants: {entrants_str}\n"
            f"Prize pool: £{prize_pool:.2f}\n"
            f"Winners: {winners_str}"
        )

        BankMessage.objects.create(
            group=group,
            message=message_text,
            batch=batch,
            # link=f"/bank/batch/{batch.id}/"  # optional: link to batch detail page
        )

        return batch


def summarise_batch(batch, viewer=None):
    """
    Work out what a payout message shows: who won, who paid, and each player's
    balance before and after. Returns None if any transaction has no saved
    balance, so the caller can fall back to the plain text message.
    """
    transactions = sorted(batch.transactions.all(), key=lambda t: t.id)
    if not transactions or any(t.balance_after is None for t in transactions):
        return None

    players = {}
    wins = []
    payer_ids = set()
    fees = set()

    for t in transactions:
        row = players.setdefault(t.user_id, {
            "user": t.user,
            "change": Decimal("0"),
            "won": False,
            "is_viewer": viewer is not None and t.user_id == viewer.id,
        })
        if t.transaction_type == BankTransaction.CREDIT:
            row["change"] += t.amount
            row["won"] = True
            wins.append({"user": t.user, "amount": t.amount})
        else:
            row["change"] -= t.amount
            payer_ids.add(t.user_id)
            fees.add(t.amount)
        row["after"] = t.balance_after

    for row in players.values():
        row["before"] = row["after"] - row["change"]

    rows = sorted(
        players.values(),
        key=lambda r: (-r["after"], r["user"].username.lower()),
    )
    half = (len(rows) + 1) // 2 if len(rows) > 8 else len(rows)

    return {
        "wins": wins,
        "payer_count": len(payer_ids),
        # None when the players paid different amounts
        "fee": max(fees, default=Decimal("0")) if len(fees) < 2 else None,
        # Winners also paid in, so the fee was an entry fee (not a charge)
        "is_entry": bool(wins) and all(w["user"].id in payer_ids for w in wins),
        # Money moved, but nobody won anything
        "is_transfer": batch.description.startswith(
            (CASH_SETTLEMENT_PREFIX, GOLF_REFUND_PREFIX)
        ),
        "viewer": next((r for r in rows if r["is_viewer"]), None),
        # Long lists are split so wide screens can show them side by side
        "columns": [c for c in (rows[:half], rows[half:]) if c],
    }
