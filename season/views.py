# season/views.py
from .models import (
    StandingsRow, PlayerPick, PickType,
    Handicap, PrizeCategory, PlayerGame, Game, GameLeague, League, Team,
)
from .utils.season_helpers import (
    get_group_and_game_selection,
    get_latest_batches_map,
)
from collections import OrderedDict
from datetime import date
from decimal import Decimal, InvalidOperation
from django.http import Http404
from django.shortcuts import render, redirect
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.utils.formats import date_format
from django.utils.timezone import localdate, localtime, now
from season.prize_config import (
    TEAMS_TO_WIN_BEST, TEAMS_TO_WIN_WORST,
    TEAMS_TO_LOSE_BEST, TEAMS_TO_LOSE_WORST,
    LEAGUE_WINNER_PER_PLAYER, MONTHLY_PER_PLAYER,
    OVERALL_LOSER_PENALTIES,
)
from season.services.create_game import create_season_game
from season.services.form import (
    LAST_GAMES, form_table, form_tables, ladder_rows, match_form, points_history,
    ranking_points, spread,
)
from season.services.money import game_batches, get_awards, player_totals
from season.services.monthly import MonthNotReady, current_month_picks, month_scores
from season.services.scoring import (
    add_up_leagues, get_league_places, get_pick_scores, get_scores, get_team_scores,
)
from bet_club.ui import PLAYER_COLOURS, member_looks
from groups.models import UserGroup
from player_messages import news

CATEGORY_NAMES = {
    PrizeCategory.OVERALL: "Overall",
    PrizeCategory.LEAGUE_WINNER: "Leagues",
    PrizeCategory.TEAMS_TO_WIN: "Teams to Win",
    PrizeCategory.TEAMS_TO_LOSE: "Teams to Lose",
    PrizeCategory.MONTH_WINNER: "Monthly",
}

LEAGUE_CODE_MAP = {
    "Premier League": "PL",
    "Championship": "CH",
    "League One": "L1",
    "League Two": "L2",
}

PICK_TYPE_CODE = {"win": "W", "handicap": "H", "lose": "L"}


def _base_ctx(sel):
    return {
        "user_groups": sel["user_groups"],
        "selected_group": sel["selected_group"],
        "group_games": sel["group_games"],
        "selected_game": sel["selected_game"],
        "colours": _player_colours(sel["selected_game"]),
    }


@login_required
def season_overall(request):
    sel = get_group_and_game_selection(request.user, request)
    ctx = _base_ctx(sel)
    selected_game = sel["selected_game"]
    selected_group = sel["selected_group"]

    # ---- Open/Draft games visible to group members ----
    open_games = []
    if selected_group:
        for g in Game.objects.filter(
            group=selected_group,
            status__in=[Game.Status.OPEN, Game.Status.DRAFT],
        ).select_related("created_by").prefetch_related("players"):

            is_creator = g.created_by == request.user
            is_member = g.players.filter(user=request.user).exists()

            # Check handicaps
            game_leagues = GameLeague.objects.filter(game=g, active=True).select_related("league")
            missing_handicaps = []
            for gl in game_leagues:
                batch = get_latest_batches_map().get(gl.league_id)
                if batch:
                    teams_in_league = StandingsRow.objects.filter(
                        batch=batch
                    ).values_list("team_id", flat=True)
                    for team_id in teams_in_league:
                        if not Handicap.objects.filter(game_league=gl, team_id=team_id).exists():
                            missing_handicaps.append(gl.league.name)
                            break

            open_games.append({
                "game": g,
                "is_creator": is_creator,
                "is_member": is_member,
                "num_players": g.players.count(),
                "missing_handicaps": list(set(missing_handicaps)),
                "has_order": g.players.count() > 0,
            })

    ctx["open_games"] = open_games

    if not selected_game:
        ctx.update({"overall": [], "league_ranks": {}, "latest_time": None})
        return render(request, "season/season_overall.html", ctx)

    batches = game_batches(selected_game)
    scores = get_scores(selected_game, batches)
    league_places = get_league_places(scores)
    totals = add_up_leagues(scores)
    leagues = _game_leagues(selected_game)
    awards = get_awards(selected_game, batches)

    league_ranks = {}
    overall_list = []
    for player in player_totals(selected_game, awards):
        pg_id = player["player_game"].id
        if pg_id not in totals:
            continue
        league_ranks[player["username"]] = {
            league.name: league_places[pg_id][league.id]
            for league in leagues if league.id in league_places[pg_id]
        }
        overall_list.append({
            "player_game": player["player_game"],
            "username": player["username"],
            "games_played": totals[pg_id]["played"],
            "total_points": totals[pg_id]["points"],
            "net_total": player["net"],
        })
    overall_list.sort(key=lambda p: p["total_points"], reverse=True)

    # The ladder: the points decide how far down a player is
    count = len(overall_list)
    rows = ladder_rows(count)
    at = spread([p["total_points"] for p in overall_list], rows)
    for player, row in zip(overall_list, at):
        points = player["total_points"]
        player["place"] = 1 + sum(p["total_points"] > points for p in overall_list)
        player["tied"] = sum(p["total_points"] == points for p in overall_list) > 1
        player["row"] = row
        ranks = league_ranks[player["username"]]
        player["league_places"] = [
            {
                "code": LEAGUE_CODE_MAP.get(league.name, league.code),
                "place": ranks.get(league.name),
                "heat": _heat(ranks.get(league.name), count),
            }
            for league in leagues
        ]

    latest_time = max(
        (batches[lg.id].taken_at for lg in leagues if lg.id in batches), default=None,
    )

    tables = form_tables(
        selected_game, [p["player_game"] for p in overall_list], batches,
    ) if overall_list else []

    ctx.update({
        "overall": overall_list,
        "ladder_rows": rows,
        "league_codes": [LEAGUE_CODE_MAP.get(lg.name, lg.code) for lg in leagues],
        "league_ladders": _league_ladders(leagues, scores, overall_list, rows),
        "form_tables": tables,
        "history": _history(request.user, selected_game, batches, overall_list, ctx["colours"]),
        "summary": _my_summary(request.user, selected_game, batches, overall_list),
        "league_ranks": league_ranks,
        "latest_time": latest_time,
    })
    return render(request, "season/season_overall.html", ctx)


