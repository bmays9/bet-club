from django.contrib import admin

from .models import HorseGame, HorseSeasonResult


@admin.register(HorseGame)
class HorseGameAdmin(admin.ModelAdmin):
    list_display = ("name", "owner", "season", "meeting", "updated_at")
    # The saved state is long and easy to break by hand
    exclude = ("state",)
    readonly_fields = ("revision",)


@admin.register(HorseSeasonResult)
class HorseSeasonResultAdmin(admin.ModelAdmin):
    list_display = ("game", "season", "stable", "wins", "profit")
