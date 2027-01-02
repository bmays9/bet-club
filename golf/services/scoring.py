# golf/services/scoring.py
"""
Scoring and settlement logic:
  - build_standings()        -- ranks the players (used by the game page AND settlement)
  - update_pick_scores()     -- copies strokes, cut and winner onto each DraftPick
  - settle_game()            -- pays out once the event is confirmed over
  - process_active_games()   -- runs the two steps above for a list of games
"""

from decimal import Decimal, ROUND_DOWN

from django.db import transaction

from golf.models import (
    GolfGame, DraftPick, GolferScore, EventEntry, GolfPot, GolfGameResult,
)
from bank.services import apply_batch
from golf.services.pots import (
    get_eligible_ids, lock_pot_for_settlement, update_pot_after_game,
)
from player_messages import news


CUT_ROUND = 2  # cut determined after round 2


# ---------------------------------------------
# Standings
# ---------------------------------------------

def _total_vs_par(rounds):
    """Total vs par from the newest round that has one, else the sum of the rounds."""
    for r in sorted(rounds.values(), key=lambda x: -x.round):
        if r.total_score is not None:
            return r.total_score
    scores = [r.round_score for r in rounds.values() if r.round_score is not None]
    return sum(scores) if scores else None


def _has_played(score):
    """True if this round row shows the golfer hit a shot (a tee time doesn't count)."""
    thru = (score.thru or "").strip("* ").upper()
    return bool(score.score) or thru == "F" or (thru.isdigit() and int(thru) > 0)


def get_golfers_out(event):
    """
    Golfers who can no longer count, as two sets of golfer ids:
      missed    -- missed the cut, or withdrew / were disqualified after starting (fined)
      withdrawn -- pulled out without playing a shot (no fine)
    """
    started = {s.golfer_id for s in GolferScore.objects.filter(event=event) if _has_played(s)}
    missed, withdrawn = set(), set()
    for entry in EventEntry.objects.filter(event=event):
        if entry.is_out:
            # Missing the cut always means they played
            played = entry.status.strip().lower() == "cut" or entry.golfer_id in started
            (missed if played else withdrawn).add(entry.golfer_id)
    return missed, withdrawn


def build_standings(game):
    """
    One row per player, best first.

    The best `scoring_picks` golfers count, by score vs par. Golfers who missed
    the cut, withdrew or were disqualified never count. A player who no longer
    has enough golfers left is eliminated from the main pot.
    """
    rounds_by_golfer = {}
    for s in GolferScore.objects.filter(event=game.event):
        rounds_by_golfer.setdefault(s.golfer_id, {})[s.round] = s

    picks_by_entry = {}
    for pick in (
        DraftPick.objects.filter(game=game)
        .select_related("golfer")
        .order_by("round_number")
    ):
        picks_by_entry.setdefault(pick.game_entry_id, []).append(pick)

    _, withdrawn = get_golfers_out(game.event)
    past_first_round = (game.event.current_round or 0) > 1

    rows = []
    for entry in game.game_entries.select_related("user").order_by("draft_position"):
        team = []
        for pick in picks_by_entry.get(entry.id, []):
            did_not_start = pick.golfer_id in withdrawn
            rounds = {} if did_not_start else rounds_by_golfer.get(pick.golfer_id, {})
            team.append({
                "pick": pick,
                "golfer": pick.golfer,
                "round_number": pick.round_number,
                "score_obj": rounds[max(rounds)] if rounds else None,
                "rounds": rounds,
                "missed_cut": pick.made_cut is False,
                "did_not_start": did_not_start,
                "total_vs_par": _total_vs_par(rounds),
                "counting": False,
            })

        # Best scores first, then golfers with no score, then missed cuts
        team.sort(key=lambda t: (
            2 if t["missed_cut"] else 1 if t["total_vs_par"] is None else 0,
            t["total_vs_par"] or 0,
        ))

        scored = [
            t for t in team if not t["missed_cut"] and t["total_vs_par"] is not None
        ]
        counting = scored[:game.scoring_picks]
        for t in counting:
            t["counting"] = True

        # Before round 2 a golfer with no score may simply not have teed off yet
        still_in = scored if past_first_round else [
            t for t in team if not t["missed_cut"] and not t["did_not_start"]
        ]
        eliminated = len(still_in) < game.scoring_picks

        missed_cuts = sum(t["missed_cut"] for t in team)
        rows.append({
            "entry": entry,
            "team": team,
            "total_score": (
                sum(t["total_vs_par"] for t in counting)
                if counting and not eliminated else None
            ),
            "total_strokes": sum(
                r.score or 0 for t in counting for r in t["rounds"].values()
            ),
            "fines": missed_cuts * game.missed_cut_fine,
            "missed_cuts": missed_cuts,
            "eliminated_from_main": eliminated,
        })

    # Lowest score first, then no score yet, then eliminated
    rows.sort(key=lambda r: (
        2 if r["eliminated_from_main"] else 1 if r["total_score"] is None else 0,
        r["total_score"] or 0,
    ))

    # Ties share a rank; players without a score all come after those with one
    with_score = sum(r["total_score"] is not None for r in rows)
    for i, row in enumerate(rows):
        if row["total_score"] is None:
            row["rank"] = with_score + 1
        elif i > 0 and row["total_score"] == rows[i - 1]["total_score"]:
            row["rank"] = rows[i - 1]["rank"]
        else:
            row["rank"] = i + 1
    return rows


