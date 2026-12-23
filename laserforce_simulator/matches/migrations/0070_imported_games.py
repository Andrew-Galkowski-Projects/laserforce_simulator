# IMPORT-07 (spec #641 D1): each Actual game log's Imported game, map and round.
#
# The backfill keeps its own frozen copy of ``matches.imported_games``' rule (as of
# this migration), so a later change to the live code cannot change what it does.
# Only the ``.tdf`` parser is shared. ``test_imported_games`` pins that it groups
# logs as ``import_tdf`` does when they arrive in start order.

import gzip
import re
import uuid
from datetime import timedelta

from django.db import migrations, models

_TICK_SECONDS = 0.5
_JOIN_WINDOW = timedelta(minutes=5)
_START_SLACK = timedelta(seconds=10)
_MAP_LENGTH = 100
_FPS_MISSION = re.compile(r"\(fps_sm5, (?P<map>.*), round (?P<round>\d{1,4})\)")


def _identity(game) -> tuple[str, int | None]:
    arena = game.arena.name.strip() if game.arena else ""
    found = None if game.ids_are_stable else _FPS_MISSION.search(game.mission_name)
    if found is None:
        return arena[:_MAP_LENGTH], None
    return (arena or found["map"].strip())[:_MAP_LENGTH], int(found["round"])


def _span(log):
    start = log.game_round.date_played
    return start, start + timedelta(seconds=log.duration_ticks * _TICK_SECONDS)


def _follows(end, start) -> bool:
    return end - _START_SLACK <= start <= end + _JOIN_WINDOW


def _game_before(log_model, log) -> str | None:
    """The game of the fitting keyed round before ``log``, if any.

    The backfill keys logs in start order, so a round after this one has no key
    yet: unlike ``join_game``, only the round before can join, and no two games
    ever need merging.
    """
    n = log.round_in_game
    if n is None or not log.map_name:
        return None
    start, _ = _span(log)
    candidates = (
        log_model.objects.filter(
            game_round__manager_id=log.game_round.manager_id,
            game_round__match__isnull=True,
            map_name=log.map_name,
            round_in_game=n - 1,
        )
        .exclude(pk=log.pk)
        .exclude(game_key="")
        .select_related("game_round")
        .order_by("game_round__date_played", "pk")
    )
    for other in candidates:
        if not _follows(_span(other)[1], start):
            continue
        holds = (
            log_model.objects.filter(game_key=other.game_key, round_in_game=n)
            .exclude(pk=log.pk)
            .exists()
        )
        if not holds:
            return other.game_key
    return None


def _join_game(log_model, log) -> None:
    log.game_key = _game_before(log_model, log) or uuid.uuid4().hex
    log.save(update_fields=["game_key"])


def backfill(apps, schema_editor) -> None:
    """Fill the new fields of logs imported before, as ``import_tdf`` now does.

    Identities first, then keys in start order, so that each join sees every
    earlier round. A kept file the parser now refuses keeps a blank map and no
    round, and is a game of its own.
    """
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
        log.map_name, log.round_in_game = _identity(game)
        log.save(update_fields=["map_name", "round_in_game"])
    for log in logs:
        _join_game(log_model, log)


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
