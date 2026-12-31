from django.urls import path

from . import views

urlpatterns = [
    path("", views.game_list, name="horse_games"),
    path("new/", views.new_game, name="horse_new"),
    path("<int:game_id>/", views.play, name="horse_play"),
    path("<int:game_id>/save/", views.save, name="horse_save"),
    path("<int:game_id>/delete/", views.delete, name="horse_delete"),
]