@login_required
def season_team_rankings(request):
    """Every team to win and every team to lose, best first, with the prizes."""
    sel = get_group_and_game_selection(request.user, request)
    ctx = _base_ctx(sel)
    selected_game = sel["selected_game"]

    teams, teams_to_lose, batches = [], [], {}
    if selected_game:
        batches = game_batches(selected_game)
        teams, teams_to_lose = _ranked_teams(selected_game, batches)
        prizes = _team_prizes(get_awards(selected_game, batches))
        names = _players_by_id(selected_game)
        for team in teams + teams_to_lose:
            _describe_team(team, prizes, names)

    ctx.update({
        "teams": teams,
        "teams_to_lose": teams_to_lose,
        "latest_time": _latest_time(selected_game, batches),
    })
    return render(request, "season/team_rankings.html", ctx)


@login_required
def season_by_league(request):
    sel = get_group_and_game_selection(request.user, request)
    ctx = _base_ctx(sel)
    selected_game = sel["selected_game"]
    player_games = sel["player_games"]

    if not selected_game:
        ctx.update({"latest_time": None, "league_data": {}})
        return render(request, "season/byleagues.html", ctx)

    batches = game_batches(selected_game)
    scores = get_scores(selected_game, batches)
    places = get_league_places(scores)
    prizes = {
        (award.league.id, award.recipient.id): award.prize_value
        for award in get_awards(selected_game, batches)
        if award.prize_pool.category == PrizeCategory.LEAGUE_WINNER
        and award.league and award.recipient
    }
    league_data = {}
    for league in _game_leagues(selected_game):
        rows = [
            (pg, scores[pg.id][league.id])
            for pg in player_games.select_related("user")
            if league.id in scores.get(pg.id, {})
        ]
        if rows:
            league_data[league.name] = {
                pg.user.username: {
                    "player_game": pg,
                    "place": places[pg.id][league.id],
                    "total_points": e["points"],
                    "games_played": e["played"],
                    "prize": prizes.get((league.id, pg.id)),
                }
                for pg, e in sorted(rows, key=lambda r: -r[1]["points"])
            }

    ctx.update({
        "latest_time": _latest_time(selected_game, batches),
        "league_data": league_data,
    })
    return render(request, "season/byleagues.html", ctx)


@login_required
def season_my_teams(request):
    """The user's own teams in detail, then everybody's."""
    sel = get_group_and_game_selection(request.user, request)
    ctx = _base_ctx(sel)
    selected_game = sel["selected_game"]
    if not selected_game:
        ctx.update({"picks_data": [], "squads": []})
        return render(request, "season/myteams.html", ctx)

    batches = game_batches(selected_game)
    squads = _squads(selected_game, batches, get_awards(selected_game, batches))
    ctx.update({
        "picks_data": next(
            (s["teams"] for s in squads.values()
             if s["player_game"].user_id == request.user.id), [],
        ),
        "squads": sorted(
            (s for s in squads.values() if s["teams"]),
            key=lambda s: -(s["points"] or 0),
        ),
        "latest_time": _latest_time(selected_game, batches),
    })
    return render(request, "season/myteams.html", ctx)


@login_required
def season_player(request, player_id):
    """One player's teams and money."""
    sel = get_group_and_game_selection(request.user, request)
    ctx = _base_ctx(sel)
    game = sel["selected_game"]
    # Only players of a game in one of the user's groups
    if not game or not game.players.filter(id=player_id).exists():
        raise Http404("No such player in this game")

    batches = game_batches(game)
    awards = get_awards(game, batches)
    squads = _squads(game, batches, awards)
    squad = squads[player_id]
    matches = {t["pick"].id: t["matches"][::-1] for t in match_form(game, batches)[1]}
    for team in squad["teams"]:
        team["matches"] = matches.get(team["pick_id"], [])

    def money(found):
        return next(
            p["net"] for p in player_totals(game, found)
            if p["player_game"].id == player_id
        )

    points = [s["points"] for s in squads.values() if s["points"] is not None]
    ctx.update({
        "squad": squad,
        "players": sorted(
            (s["player_game"] for s in squads.values()),
            key=lambda pg: pg.user.username.lower(),
        ),
        "place": (
            1 + sum(p > squad["points"] for p in points)
            if squad["points"] is not None else None
        ),
        "net": money(awards),
        "money": [
            {
                "name": name,
                "amount": money([a for a in awards if a.prize_pool.category == category]),
            }
            for category, name in CATEGORY_NAMES.items()
        ],
        "last_games": LAST_GAMES,
        "latest_time": _latest_time(game, batches),
    })
    return render(request, "season/player.html", ctx)


