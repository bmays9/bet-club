from django.db import models
from django.contrib.auth.models import User
from django.utils import timezone
from groups.models import UserGroup
from django.urls import reverse


class News(models.Model):
    """
    Something that happened in a group's games, shown on the home page.
    Written only by news.py, which has the wording of every message.
    """
    class Game(models.TextChoices):
        SCORES = "scores", "Score Predict"
        LMS = "lms", "Last Man Standing"
        SEASON = "season", "Season"
        FANTASY = "fantasy", "Fantasy"
        GOLF = "golf", "Golf"
        GROUP = "group", "Group"

    group = models.ForeignKey(UserGroup, on_delete=models.CASCADE, related_name="news")
    game = models.CharField(max_length=10, choices=Game.choices)
    # Who it is about. They see text_self, if there is one, instead of text.
    actor = models.ForeignKey(
        User, on_delete=models.CASCADE, null=True, blank=True, related_name="+"
    )
    # The only person who sees it. Empty for the whole group.
    receiver = models.ForeignKey(
        User, on_delete=models.CASCADE, null=True, blank=True, related_name="+"
    )
    text = models.TextField()
    text_self = models.TextField(blank=True, default="")
    link = models.CharField(max_length=200, blank=True, default="")
    # For news that must appear once, however many times its job runs
    key = models.CharField(max_length=120, unique=True, null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        verbose_name_plural = "news"
        ordering = ["-created_at", "-id"]
        indexes = [models.Index(fields=["group", "-created_at"], name="news_group_newest")]

    def __str__(self):
        return f"{self.group.name}: {self.text[:60]}"

    @property
    def icon(self):
        """The name of its picture in ui/icon.html."""
        return {"scores": "ball", "fantasy": "ball", "lms": "man", "golf": "flag"}.get(
            self.game, "cup")


class NewsState(models.Model):
    """What was last reported, such as who leads a game, so a change shows up."""
    key = models.CharField(max_length=120, unique=True)
    value = models.CharField(max_length=255)

    def __str__(self):
        return f"{self.key} = {self.value}"


class DismissedReminder(models.Model):
    """A reminder a player has said no to, or already dealt with."""
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="+")
    key = models.CharField(max_length=120)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = [("user", "key")]

    def __str__(self):
        return f"{self.user.username}: {self.key}"


# ---------------------------------------------
# The old messages. Nothing writes or shows these any more; they are kept so
# that no live data is dropped.
# ---------------------------------------------

class PlayerMessage(models.Model):
    group = models.ForeignKey(UserGroup, on_delete=models.CASCADE, null=True, blank=True)
    receiver = models.ForeignKey(User, on_delete=models.CASCADE, null=True, blank=True)
    actor = models.ForeignKey("auth.User", on_delete=models.CASCADE, related_name="messages_created", null=True, blank=True)
    code = models.CharField(max_length=20)
    audience = models.CharField(   # key field
        max_length=10,
        choices=[("Group", "Group"), ("User", "User")],
        default="Group"
    )
    message = models.TextField()
    link = models.CharField(max_length=200, blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def get_link(self):
        """Convert the stored link string into a real URL"""
        if not self.link:
            return None

        parts = self.link.split(":")
        viewname = parts[0]
        args = parts[1:]  # optional extra parts like IDs
        return reverse(viewname, args=args)

    def __str__(self):
        if self.audience == "User":
            return f"{self.id} | {self.code} → {self.receiver} (personal)"
        return f"{self.id} | {self.code} → {self.group} (group)"


class MessageTemplate(models.Model):
    code = models.CharField(max_length=20, unique=True)
    inputs = models.CharField(max_length=200, blank=True)  # comma-separated list of required inputs
    audience = models.CharField(max_length=20, choices=[("User", "User"), ("Group", "Group")])
    template_group = models.TextField()  # "{User} has entered {league} LMS game"
    template_self = models.TextField(blank=True, null=True)  # "You have entered {league} LMS game"
    game_link = models.CharField(max_length=200, blank=True, null=True)

    def __str__(self):
        return f"{self.code}"
