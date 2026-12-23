# IMPORT-07 (spec #641 D1): each Actual game log's Imported game, map and round.

import gzip

from django.db import migrations, models


def backfill(apps, schema_editor) -> None:
    """Fill the new fields of logs imported before, as ``import_tdf`` now does.

    Identities first, then keys in start order, so that ``join_game`` sees every
    earlier round. A kept file the parser now refuses keeps a blank map and no
    round, and is a game of its own.
    """
    from matches.imported_games import join_game, log_identity
    from matches.tdf_parser import TdfError, parse_tdf

    log_model = apps.get_model("matches", "ActualGameLog")
    logs = list(
        log_model.objects.select_related("game_round").order_by(
            "game_round__date_played", "pk"
        )
    )
    for log in logs:
        try:
            game = parse_tdf(gzip.decompress(bytes(log.content)))
        except TdfError:
            continue
        log.map_name, log.round_in_game = log_identity(game)
        log.save(update_fields=["map_name", "round_in_game"])
    for log in logs:
        join_game(log, model=log_model)


class Migration(migrations.Migration):

    dependencies = [
        ("matches", "0069_actual_game_log"),
    ]

    operations = [
        migrations.AddField(
            model_name="actualgamelog",
            name="game_key",
            field=models.CharField(db_index=True, default="", max_length=32),
        ),
        migrations.AddField(
            model_name="actualgamelog",
            name="map_name",
            field=models.CharField(blank=True, default="", max_length=100),
        ),
        migrations.AddField(
            model_name="actualgamelog",
            name="round_in_game",
            field=models.PositiveSmallIntegerField(blank=True, null=True),
        ),
        migrations.RunPython(backfill, migrations.RunPython.noop),
    ]