@login_required
def season_form(request):
    """Every picked team's last few games, most points gained first."""
    sel = get_group_and_game_selection(request.user, request)
    ctx = _base_ctx(sel)
    selected_game = sel["selected_game"]

    teams, table = [], []
    if selected_game:
        players = _players_by_id(selected_game)
        teams = match_form(selected_game, game_batches(selected_game))[1]
        table = form_table(players.values(), teams) if teams else []
        teams.sort(key=lambda t: (-ranking_points(t), t["pick"].team.name))
        for team in teams:
            _describe_team(team, {}, players)
            team["matches"] = team["matches"][::-1]  # latest on the right
    ctx.update({"teams": teams, "table": table, "last_games": LAST_GAMES})
    return render(request, "season/form.html", ctx)


@login_required
def season_monthly(request):
    sel = get_group_and_game_selection(request.user, request)
    ctx = _base_ctx(sel)
    selected_game = sel["selected_game"]

    table, months = [], []
    if selected_game:
        awards = [a for a in get_awards(selected_game) if a.awarded_for_month]
        won = {}   # (year, month) -> awards
        for award in awards:
            month = award.awarded_for_month
            won.setdefault((month.year, month.month), []).append(award)

        if selected_game.status != Game.Status.FINISHED:
            scores = current_month_picks(selected_game, game_batches(selected_game))
            if scores:
                table = form_table(_players_by_id(selected_game).values(), scores)
                money = {
                    p["player_game"].id: p["net"]
                    for p in player_totals(selected_game, awards)
                }
                for row in table:
                    row["money"] = money[row["player_game"].id]

        today = localdate()
        year = min(won)[0] if won else today.year
        first_month = min(won)[1] if won else today.month
        if first_month < 7:  # the season began the summer before
            year -= 1
        for number in (8, 9, 10, 11, 12, 1, 2, 3, 4, 5):
            key = (year if number >= 8 else year + 1, number)
            months.append({
                "date": date(*key, 1),
                "awards": won.get(key, []),
                "leaders": [
                    r for r in table if r["total"] == table[0]["total"]
                ] if key == (today.year, today.month) and any(
                    r["won_played"] or r["lost_played"] for r in table
                ) else [],
            })

    ctx.update({
        "table": {
            "title": f"{localdate():%B} so far", "rows": table,
        } if table else None,
        "months": months,
    })
    return render(request, "season/monthly.html", ctx)


@login_required
def prize_summary(request):
    sel = get_group_and_game_selection(request.user, request)
    ctx = _base_ctx(sel)
    selected_game = sel["selected_game"]

    grouped = OrderedDict((k, []) for k in CATEGORY_NAMES.values())

    if not selected_game:
        ctx.update({"grouped_payouts": grouped, "sections": []})
        return render(request, "season/season_money.html", ctx)

    awards = get_awards(selected_game)
    months = {}
    for award in awards:
        month = award.awarded_for_month
        if month:
            if month not in months:
                try:
                    months[month] = month_scores(selected_game, month)
                except MonthNotReady:
                    months[month] = {}
            award.games = months[month].get(award.recipient.id, {}).get("played")
        if award.winning_pick:
            league = award.winning_pick.team.league
            award.league_code = LEAGUE_CODE_MAP.get(league.name, league.code)
            award.type_code = PICK_TYPE_CODE.get(award.winning_pick.pick_type)
        grouped[CATEGORY_NAMES[award.prize_pool.category]].append(award)
    grouped["Monthly"].sort(key=lambda a: a.awarded_for_month or date.min)

    player = ["rank", "player", "games", "points", "prize_value"]
    team = ["rank", "winning_pick", "player", "league", "type", "games", "points", "prize_value"]
    sections = [("Overall", "", player, grouped["Overall"])]
    for name in ("Teams to Win", "Teams to Lose"):
        for title, note, wins in (("Best", "", True), ("Worst", "worst first", False)):
            sections.append((f"{title} {name.lower()}", note, team, [
                a for a in grouped[name] if (a.prize_value > 0) == wins
            ]))
    sections[1:1] = [("Leagues", "", ["prize_pool"] + player[1:], grouped["Leagues"])]
    sections.append(("Monthly", "", ["month"] + player[1:], grouped["Monthly"]))

    ctx.update({
        "grouped_payouts": grouped,
        "player_totals": player_totals(selected_game, awards),
        "sections": [
            {"title": title, "note": note, "columns": columns, "awards": found}
            for title, note, columns, found in sections if found
        ],
    })
    return render(request, "season/season_money.html", ctx)


# -------------------------------------------------------
# Helpers
# -------------------------------------------------------

def _game_leagues(game):
    """The game's leagues, top division first."""
    order = list(LEAGUE_CODE_MAP)
    return sorted(
        (gl.league for gl in game.game_leagues.select_related("league")),
        key=lambda lg: (order.index(lg.name) if lg.name in order else 99, lg.name),
    )


def _latest_time(game, batches):
    if not game:
        return None
    ids = {lg.id for lg in _game_leagues(game)}
    return max((b.taken_at for i, b in batches.items() if i in ids), default=None)


def _players_by_id(game):
    return {pg.id: pg for pg in game.players.select_related("user")}


