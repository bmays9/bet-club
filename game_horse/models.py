from django.contrib.auth.models import User
from django.db import models


class HorseGame(models.Model):
    """One saved horse racing game. The whole game is in `state`, as the page saves it."""

    owner = models.ForeignKey(User, on_delete=models.CASCADE, related_name="horse_games")
    name = models.CharField(max_length=40)
    # [{"name": "Hartley Down", "human": false, "silks": ["#1f4fa3", "#ffd23f", "hoops"]}, ...],
    # set when the game is made. The first games have no silks and use the ones in art.js.
    stables = models.JSONField()
    # Empty until the page has been opened for the first time
    state = models.JSONField(null=True, blank=True)
    # Goes up by one at every save, so an old tab can't overwrite newer progress
    revision = models.PositiveIntegerField(default=0)
    season = models.PositiveIntegerField(default=1)
    meeting = models.PositiveSmallIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at"]

    def __str__(self):
        return f"{self.name} ({self.owner})"


class HorseSeasonResult(models.Model):
    """How one stable did in one finished season of a game."""

    game = models.ForeignKey(HorseGame, on_delete=models.CASCADE, related_name="results")
    season = models.PositiveIntegerField()
    stable = models.CharField(max_length=20)
    wins = models.PositiveIntegerField(default=0)
    prizes = models.BigIntegerField(default=0)
    fees = models.BigIntegerField(default=0)
    betting = models.BigIntegerField(default=0)
    profit = models.BigIntegerField(default=0)

    class Meta:
        ordering = ["-season", "-profit"]
        constraints = [
            models.UniqueConstraint(
                fields=["game", "season", "stable"], name="one_horse_result_per_season"
            )
        ]

    def __str__(self):
        return f"{self.game.name} season {self.season}: {self.stable}"
