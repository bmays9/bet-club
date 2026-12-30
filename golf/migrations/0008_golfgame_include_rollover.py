from django.db import migrations, models


class Migration(migrations.Migration):
    """
    Games that already exist were created when the rollover pot always applied,
    so they keep it (True). Games created from now on start without it (False).
    """

    dependencies = [
        ("golf", "0007_event_year_and_leaderboard_check"),
    ]

    operations = [
        migrations.AddField(
            model_name="golfgame",
            name="include_rollover",
            field=models.BooleanField(default=True, db_default=True),
        ),
        migrations.AlterField(
            model_name="golfgame",
            name="include_rollover",
            field=models.BooleanField(default=False, db_default=False),
        ),
    ]