def _player_colours(game):
    """Player game id -> colour number, the same on every page."""
    if not game:
        return {}
    players = list(game.players.order_by("id").values_list("id", "user_id"))
    looks = member_looks(game.group)
    colours = {pg_id: looks[user_id][0] for pg_id, user_id in players if user_id in looks}
    if len(set(colours.values())) == len(players):
        return colours
    # Someone left the group, or it is too big for a colour each
    return {pg_id: i % PLAYER_COLOURS + 1 for i, (pg_id, _) in enumerate(players)}


def _heat(place, count):
    """Colour for a place: green for 1st, through to red for last."""
    if not place or count < 2:
        return ""
    if place == 1:
        return "first"
    if place == count:
        return "last"
    return "high" if place <= count / 2 else "low"


def _league_ladders(leagues, scores, players, rows):
    """
    Each league's players, placed by points like the main ladder. All leagues
    share one scale, so they can be compared with each other.
    """
    totals = {
        league.id: sorted(
            ((scores[p["player_game"].id][league.id]["points"], p["player_game"])
             for p in players if league.id in scores[p["player_game"].id]),
            key=lambda x: -x[0],
        )
        for league in leagues
    }
    every = [points for found in totals.values() for points, _ in found]
    if not every:
        return []
    return [
        {
            "name": league.name,
            "players": [
                {"player_game": pg, "points": points, "row": row}
                for (points, pg), row in zip(totals[league.id], spread(
                    [points for points, _ in totals[league.id]],
                    rows, max(every), min(every),
                ))
            ],
        }
        for league in leagues
    ]


def _squads(game, batches, awards):
    """
    Every player's teams, by league, with points and prizes:
    {player game id: {"player_game", "points", "teams"}}
    """
    totals = add_up_leagues(get_scores(game, batches))
    prizes = _team_prizes(awards)
    handicaps = {
        (h.game_league_id, h.team_id): h.points
        for h in Handicap.objects.filter(game_league__game=game)
    }
    points = {
        s["pick"].id: s["points"] for s in get_pick_scores(game, batches)
    }
    rows = {
        (r.batch.league_id, r.team_id): r
        for r in StandingsRow.objects.filter(
            batch__in=batches.values(), team__picks__game_league__game=game,
        ).select_related("batch").distinct()
    }

    squads = {
        pg_id: {
            "player_game": pg, "teams": [],
            "points": totals.get(pg_id, {}).get("points"),
        }
        for pg_id, pg in _players_by_id(game).items()
    }
    type_order = [PickType.WIN, PickType.HANDICAP, PickType.LOSE]
    for pick in PlayerPick.objects.filter(
        game_league__game=game
    ).select_related("team", "game_league__league").order_by("pick_number", "id"):
        league = pick.game_league.league
        row = rows.get((league.id, pick.team_id))
        squad = squads[pick.player_game_id]["teams"]
        squad.append({
            "round": len(squad) + 1,
            "pick_id": pick.id,
            "team": pick.team,
            "league_id": league.id,
            "league": LEAGUE_CODE_MAP.get(league.name, league.code),
            "pick_type": PICK_TYPE_CODE.get(pick.pick_type, pick.pick_type),
            "type_order": type_order.index(pick.pick_type),
            "position": row.position if row else None,
            "played": row.played if row else 0,
            "won": row.wins if row else 0,
            "drawn": row.draws if row else 0,
            "lost": row.losses if row else 0,
            "our_points": points.get(pick.id, Decimal("0")),
            "handicap": (
                handicaps.get((pick.game_league_id, pick.team_id))
                if pick.pick_type == PickType.HANDICAP else None
            ),
            "prize": prizes.get(pick.id, 0),
        })

    order = {lg.id: i for i, lg in enumerate(_game_leagues(game))}
    for squad in squads.values():
        squad["teams"].sort(key=lambda t: (order.get(t["league_id"], 99), t["type_order"]))
    return squads


def _history(user, game, batches, players, colours):
    """The points chart's data, for chart.js, or None if there isn't enough."""
    dates, points = points_history(game, batches)
    if not dates:
        return None
    places = {
        pg_id: [
            1 + sum(other[week] > mine[week] for other in points.values())
            for week in range(len(dates))
        ]
        for pg_id, mine in points.items()
    }
    return {
        "dates": [date_format(localtime(d), "j M") for d in dates],
        "players": [
            {
                "name": p["username"],
                "colour": colours[p["player_game"].id],
                "me": p["player_game"].user_id == user.id,
                "points": [float(x) for x in points[p["player_game"].id]],
                "places": places[p["player_game"].id],
            }
            for p in players if p["player_game"].id in points
        ],
    }


def _ranked_teams(game, batches):
    """(teams to win, teams to lose) from get_team_scores(), best first."""
    teams = get_team_scores(game, batches)
    to_win = [t for t in teams if t["pick"].pick_type != PickType.LOSE]
    to_lose = [t for t in teams if t["pick"].pick_type == PickType.LOSE]
    to_win.sort(key=lambda t: (-t["points"], t["pick"].team.name))
    to_lose.sort(key=lambda t: (t["points"], t["pick"].team.name))
    for found in (to_win, to_lose):
        for team in found:
            team["place"] = 1 + next(
                i for i, t in enumerate(found) if t["points"] == team["points"]
            )
    return to_win, to_lose


def _team_prizes(awards):
    """PlayerPick id -> what the team wins, or pays if negative."""
    prizes = {}
    for award in awards:
        if award.winning_pick:
            pick_id = award.winning_pick.id
            prizes[pick_id] = prizes.get(pick_id, 0) + award.prize_value
    return prizes


