from django.contrib import admin

from .models import FplLeague, FplTeam


class FplTeamInline(admin.TabularInline):
    model = FplTeam
    extra = 0
    can_delete = False
    fields = ("name", "manager", "entry_id", "user")
    readonly_fields = ("name", "manager", "entry_id")


@admin.register(FplLeague)
class FplLeagueAdmin(admin.ModelAdmin):
    list_display = ("name", "kind", "group", "stake", "event", "updated_at")
    list_filter = ("kind", "group")
    inlines = [FplTeamInline]
