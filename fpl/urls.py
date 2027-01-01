# fpl/urls.py
from django.urls import path
from . import views

urlpatterns = [
    path("", views.fantasy, name="fantasy"),
    path("setup/<int:group_id>/", views.setup, name="fpl_setup"),
    path("setup/<int:group_id>/<slug:kind>/", views.choose_league, name="fpl_choose_league"),
    path("league/<int:league_id>/teams/", views.save_teams, name="fpl_save_teams"),
    path("league/<int:league_id>/refresh/", views.refresh_league, name="fpl_refresh"),
]