def _describe_team(team, prizes, players):
    """Add what the team lists show to an entry with a "pick"."""
    pick = team["pick"]
    league = pick.game_league.league
    team.update({
        "team": pick.team,
        "player_game": players[pick.player_game_id],
        "league": LEAGUE_CODE_MAP.get(league.name, league.code),
        "pick_type": PICK_TYPE_CODE.get(pick.pick_type, pick.pick_type),
        "prize": prizes.get(pick.id, 0),
    })


def _my_summary(user, game, batches, players):
    """How the user's season is going, or None if there is nothing to say yet."""
    me = next((p for p in players if p["player_game"].user_id == user.id), None)
    if not me:
        return None
    others = [p["total_points"] for p in players if p is not me]
    gap = None
    if others:
        # Behind the leader, or ahead of whoever is next
        gap = abs(max(others) - me["total_points"])

    # Each team's place among all the teams to win, or all the teams to lose
    mine = []
    to_win, to_lose = _ranked_teams(game, batches)
    if not any(t["played"] for t in to_win + to_lose):
        return None
    for kind, teams in (("win", to_win), ("lose", to_lose)):
        for team in teams:
            if team["pick"].player_game_id == me["player_game"].id:
                mine.append({
                    "team": team["pick"].team, "kind": kind,
                    "place": team["place"], "count": len(teams),
                    "share": team["place"] / len(teams),
                })
    mine.sort(key=lambda t: t["share"])

    season_games = sum(
        league_games if pick_type != PickType.LOSE else -league_games
        for pick_type, league_games in PlayerPick.objects.filter(
            player_game=me["player_game"]
        ).values_list("pick_type", "game_league__league__season_games")
    )
    return {
        "me": me, "gap": gap, "season_games": season_games,
        "best": mine[0] if mine else None,
        "worst": mine[-1] if len(mine) > 1 else None,
    }


@login_required
def create_game(request):
    leagues = League.objects.all().order_by("name")
    user_groups = UserGroup.objects.filter(members=request.user)

    if request.method == "POST":
        name = request.POST.get("name", "").strip()
        group_id = request.POST.get("group_id")
        league_ids = request.POST.getlist("league_ids")
        draft_date_str = request.POST.get("draft_date", "").strip()
        draft_method = request.POST.get("draft_method", "straight")

        prizes = _typed_amounts(request.POST)

        errors = []
        if not name:
            errors.append("Game name is required.")
        if not group_id:
            errors.append("Please select a group.")
        if not league_ids:
            errors.append("Please select at least one league.")

        group = user_groups.filter(id=group_id).first()
        if not group:
            errors.append("Invalid group selected.")
        for label, best, worst in (
            ("Teams to Win", "tw_best", "tw_worst"),
            ("Teams to Lose", "tl_best", "tl_worst"),
        ):
            won = sum(row["amount"] for row in prizes[best])
            paid = -sum(row["amount"] for row in prizes[worst])
            if won != paid:
                errors.append(
                    f"{label}: the prizes come to £{won} but the penalties "
                    f"come to £{paid}. They need to match."
                )

        if errors:
            for e in errors:
                messages.error(request, e)
            return render(request, "season/create_game.html", {
                "leagues": leagues,
                "user_groups": user_groups,
                "defaults": prizes,
            })

        selected_leagues = list(League.objects.filter(id__in=league_ids))

        draft_date = None
        if draft_date_str:
            from django.utils.dateparse import parse_datetime
            from django.utils.timezone import make_aware
            try:
                dt = parse_datetime(draft_date_str)
                draft_date = make_aware(dt) if dt and dt.tzinfo is None else dt
            except Exception:
                pass

        try:
            game = create_season_game(
                name=name,
                group=group,
                created_by=request.user,
                leagues=selected_leagues,
                draft_date=draft_date,
                draft_method=draft_method,
                teams_to_win_best=prizes["tw_best"],
                teams_to_win_worst=prizes["tw_worst"],
                teams_to_lose_best=prizes["tl_best"],
                teams_to_lose_worst=prizes["tl_worst"],
                league_winner_per_player=prizes["league_per_player"],
                monthly_per_player=prizes["monthly_per_player"],
                overall_penalties=prizes["overall_penalties"],
            )
            news.season_created(game, request.user)
            messages.success(request, f"Game '{game.name}' created! Share the draft date with players.")
            return redirect("season_overall")
        except Exception as e:
            import traceback
            error_detail = traceback.format_exc()
            messages.error(request, f"Failed to create game: {e}")
            return render(request, "season/create_game.html", {
                "leagues": leagues,
                "user_groups": user_groups,
                "defaults": prizes,
                "error_detail": error_detail,
            })

    return render(request, "season/create_game.html", {
        "leagues": leagues,
        "user_groups": user_groups,
        "defaults": _default_amounts(),
    })


def _default_amounts():
    """Build defaults dict for template pre-filling."""
    return {
        "tw_best": TEAMS_TO_WIN_BEST,
        "tw_worst": TEAMS_TO_WIN_WORST,
        "tl_best": TEAMS_TO_LOSE_BEST,
        "tl_worst": TEAMS_TO_LOSE_WORST,
        "league_per_player": LEAGUE_WINNER_PER_PLAYER,
        "monthly_per_player": MONTHLY_PER_PLAYER,
        "overall_penalties": OVERALL_LOSER_PENALTIES,
    }