def get_secondary_pot(game, fines):
    """This game's fines, plus the rollover pot it is playing for."""
    if game.status == GolfGame.Status.FINISHED:
        won = sum(r.secondary_pot_won for r in game.results.all())
        return won or fines
    pot = game.pot
    return fines + (pot.balance if pot and pot.status == GolfPot.Status.OPEN else 0)


# ---------------------------------------------
# Copy event results onto the picks
# ---------------------------------------------

def get_winning_golfer_ids(event):
    """
    Golfers in 1st place in the final round, or an empty set until the event
    is confirmed over.
    """
    if not event.is_over:
        return set()
    scores = GolferScore.objects.filter(event=event)
    last = scores.order_by("-round").first()
    if not last:
        return set()
    return set(
        scores.filter(round=last.round, position__in=["1", "T1"])
        .values_list("golfer_id", flat=True)
    )


def update_pick_scores(game):
    """
    Refresh strokes, cut and winner on every pick, and each player's fines.
    Safe to run repeatedly: everything is recalculated, nothing is added up
    twice, and no money moves here (fines are charged once, in settle_game).
    """
    event = game.event
    winners = get_winning_golfer_ids(event)
    cut_made = event.is_over or (event.current_round or 0) > CUT_ROUND
    missed, withdrawn = get_golfers_out(event)

    strokes = {}
    for s in GolferScore.objects.filter(event=event, score__isnull=False):
        strokes[s.golfer_id] = strokes.get(s.golfer_id, 0) + s.score

    missed_by_entry = {}
    for pick in DraftPick.objects.filter(game=game):
        if pick.golfer_id in missed:
            pick.made_cut = False
            missed_by_entry[pick.game_entry_id] = (
                missed_by_entry.get(pick.game_entry_id, 0) + 1
            )
        else:
            made_cut = cut_made and pick.golfer_id in strokes
            pick.made_cut = True if made_cut and pick.golfer_id not in withdrawn else None
        pick.total_strokes = strokes.get(pick.golfer_id)
        pick.is_tournament_winner = pick.golfer_id in winners
        pick.save(update_fields=["made_cut", "total_strokes", "is_tournament_winner"])

    for game_entry in game.game_entries.all():
        game_entry.total_fines = (
            missed_by_entry.get(game_entry.id, 0) * game.missed_cut_fine
        )
        game_entry.save(update_fields=["total_fines"])


# ---------------------------------------------
# Settlement
# ---------------------------------------------

