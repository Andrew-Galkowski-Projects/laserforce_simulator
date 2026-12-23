"""IMPORT-03: an Imported round's **Position tracks** on its Arena map (spec #633).

The recorded positions are read from the kept file on each request (ADR-0051), so
nothing here is stored, and a map loaded after the import is found.
"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Iterable, Mapping
from typing import NamedTuple

from core.fps_maps import arena_map_for_key, world_to_map
from core.models import ArenaMap

from .models import ActualGameLog
from .tdf_parser import MS_PER_TICK, TdfArena, TdfPosition

#: A longer move than this in one tick is a jump, not a run: 20 m/s, the speed
#: ``fps_sm5`` itself calls a teleport (``teleport_speed_mps``).
MAX_MOVE_M = 10.0
#: A coordinate or heading past this is damage (the file is untrusted input).
_MAX_NUMBER = 1e6

NO_POSITIONS = "No map: this game log has no player positions."
NO_ARENA = "No map: this game log does not name its map."

#: Samples with no tick missing and no jump between them.
Run = list[TdfPosition]


class TrackMap(NamedTuple):
    """The Arena map a game was played on, and each player's track on it."""

    arena_map: ArenaMap
    zone_size: int
    #: Player id -> runs of ``[tick, x_px, y_px, yaw]``.
    tracks: dict[int, list[list[list[int]]]]


def _tick(sample: TdfPosition) -> int:
    return sample.ms // MS_PER_TICK


def _is_usable(sample: TdfPosition) -> bool:
    """Whether every number can be drawn; a NaN fails the comparison too."""
    return all(abs(v) <= _MAX_NUMBER for v in (sample.x, sample.z, sample.yaw))


def _continues(last: TdfPosition, sample: TdfPosition) -> bool:
    """Whether the player moved from ``last`` to ``sample`` without a gap or jump."""
    moved = math.hypot(sample.x - last.x, sample.z - last.z)
    return _tick(sample) == _tick(last) + 1 and moved <= MAX_MOVE_M


def position_runs(positions: Iterable[TdfPosition]) -> dict[str, list[Run]]:
    """Each entity's usable samples in time order, one a tick, split into runs."""
    runs: dict[str, list[Run]] = defaultdict(list)
    for sample in sorted(filter(_is_usable, positions), key=lambda p: p.ms):
        own = runs[sample.entity]
        if own and _tick(sample) == _tick(own[-1][-1]):
            continue
        if own and _continues(own[-1][-1], sample):
            own[-1].append(sample)
        else:
            own.append([sample])
    return dict(runs)


def _placed(run: Run, world_grid: Mapping[str, float]) -> list[list[int]]:
    """A run as ``[tick, x_px, y_px, yaw]`` on the map's image."""
    placed = []
    for sample in run:
        point = world_to_map(world_grid, sample.x, sample.z)
        placed.append([_tick(sample), point.x_px, point.y_px, round(sample.yaw)])
    return placed


def track_occupancy(
    tracks: Mapping[int, list[list[list[int]]]], zone_size: int
) -> dict[str, dict[str, int]]:
    """IMPORT-05: each player's **Cell occupancy** from their track (spec #636).

    Every sample is one tick in the Cell its pixel falls in; a gap or a jump
    adds nothing. Shaped like ``GameRound.cell_occupancy_json``: player id ->
    ``"r,c"`` -> ticks, with no entry for a player who has no samples.
    """
    occupancy: dict[str, dict[str, int]] = {}
    for pid, runs in tracks.items():
        cells: dict[str, int] = defaultdict(int)
        for run in runs:
            for _t, x_px, y_px, _yaw in run:
                cells[f"{y_px // zone_size},{x_px // zone_size}"] += 1
        if cells:
            occupancy[str(pid)] = dict(cells)
    return occupancy


def _loaded_map(arena: TdfArena) -> ArenaMap | None:
    """The game's map, when it is loaded and has its World grid."""
    arena_map = arena_map_for_key(arena.map_key)
    return arena_map if arena_map is not None and arena_map.world_grid else None


def track_map(log: ActualGameLog) -> TrackMap | str:
    """The log's players on its map, or the notice that says why there is none."""
    game = log.read_game()
    player_runs = {
        log.entity_players[entity]: runs
        for entity, runs in position_runs(game.positions).items()
        if entity in log.entity_players
    }
    if not player_runs:
        return NO_POSITIONS
    if game.arena is None:
        return NO_ARENA
    arena_map = _loaded_map(game.arena)
    if arena_map is None:
        name, key = game.arena.name, game.arena.map_key
        return f'No map: "{name}" ({key}) is not loaded in this app.'
    grid = arena_map.world_grid
    tracks = {
        pid: [_placed(run, grid) for run in runs] for pid, runs in player_runs.items()
    }
    return TrackMap(arena_map, grid["cell_px"], tracks)
