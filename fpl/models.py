# fpl/models.py
from decimal import Decimal

from django.conf import settings
from django.db import models
from django.utils import timezone

from groups.models import UserGroup


class FplLeague(models.Model):
    """
    A group's Fantasy Premier League mini league. Main and draft are separate
    games on separate sites, so their ids have nothing to do with each other.
    """

    class Kind(models.TextChoices):
        MAIN = "main", "Main"
        DRAFT = "draft", "Draft"

    group = models.ForeignKey(UserGroup, on_delete=models.CASCADE, related_name="fpl_leagues")
    kind = models.CharField(max_length=5, choices=Kind.choices)
    fpl_id = models.PositiveIntegerField()
    name = models.CharField(max_length=100)
    # What each losing player pays the winner when the season ends
    stake = models.DecimalField(max_digits=8, decimal_places=2, default=Decimal("0.00"))
    start_event = models.PositiveSmallIntegerField(default=1)
    # When the league was made on FPL. FPL uses its ids again each season, so
    # this tells last season's league from a new one with the same id.
    fpl_created = models.CharField(max_length=40)
    # The group shows the league of each kind that was chosen last
    chosen_at = models.DateTimeField(default=timezone.now)

    # Where the season has got to, which decides when to fetch again
    event = models.PositiveSmallIntegerField(null=True, blank=True)
    event_finished = models.BooleanField(default=False)
    next_deadline = models.DateTimeField(null=True, blank=True)
    season_over = models.BooleanField(default=False)  # the table is final
    replaced = models.BooleanField(default=False)  # a new season has its id
    settled_at = models.DateTimeField(null=True, blank=True)  # winner paid
    checked_at = models.DateTimeField(null=True, blank=True)  # last try
    updated_at = models.DateTimeField(null=True, blank=True)  # last success

    class Meta:
        unique_together = [("group", "kind", "fpl_id", "fpl_created")]

    def __str__(self):
        return f"{self.name} ({self.get_kind_display()}, {self.group.name})"


class FplTeam(models.Model):
    """A team in a mini league. Only teams matched to a user are in the money."""

    league = models.ForeignKey(FplLeague, on_delete=models.CASCADE, related_name="teams")
    entry_id = models.PositiveIntegerField()
    name = models.CharField(max_length=100)
    manager = models.CharField(max_length=150)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name="fpl_teams",
    )
    rank = models.PositiveIntegerField(default=0)
    last_rank = models.PositiveIntegerField(default=0)
    total = models.IntegerField(default=0)

    class Meta:
        unique_together = [("league", "entry_id")]
        ordering = ["rank", "id"]

    def __str__(self):
        return f"{self.name} ({self.manager})"


class FplScore(models.Model):
    """A team's points in one gameweek, after any points spent on transfers."""

    team = models.ForeignKey(FplTeam, on_delete=models.CASCADE, related_name="scores")
    event = models.PositiveSmallIntegerField()
    points = models.IntegerField()

    class Meta:
        unique_together = [("team", "event")]
        ordering = ["event"]


class FplTransfer(models.Model):
    team = models.ForeignKey(FplTeam, on_delete=models.CASCADE, related_name="transfers")
    event = models.PositiveSmallIntegerField()
    made_at = models.DateTimeField()
    player_in = models.CharField(max_length=60)
    player_out = models.CharField(max_length=60)

    class Meta:
        unique_together = [("team", "made_at", "player_in", "player_out")]
        ordering = ["-made_at", "-id"]