@transaction.atomic
def settle_game(game):
    """
    Pay out a game once its event is confirmed over. Returns True if it settled.

    1. Main pot -> lowest score vs par, split if tied. If every player is
       eliminated there is no winner, so nobody is charged the entry fee.
    2. Fines -> charged once per golfer who missed the cut, even if every
       player is eliminated.
    3. Tournament winner pot (secondary_pot in the code) -> whoever picked the
       tournament winner, even if they are eliminated from the main pot.
       If nobody picked the winner, the fines become a rollover pot, or join
       the one this game was playing for. A winner also takes that rollover
       pot if they had already entered a tournament with it (services/pots.py).
    4. GolfGameResult rows (used for the next draft order), then FINISHED.
    """
    # Lock the row: the live site can run more than one updater at once
    game = (
        GolfGame.objects.select_for_update(of=("self",))
        .select_related("event", "group")
        .get(pk=game.pk)
    )
    if game.status != GolfGame.Status.ACTIVE:
        return False
    if not get_winning_golfer_ids(game.event):
        return False  # not confirmed over, or no final positions yet

    update_pick_scores(game)
    rows = build_standings(game)
    if not rows:
        return False

    # -- Final ranks ---------------------------------------------------
    qualified = [r for r in rows if r["total_score"] is not None]
    for row in rows:
        entry = row["entry"]
        entry.final_rank = row["rank"]
        entry.final_score = (
            row["total_strokes"] if row["total_score"] is not None else None
        )
        entry.save(update_fields=["final_score", "final_rank"])

    # -- 1. Main pot ---------------------------------------------------
    winners = [r["entry"].user for r in qualified if r["rank"] == 1]
    main_pot = game.entry_fee * len(rows)
    if winners:
        apply_batch(
            group=game.group,
            entrants=[r["entry"].user for r in rows],
            winners=winners,
            entry_fee=game.entry_fee,
            prize_pool=main_pot,
            description=f"Golf Main Pot - {game.event.name} ({game.group.name})",
        )

    # -- 2. Fines ------------------------------------------------------
    for row in rows:
        if row["fines"] > 0:
            apply_batch(
                group=game.group,
                entrants=[row["entry"].user],
                entry_fee=row["fines"],
                description=(
                    f"Golf Missed Cut Fines - {game.event.name} "
                    f"({row['missed_cuts']} golfer(s))"
                ),
            )

    # -- 3. Tournament winner pot ----------------------------------------------
    fines_by_user = {r["entry"].user: r["fines"] for r in rows}
    fines = sum(fines_by_user.values())
    pot = lock_pot_for_settlement(game)
    in_play = pot.balance if pot else Decimal("0.00")

    winning_picks = list(
        DraftPick.objects.filter(game=game, is_tournament_winner=True)
        .select_related("game_entry__user", "golfer")
    )
    secondary_winners = list({p.game_entry.user for p in winning_picks})

    eligible = get_eligible_ids(pot) if pot else set()
    pot_winners = [u for u in secondary_winners if u.id in eligible]
    names = ", ".join(p.golfer.full_name for p in winning_picks)

    if secondary_winners and fines > 0:
        apply_batch(
            group=game.group,
            winners=secondary_winners,
            prize_pool=fines,
            description=(
                f"Golf Tournament Winner Pot - {game.event.name} "
                f"(picked {names})"
            ),
        )
    if pot_winners:
        apply_batch(
            group=game.group,
            winners=pot_winners,
            prize_pool=in_play,
            description=f"Golf Rollover Pot - {pot.name}, won at {game.event.name}",
        )
    update_pot_after_game(game, pot, fines_by_user, bool(secondary_winners), pot_winners)

    # -- 4. Results, then finished -------------------------------------
    def share(pot, users, user):
        if user not in users:
            return Decimal("0.00")
        return (pot / len(users)).quantize(Decimal("0.01"), rounding=ROUND_DOWN)

    for row in rows:
        entry = row["entry"]
        GolfGameResult.objects.update_or_create(
            game=game,
            user=entry.user,
            defaults={
                "final_rank": entry.final_rank,
                "final_score": entry.final_score,
                "main_pot_won": share(main_pot, winners, entry.user),
                "secondary_pot_won": (
                    share(fines, secondary_winners, entry.user)
                    + share(in_play, pot_winners, entry.user)
                ),
                "fines_paid": row["fines"],
            },
        )

    game.rollover_amount = in_play
    game.status = GolfGame.Status.FINISHED
    game.save(update_fields=["status", "rollover_amount"])

    news.golf_settled(
        game, winners, main_pot, names, secondary_winners, fines, in_play, pot_winners
    )
    return True


def report_round(game):
    """News after each round: who leads, and after the cut, who was fined."""
    last_round = max(
        (s.round for s in GolferScore.objects.filter(event=game.event) if _has_played(s)),
        default=None,
    )
    if last_round is None:
        return
    rows = build_standings(game)
    leaders = [r for r in rows if r["rank"] == 1 and r["total_score"] is not None]
    if leaders:
        news.golf_round_over(
            game, last_round, [r["entry"].user for r in leaders], leaders[0]["total_score"]
        )
    fines = [(r["entry"].user, r["missed_cuts"], r["fines"]) for r in rows if r["fines"] > 0]
    if fines and last_round > CUT_ROUND:
        news.golf_missed_cuts(game, fines)


def process_active_games(games):
    """Refresh each active game and settle it if its event is over. Returns settled games."""
    settled = []
    for game in games:
        update_pick_scores(game)
        if settle_game(game):
            settled.append(game)
        else:
            report_round(game)
    return settled
