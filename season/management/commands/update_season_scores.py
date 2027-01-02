# season/management/commands/update_season_scores.py
from django.core.management.base import BaseCommand
from django.db import transaction
from django.db.models import Max
import decimal

from player_messages import news
from season.models import (
    Game, PlayerPick, PlayerScoreSnapshot,
    StandingsRow, StandingsBatch, Handicap, PickType,
)
from season.services.money import game_batches
from season.services.scoring import add_up_leagues, get_scores


def report_leaders():
    """News when the lead changes, by the same points as the season page."""
    for game in Game.objects.filter(status=Game.Status.ACTIVE).select_related("group"):
        totals = add_up_leagues(get_scores(game, game_batches(game)))
        if not any(t["played"] for t in totals.values()):
            continue
        best = max(t["points"] for t in totals.values())
        news.season_leader(game, [
            pg.user for pg in game.players.select_related("user")
            if pg.id in totals and totals[pg.id]["points"] == best
        ], best)


class Command(BaseCommand):
    help = "Update PlayerScoreSnapshot for the latest standings batches."

    # All or nothing, so a failure can't leave a league without scores
    @transaction.atomic
    def handle(self, *args, **options):
        # --- Get latest batch per league ---
        latest_batches = (
            StandingsBatch.objects.values("league_id")
            .annotate(latest_taken_at=Max("taken_at"))
        )

        batch_map = {}
        for row in latest_batches:
            batch = StandingsBatch.objects.get(
                league_id=row["league_id"],
                taken_at=row["latest_taken_at"],
            )
            batch_map[batch.league_id] = batch

        if not batch_map:
            self.stdout.write(self.style.ERROR("No standings batches found"))
            return

        self.stdout.write(f"Scoring {len(batch_map)} leagues")

        # --- Clear old snapshots for these batches ---
        PlayerScoreSnapshot.objects.filter(batch__in=batch_map.values()).delete()

        picks = PlayerPick.objects.select_related(
            "player_game", "game_league", "team", "game_league__league"
        )

        agg = {}

        for pick in picks:
            league = pick.game_league.league
            batch = batch_map.get(league.id)
            if not batch:
                continue

            try:
                row = StandingsRow.objects.get(batch=batch, team=pick.team)
            except StandingsRow.DoesNotExist:
                self.stdout.write(
                    f"Skipped pick {pick.id}: no row for {pick.team} in {league}"
                )
                continue

            points = row.pure_points
            win_points = decimal.Decimal("0")
            handicap_points = decimal.Decimal("0")
            lose_points = decimal.Decimal("0")

            if pick.pick_type == PickType.WIN:
                win_points = decimal.Decimal(str(points))
            elif pick.pick_type == PickType.HANDICAP:
                try:
                    hcp = Handicap.objects.get(
                        game_league=pick.game_league, team=pick.team
                    )
                    season_games = pick.game_league.league.season_games
                    per_game = decimal.Decimal(str(hcp.points)) / decimal.Decimal(str(season_games))
                    handicap_points = decimal.Decimal(str(points)) + per_game * decimal.Decimal(str(row.played))
                except Handicap.DoesNotExist:
                    handicap_points = decimal.Decimal(str(points))
            elif pick.pick_type == PickType.LOSE:
                lose_points = decimal.Decimal(str(points))

            key = (pick.player_game_id, pick.game_league_id, batch.id)
            agg.setdefault(key, {
                "win": decimal.Decimal("0"),
                "hcp": decimal.Decimal("0"),
                "lose": decimal.Decimal("0"),
            })
            agg[key]["win"] += win_points
            agg[key]["hcp"] += handicap_points
            agg[key]["lose"] += lose_points

        # --- Save snapshots ---
        snapshots = []
        for (player_game_id, game_league_id, batch_id), scores in agg.items():
            league_total = scores["win"] + scores["hcp"] - scores["lose"]
            snap = PlayerScoreSnapshot.objects.create(
                player_game_id=player_game_id,
                game_league_id=game_league_id,
                batch_id=batch_id,
                win_points=scores["win"],
                handicap_points=scores["hcp"],
                lose_points=scores["lose"],
                league_total_points=league_total,
                overall_total_points=league_total,  # updated below
            )
            snapshots.append(snap)

        # --- League ranks ---
        for (game_league_id, batch_id) in set((k[1], k[2]) for k in agg.keys()):
            league_snaps = [
                s for s in snapshots
                if s.game_league_id == game_league_id and s.batch_id == batch_id
            ]
            league_snaps.sort(key=lambda s: s.league_total_points, reverse=True)
            for snap in league_snaps:
                # Tied players share a rank
                snap.league_rank = 1 + sum(
                    s.league_total_points > snap.league_total_points for s in league_snaps
                )
                snap.save(update_fields=["league_rank"])

        # --- Overall totals: sum league_total_points per player across leagues ---
        # Key fix: group by player_game_id ONLY (not batch_id)
        # Each player has one snapshot per league -- sum them
        player_totals = {}
        for snap in snapshots:
            pid = snap.player_game_id
            player_totals[pid] = player_totals.get(pid, decimal.Decimal("0")) + snap.league_total_points

        # Update snapshots with overall total
        for snap in snapshots:
            snap.overall_total_points = player_totals.get(
                snap.player_game_id, snap.league_total_points
            )
            snap.save(update_fields=["overall_total_points"])

        # --- Overall ranks ---
        ranked = sorted(player_totals.items(), key=lambda kv: kv[1], reverse=True)
        batch_id_list = [b.id for b in batch_map.values()]
        for player_game_id, total in ranked:
            rank = 1 + sum(other > total for _, other in ranked)
            PlayerScoreSnapshot.objects.filter(
                player_game_id=player_game_id,
                batch_id__in=batch_id_list,
            ).update(overall_rank=rank)

        report_leaders()
        self.stdout.write(self.style.SUCCESS("Scoring complete."))
