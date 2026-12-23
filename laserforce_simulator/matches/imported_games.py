"""IMPORT-07: the Imported game each Actual game log belongs to (spec #641).

``log_identity`` reads a log's map and round number; ``join_game`` gives a stored
log its ``game_key``, shared by the rounds of one ``fps_sm5`` match. ``import_tdf``
calls it inside its transaction, and migration ``0070`` for logs imported before.
"""

from __future__ import annotations

import re
import uuid
from datetime import datetime, timedelta
from typing import Any, NamedTuple

from .models import ActualGameLog
from .sim_helpers.time_constants import TICK_SECONDS
from .tdf_parser import TdfGame

#: Round n+1 starts at most this long after round n's recorded end ...
JOIN_WINDOW = timedelta(minutes=5)
#: ... and no earlier than this before it: starts are whole seconds.
START_SLACK = timedelta(seconds=10)

_MAP_LENGTH = 100
#: ``fps_sm5``'s record 1 desc: ``Space Marines 5 (fps_sm5, <map>, round <n>)``,
#: with `` [debug]`` after it for a round that took a debug command.
_FPS_MISSION = re.compile(r"\(fps_sm5, (?P<map>.*), round (?P<round>\d{1,4})\)")


class LogIdentity(NamedTuple):
    map_name: str
    round_in_game: int | None


def log_identity(game: TdfGame) -> LogIdentity:
    """The map the log names and its round of the match.

    The map is the arena record's name; else an ``fps_sm5`` mission line's map;
    else blank. Only an ``fps_sm5`` log has a round. A real log's mission name is
    never read as a map.
    """
    arena = game.arena.name.strip() if game.arena else ""
    found = None if game.ids_are_stable else _FPS_MISSION.search(game.mission_name)
    if found is None:
        return LogIdentity(arena[:_MAP_LENGTH], None)
    map_name = arena or found["map"].strip()
    return LogIdentity(map_name[:_MAP_LENGTH], int(found["round"]))


def join_game(log: ActualGameLog, *, model: Any = ActualGameLog) -> None:
    """Set ``log.game_key``: a neighbouring round's game, or a new one.

    A neighbour is a log of the same Account and map whose round is one before
    or after this one, starting (or ended) within the join window. A game never
    holds two rounds of one number. When this round links two games, the later
    one's logs move into the earlier one. ``model`` is the migration's
    historical ``ActualGameLog``; logs with no key yet are not neighbours.
    """
    before, after = _neighbours(log, model)
    key = before or after or uuid.uuid4().hex
    if before and after and before != after and _can_merge(model, before, after):
        model.objects.filter(game_key=after).update(game_key=before)
    log.game_key = key
    log.save(update_fields=["game_key"])


def _span(log: Any) -> tuple[datetime, datetime]:
    start = log.game_round.date_played
    return start, start + timedelta(seconds=log.duration_ticks * TICK_SECONDS)


def _follows(end: datetime, start: datetime) -> bool:
    """True when a round starting at ``start`` can follow one ending at ``end``."""
    return end - START_SLACK <= start <= end + JOIN_WINDOW


def _neighbours(log: Any, model: Any) -> tuple[str | None, str | None]:
    """The game keys of the fitting round before and round after, if any."""
    n = log.round_in_game
    if n is None or not log.map_name:
        return None, None
    start, end = _span(log)
    candidates = (
        model.objects.filter(
            game_round__manager_id=log.game_round.manager_id,
            game_round__match__isnull=True,
            map_name=log.map_name,
            round_in_game__in=(n - 1, n + 1),
        )
        .exclude(pk=log.pk)
        .exclude(game_key="")
        .select_related("game_round")
        .order_by("game_round__date_played", "pk")
    )
    before = after = None
    for other in candidates:
        other_start, other_end = _span(other)
        if other.round_in_game == n - 1:
            fits = before is None and _follows(other_end, start)
        else:
            fits = after is None and _follows(end, other_start)
        if not fits or _holds_round(model, other.game_key, n, log.pk):
            continue
        if other.round_in_game == n - 1:
            before = other.game_key
        else:
            after = other.game_key
    return before, after


def _holds_round(model: Any, key: str, n: int, exclude_pk: int) -> bool:
    return (
        model.objects.filter(game_key=key, round_in_game=n)
        .exclude(pk=exclude_pk)
        .exists()
    )


def _can_merge(model: Any, first: str, second: str) -> bool:
    """True when the two games share no round number."""
    rounds = model.objects.filter(game_key__in=(first, second)).values_list(
        "round_in_game", flat=True
    )
    numbered = [n for n in rounds if n is not None]
    return len(numbered) == len(set(numbered))