def _typed_amounts(data):
    """
    The prize amounts from the create form, in the same shape as
    _default_amounts(). Empty or unreadable boxes keep their default.
    """
    def amount(key, default):
        try:
            value = Decimal(data.get(key, "").strip()).quantize(Decimal("0.01"))
        except InvalidOperation:
            return default
        return value

    defaults = _default_amounts()
    typed = {}
    for key, field, sign in (
        ("tw_best", "tw_best", 1), ("tw_worst", "tw_worst", -1),
        ("tl_best", "tl_best", 1), ("tl_worst", "tl_worst", -1),
        ("overall_penalties", "overall_penalty", -1),
    ):
        # Penalties are stored as negative, whether or not a minus was typed
        typed[key] = [
            {
                "rank": row["rank"],
                "amount": sign * abs(amount(f"{field}_{row['rank']}", row["amount"])),
            }
            for row in defaults[key]
        ]
    for key in ("league_per_player", "monthly_per_player"):
        typed[key] = abs(amount(key, defaults[key]))
    return typed


@login_required
def join_game(request, game_id):
    game = Game.objects.get(id=game_id)
    if game.status not in (Game.Status.OPEN, Game.Status.DRAFT):
        messages.error(request, "This game is not open for joining.")
        return redirect("season_overall")
    if game.players.filter(id=request.user.id).exists():
        messages.warning(request, "You have already joined this game.")
    else:
        PlayerGame.objects.create(game=game, user=request.user)
        news.season_joined(game, request.user)
        messages.success(request, f"You have joined '{game.name}'.")
    return redirect("season_overall")


@login_required
def edit_handicaps(request, game_id):
    game = Game.objects.get(id=game_id)
    if game.created_by != request.user:
        messages.error(request, "Only the game creator can edit handicaps.")
        return redirect("season_overall")

    game_leagues = GameLeague.objects.filter(
        game=game, active=True
    ).select_related("league")

    batch_map = get_latest_batches_map()

    # Build team list per league with current handicap values
    league_data = []
    for gl in game_leagues:
        batch = batch_map.get(gl.league_id)
        teams = []
        if batch:
            for row in StandingsRow.objects.filter(
                batch=batch
            ).select_related("team").order_by("position"):
                hcp = Handicap.objects.filter(
                    game_league=gl, team=row.team
                ).first()
                teams.append({
                    "team": row.team,
                    "position": row.position,
                    "handicap": hcp.points if hcp else None,
                })
        league_data.append({"game_league": gl, "teams": teams})

    if request.method == "POST":
        for gl_data in league_data:
            gl = gl_data["game_league"]
            for t in gl_data["teams"]:
                key = f"hcp_{gl.id}_{t['team'].id}"
                val = request.POST.get(key, "").strip()
                if val:
                    try:
                        pts = Decimal(val)
                        Handicap.objects.update_or_create(
                            game_league=gl,
                            team=t["team"],
                            defaults={"points": pts},
                        )
                    except Exception:
                        pass
        messages.success(request, "Handicaps saved.")
        return redirect("season_edit_handicaps", game_id=game.id)

    return render(request, "season/edit_handicaps.html", {
        "game": game,
        "league_data": league_data,
    })


@login_required
def edit_draft_date(request, game_id):
    game = Game.objects.get(id=game_id)
    if game.created_by != request.user:
        messages.error(request, "Only the game creator can update the draft date.")
        return redirect("season_overall")

    if request.method == "POST":
        draft_date_str = request.POST.get("draft_date", "").strip()
        draft_method = request.POST.get("draft_method", game.draft_method)
        if draft_date_str:
            from django.utils.dateparse import parse_datetime
            from django.utils.timezone import make_aware
            try:
                dt = parse_datetime(draft_date_str)
                game.draft_date = make_aware(dt) if dt and dt.tzinfo is None else dt
                game.draft_method = draft_method
                game.save(update_fields=["draft_date", "draft_method"])
                messages.success(request, "Draft date updated.")
            except Exception as e:
                messages.error(request, f"Invalid date: {e}")
        return redirect("season_overall")

    return render(request, "season/edit_draft_date.html", {"game": game})


