from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from .forms import NewGameForm
from .models import HorseGame
from .services import BadSave, OldSave, race_data, save_game


@login_required
def game_list(request):
    games = request.user.horse_games.defer("state")
    meetings = race_data()["meetings"]
    rows = [
        {
            "game": game,
            "course": meetings[game.meeting - 1],
            "people": [s["name"] for s in game.stables if s["human"]],
        }
        for game in games
    ]
    return render(request, "game_horse/list.html", {"rows": rows})


@login_required
def new_game(request):
    form = NewGameForm(request.POST or None, initial={
        "game_name": f"Game {request.user.horse_games.count() + 1}",
    })
    if request.method == "POST" and form.is_valid():
        game = HorseGame.objects.create(
            owner=request.user, name=form.cleaned_data["game_name"], stables=form.stables(),
        )
        return redirect("horse_play", game.pk)
    return render(request, "game_horse/new.html", {"form": form})


@login_required
def play(request, game_id):
    game = get_object_or_404(HorseGame, pk=game_id, owner=request.user)
    return render(request, "game_horse/play.html", {
        "game": game,
        "saved": {
            "stables": game.stables, "state": game.state,
            "revision": game.revision, "data": race_data(),
        },
    })


@login_required
@require_POST
def save(request, game_id):
    game = get_object_or_404(HorseGame.objects.defer("state"), pk=game_id, owner=request.user)
    try:
        return JsonResponse({"revision": save_game(game, request.body)})
    except OldSave:
        return JsonResponse({"error": "old"}, status=409)
    except BadSave as error:
        return JsonResponse({"error": str(error)}, status=400)


@login_required
@require_POST
def delete(request, game_id):
    get_object_or_404(HorseGame.objects.defer("state"), pk=game_id, owner=request.user).delete()
    return redirect("horse_games")