@login_required
def manage_draft_order(request, game_id):
    game = Game.objects.get(id=game_id)
    if game.created_by != request.user:
        messages.error(request, "Only the game creator can manage the draft order.")
        return redirect("season_overall")

    if game.status not in (Game.Status.OPEN, Game.Status.DRAFT):
        messages.error(request, "Draft order can only be set before the draft starts.")
        return redirect("season_overall")

    from season.models import SeasonDraft, DraftOrder
    from season.services.draft import create_draft, generate_draft_slots
    import random as _random

    # Get or create the draft object
    draft, _ = SeasonDraft.objects.get_or_create(
        game=game,
        defaults={"method": game.draft_method, "started_at": None},
    )

    players = list(
        PlayerGame.objects.filter(game=game).select_related("user").order_by("id")
    )
    current_order = list(
        DraftOrder.objects.filter(draft=draft).select_related("player_game__user").order_by("position")
    )
    current_order_ids = [do.player_game_id for do in current_order]

    # Add any new players not yet in draft order
    new_players = [pg for pg in players if pg.id not in current_order_ids]
    if new_players:
        next_pos = (max((do.position for do in current_order), default=0)) + 1
        for pg in new_players:
            DraftOrder.objects.create(draft=draft, player_game=pg, position=next_pos)
            next_pos += 1
        # Refresh order after adding new players
        current_order = list(
            DraftOrder.objects.filter(draft=draft)
            .select_related("player_game__user")
            .order_by("position")
        )
        current_order_ids = [do.player_game_id for do in current_order]

    # Randomize available if no order set yet, or new players joined since last randomize
    can_randomize = (
        draft.randomized_at_count is None
        or draft.randomized_at_count < len(players)
    )

    if request.method == "POST":
        action = request.POST.get("action")

        if action == "randomize" and can_randomize:
            shuffled = players.copy()
            _random.shuffle(shuffled)
            DraftOrder.objects.filter(draft=draft).delete()
            for i, pg in enumerate(shuffled, start=1):
                DraftOrder.objects.create(draft=draft, player_game=pg, position=i)
            draft.randomized_at_count = len(players)
            draft.save(update_fields=["randomized_at_count"])
            messages.success(request, "Draft order randomised.")
            return redirect("season_manage_draft_order", game_id=game.id)

        elif action == "save_order":
            order_ids = request.POST.getlist("player_order")
            DraftOrder.objects.filter(draft=draft).delete()
            for i, pg_id in enumerate(order_ids, start=1):
                pg = PlayerGame.objects.filter(id=pg_id, game=game).first()
                if pg:
                    DraftOrder.objects.create(draft=draft, player_game=pg, position=i)
            messages.success(request, "Draft order saved.")
            return redirect("season_manage_draft_order", game_id=game.id)

        elif action == "start_draft":
            if len(players) < 2:
                messages.error(request, "Need at least 2 players to start the draft.")
                return redirect("season_manage_draft_order", game_id=game.id)
            if not current_order:
                for i, pg in enumerate(players, start=1):
                    DraftOrder.objects.get_or_create(draft=draft, player_game=pg, defaults={"position": i})

            # Sync overall penalties to actual player count before generating slots
            from season.services.draft import sync_overall_penalties
            sync_overall_penalties(game)

            # Generate all draft slots
            generate_draft_slots(draft)

            # Transition game to DRAFT status
            game.status = Game.Status.DRAFT
            game.save(update_fields=["status"])
            draft.started_at = now()
            draft.save(update_fields=["started_at"])
            news.season_draft_started(game)

            messages.success(request, "Draft started! Players can now make their picks.")
            return redirect("season_overall")

    return render(request, "season/manage_draft_order.html", {
        "game": game,
        "draft": draft,
        "players": players,
        "current_order": current_order,
        "can_randomize": can_randomize,
    })


@login_required
def season_draft(request, game_id):
    from season.models import SeasonDraft, DraftOrder, DraftSlotSeason
    from season.services.draft import get_current_slot, submit_draft_pick

    game = Game.objects.get(id=game_id)
    if game.status != Game.Status.DRAFT:
        messages.error(request, "This game is not in draft mode.")
        return redirect("season_overall")

    try:
        draft = SeasonDraft.objects.get(game=game)
    except SeasonDraft.DoesNotExist:
        messages.error(request, "Draft not initialised.")
        return redirect("season_overall")

    player_game = PlayerGame.objects.filter(game=game, user=request.user).first()

    # --- Current slot: next incomplete slot globally (pick_number order = draft order) ---
    # Refresh draft from DB to get latest phase
    draft.refresh_from_db()
    current_slot = (
        DraftSlotSeason.objects.filter(draft=draft, completed=False)
        .order_by("pick_number")
        .select_related("player_game__user", "game_league__league")
        .first()
    )
    current_picker_slot = current_slot
    if player_game and current_slot:
        is_my_turn = current_slot.player_game_id == player_game.id
    else:
        is_my_turn = False

    # --- Handle pick submission ---
    if request.method == "POST" and is_my_turn:
        team_id = request.POST.get("team_id")
        pick_type = request.POST.get("pick_type")
        if team_id and pick_type:
            team = Team.objects.filter(id=team_id).first()
            if team:
                game_league = GameLeague.objects.filter(
                    game=game, league=team.league
                ).first()
                if not game_league:
                    messages.error(request, "League not found for this team.")
                    return redirect("season_draft", game_id=game.id)
                from season.services.draft import submit_draft_pick as _submit
                pick, error = _submit(
                    draft, current_slot, team, player_game, pick_type, game_league
                )
                if error:
                    messages.error(request, error)
                else:
                    messages.success(request, f"Picked {team.name} ({pick_type}).")
                return redirect("season_draft", game_id=game.id)

    # --- Draft order ---
    draft_order = list(
        DraftOrder.objects.filter(draft=draft)
        .order_by("position")
        .select_related("player_game__user")
    )

    # --- Completed picks (recent first for feed) ---
    # Join slots with their actual pick to show team name
    pick_by_number = {
        p.pick_number: p
        for p in PlayerPick.objects.filter(player_game__game=game)
        .select_related("team", "game_league__league", "player_game__user")
    }
    completed_slots = []
    for slot in (
        DraftSlotSeason.objects.filter(draft=draft, completed=True)
        .order_by("-pick_number")
        .select_related("player_game__user", "game_league__league")
    ):
        completed_slots.append({
            "slot": slot,
            "pick": pick_by_number.get(slot.pick_number),
        })

    # --- Teams per league with handicaps and picks ---
    LEAGUE_ORDER = ["Premier League", "Championship", "League One", "League Two"]
    game_leagues = {
        gl.league.name: gl
        for gl in GameLeague.objects.filter(game=game, active=True).select_related("league")
    }
    batch_map = get_latest_batches_map()

    # All picks made so far
    all_picks = list(
        PlayerPick.objects.filter(player_game__game=game)
        .select_related("team", "player_game__user", "game_league__league")
    )

    # My picks (must be after all_picks)
    my_picks = [p for p in all_picks if p.player_game == player_game]

    league_tables = []
    for league_name in LEAGUE_ORDER:
        gl = game_leagues.get(league_name)
        if not gl:
            continue
        batch = batch_map.get(gl.league_id)
        if not batch:
            continue

        rows = StandingsRow.objects.filter(batch=batch).select_related("team")

        teams = []
        for row in rows:
            hcp = Handicap.objects.filter(game_league=gl, team=row.team).first()
            win_pick = next(
                (p for p in all_picks
                 if p.team_id == row.team.id
                 and p.pick_type in [PickType.WIN, PickType.HANDICAP]
                 and p.game_league_id == gl.id), None
            )
            lose_pick = next(
                (p for p in all_picks
                 if p.team_id == row.team.id
                 and p.pick_type == PickType.LOSE
                 and p.game_league_id == gl.id), None
            )
            # Can this team be picked by the current user?
            from season.services.draft import get_available_teams
            # Player can pick from any league they haven't completed yet
            # Find what pick types are still needed for this league
            my_league_picks = [p for p in my_picks if p.game_league_id == gl.id]
            my_pick_types = {p.pick_type for p in my_league_picks}

            avail_for_hcp = False
            if is_my_turn and draft.phase == "win_lose":
                # Can pick WIN if not yet picked win in this league
                can_pick_win = PickType.WIN not in my_pick_types
                # Can pick LOSE if not yet picked lose in this league
                can_pick_lose = PickType.LOSE not in my_pick_types
                avail_for_win = can_pick_win and get_available_teams(
                    draft, gl, PickType.WIN, player_game
                ).filter(id=row.team.id).exists()
                avail_for_lose = can_pick_lose and get_available_teams(
                    draft, gl, PickType.LOSE, player_game
                ).filter(id=row.team.id).exists()
                available = avail_for_win or avail_for_lose
            elif is_my_turn and draft.phase == "handicap":
                can_pick_hcp = PickType.HANDICAP not in my_pick_types
                avail_for_hcp = can_pick_hcp and get_available_teams(
                    draft, gl, PickType.HANDICAP, player_game
                ).filter(id=row.team.id).exists()
                available = avail_for_hcp
                avail_for_win = False
                avail_for_lose = False
            else:
                available = False
                avail_for_win = False
                avail_for_lose = False
            teams.append({
                "team": row.team,
                "position": row.position,
                "played": row.played,
                "handicap": hcp.points if hcp else None,
                "win_pick": win_pick,
                "lose_pick": lose_pick,
                "available": available,
                "avail_for_win": avail_for_win,
                "avail_for_lose": avail_for_lose,
                "avail_for_hcp": avail_for_hcp if draft.phase == "handicap" else False,
            })

        # Sort by handicap value (0 first, then ascending), then position
        teams.sort(key=lambda t: (
            t["handicap"] is None,
            t["handicap"] or 0,
        ))

        league_tables.append({
            "league": gl.league,
            "game_league": gl,
            "teams": teams,
        })

    # --- My picks summary ---
    my_summary = {}
    for lg in LEAGUE_ORDER:
        gl = game_leagues.get(lg)
        if not gl:
            continue
        my_summary[lg] = {
            "win": next((p for p in my_picks if p.game_league_id == gl.id and p.pick_type == PickType.WIN), None),
            "handicap": next((p for p in my_picks if p.game_league_id == gl.id and p.pick_type == PickType.HANDICAP), None),
            "lose": next((p for p in my_picks if p.game_league_id == gl.id and p.pick_type == PickType.LOSE), None),
        }

    # --- Count picks per category per league + tooltip detail ---
    pick_counts = {}
    for lg in LEAGUE_ORDER:
        gl = game_leagues.get(lg)
        if not gl:
            continue

        def picks_for(pt):
            return [p for p in all_picks if p.game_league_id == gl.id and p.pick_type == pt]

        def tooltip(picks):
            return ", ".join(
                f"{p.team.name} ({p.player_game.user.username})"
                for p in picks
            )

        win_picks_here = picks_for(PickType.WIN)
        hcp_picks_here = picks_for(PickType.HANDICAP)
        lose_picks_here = picks_for(PickType.LOSE)

        pick_counts[lg] = {
            "win": len(win_picks_here),
            "win_tooltip": tooltip(win_picks_here),
            "handicap": len(hcp_picks_here),
            "handicap_tooltip": tooltip(hcp_picks_here),
            "lose": len(lose_picks_here),
            "lose_tooltip": tooltip(lose_picks_here),
        }

    return render(request, "season/draft.html", {
        "game": game,
        "draft": draft,
        "draft_phase": draft.phase,
        "current_slot": current_slot,
        "is_my_turn": is_my_turn,
        "player_game": player_game,
        "draft_order": draft_order,
        "completed_slots": completed_slots,
        "league_tables": league_tables,
        "my_summary": my_summary,
        "pick_counts": pick_counts,
        "league_order": LEAGUE_ORDER,
        "PickType": PickType,
    })