"""MapContext: typed wrapper around the movement_ctx god-object dict.

Replaces the 11-key dict returned by ``_build_movement_ctx`` with a class
that exposes domain-level accessor methods.  All callers that formerly used
``movement_ctx.get("sight_data")`` etc. should prefer the methods below.

Backward-compatibility helpers:
    ``MapContext.from_dict(d)`` — construct from the legacy dict.
    ``MapContext.to_dict()`` — serialize back to the legacy dict format.
"""

from __future__ import annotations

import math
from bisect import bisect_left
from dataclasses import dataclass
from typing import Any

try:
    import numpy as np
except ImportError:  # LIVE-03: the browser plays without it, to load 5 MB less
    np = None  # type: ignore[assignment]

#: MOVE-08: the square of hand-built contexts and ``from_dict`` (30 px at
#: ``core.models.DEFAULT_FEET_PER_PIXEL`` = 1/6 ft a pixel). Syracuse's real
#: square is 1 ft (20 px at 0.05, from its fixture), not this.
DEFAULT_FEET_PER_SQUARE: float = 5.0

# Neutral base_types in priority order for capture/reset checks
_NEUTRAL_BASE_TYPES = ("neutral_1", "neutral_2", "neutral_3", "neutral_4")


def comms_reach(zone: list | None) -> float:
    """The communication range on *zone*'s grid: half its diagonal, in squares
    (``inf`` with no grid). Shared by ``round_loop._broadcast_communication`` and
    ``combat._support_link`` (CAL-04d)."""
    return math.hypot(len(zone), len(zone[0])) / 2 if zone else math.inf


def zone_from_cell(row: int, col: int, spawn_cells: dict | None) -> int:
    """Return zone index (0=red, 1=neutral, 2=blue) via proximity to base cells.

    Nearest base type determines the zone. Neutral bases take precedence
    over team bases when equidistant or closer. Returns ``1`` (neutral)
    when ``spawn_cells`` is ``None``/empty or either team base is missing.
    Lives here, Django-free, so ``board_flip`` can use it (MECH-25);
    ``map_loader`` re-exports it.
    """
    if not spawn_cells:
        return 1
    red_base = spawn_cells.get("red")
    blue_base = spawn_cells.get("blue")
    if red_base is None or blue_base is None:
        return 1
    dist_red = abs(row - red_base[0]) + abs(col - red_base[1])
    dist_blue = abs(row - blue_base[0]) + abs(col - blue_base[1])
    neutral_bases = [
        spawn_cells[f"neutral_{i}"]
        for i in range(1, 5)
        if f"neutral_{i}" in spawn_cells
    ]
    dist_neutral = min(
        (abs(row - nb[0]) + abs(col - nb[1]) for nb in neutral_bases),
        default=float("inf"),
    )
    if dist_neutral < dist_red and dist_neutral < dist_blue:
        return 1  # nearest to a neutral base
    if dist_red < dist_blue:
        return 0  # red zone
    if dist_blue < dist_red:
        return 2  # blue zone
    return 1  # equidistant = neutral


def _main_floor(
    adj: dict[tuple[int, int], list[tuple[int, int]]],
) -> set[tuple[int, int]]:
    """The largest 4-connected area of passable cells (empty when ``adj`` is)."""
    best: set[tuple[int, int]] = set()
    seen: set[tuple[int, int]] = set()
    for start in adj:
        if start in seen:
            continue
        area = {start}
        stack = [start]
        while stack:
            for nxt in adj[stack.pop()]:
                if nxt not in area:
                    area.add(nxt)
                    stack.append(nxt)
        seen |= area
        if len(area) > len(best):
            best = area
    return best


@dataclass
class MapContext:
    """All precomputed map data needed during one simulation round.

    Attributes mirror the keys of the legacy movement_ctx dict:

    adj              — 4-connected passable-cell adjacency graph.
    spawn_cells      — {"red": (r,c), "blue": (r,c), ...} base cell map.
    zone_data        — 2-D list of int cell values (None when no map).
    sight_data       — {"r,c": frozenset(["r,c", ...])} normal LOS lookup.
    base_sight_data  — {"base_type": frozenset(["r,c", ...])} base-range lookup.
    cell_los_counts  — {"r,c": int} pre-computed per-cell LOS count.
    high_los_cells   — [(r,c), ...] top-25% cells by LOS count (Scout goal).
    strong_spots     — [(r,c), ...] Heavy defensive position cells.
    wall_meta        — {"r,c": {"facing": str, "height": float}} wall metadata.
    team_spawn_pools — {"red": [(r,c), ...], "blue": [(r,c), ...]} spawn pools.
    elevation_grid   — 2-D list of float cell elevations, or None.
    """

    adj: dict[tuple[int, int], list[tuple[int, int]]]
    spawn_cells: dict[str, tuple[int, int]]
    zone_data: list[list[int]] | None
    sight_data: dict[str, frozenset[str]] | None
    base_sight_data: dict[str, frozenset[str]]
    cell_los_counts: dict[str, int]
    high_los_cells: list[tuple[int, int]]
    strong_spots: list[tuple[int, int]]
    wall_meta: dict[str, Any]
    team_spawn_pools: dict[str, list[tuple[int, int]]]
    elevation_grid: list[list[float]] | None = None
    #: MOVE-08: real-world feet a square covers (``zone_size x
    #: ArenaMap.feet_per_pixel``); 5.0, Syracuse's, for hand-built contexts.
    feet_per_square: float = DEFAULT_FEET_PER_SQUARE
    #: CAL-18: the arena's site; blank when it has none.
    site: str = ""

    def squares(self, feet: float) -> int:
        """MOVE-08: *feet* in this map's squares, rounded, at least 1."""
        return max(1, round(feet / self.feet_per_square))

    # ------------------------------------------------------------------
    # Domain-level accessors
    # ------------------------------------------------------------------

    def can_see(self, from_cell: tuple[int, int], to_cell: tuple[int, int]) -> bool:
        """Return True if *to_cell* is in the normal LOS set of *from_cell*.

        Both cells are (row, col) tuples.  Returns False when ``sight_data``
        is absent or *from_cell* has no registered sight lines.
        """
        if self.sight_data is None:
            return False
        from_key = f"{from_cell[0]},{from_cell[1]}"
        to_key = f"{to_cell[0]},{to_cell[1]}"
        return to_key in self.sight_data.get(from_key, frozenset())

    def cells_visible_from(self, cell: tuple[int, int]) -> list[tuple[int, int]]:
        """Return the cells in *cell*'s normal LOS set, sorted (a ``frozenset``'s
        order is PYTHONHASHSEED-randomised, so sort for serial == parallel).

        Empty when ``sight_data`` is absent or *cell* has no registered sight lines.
        """
        if self.sight_data is None:
            return []
        keys = self.sight_data.get(f"{cell[0]},{cell[1]}", frozenset())
        cells = []
        for key in keys:
            r, c = key.split(",")
            cells.append((int(r), int(c)))
        return sorted(cells)

    def open_side(self, cell: tuple[int, int]) -> int:
        """MECH-27: the direction *cell* sees the most floor in, in whole degrees (0 is
        right, 90 is down). Kept per cell."""
        sides = self.__dict__.setdefault("_open_sides", {})
        if cell not in sides:
            seen = self.cells_visible_from(cell)
            down = sum(r - cell[0] for r, _ in seen)
            right = sum(c - cell[1] for _, c in seen)
            sides[cell] = round(math.degrees(math.atan2(down, right))) % 360
        return sides[cell]

    def elevation_at(self, r: int, c: int) -> float:
        """Return the elevation of cell (r, c), defaulting to 0.0.

        Returns 0.0 when ``elevation_grid`` is None or (r, c) is out of bounds.
        """
        if self.elevation_grid is None:
            return 0.0
        rows = len(self.elevation_grid)
        if rows == 0:
            return 0.0
        cols = len(self.elevation_grid[0])
        if 0 <= r < rows and 0 <= c < cols:
            return float(self.elevation_grid[r][c])
        return 0.0

    def base_in_range(self, cell: tuple[int, int]) -> int | None:
        """Return the base_id (15=neutral, 14/13=opposing) visible from *cell*, or None.

        Checks neutral bases first, then opposing base.  Returns None when
        ``base_sight_data`` is empty or the cell has no base in range.

        Note: this method does NOT check player-state flags
        (``neutral_base_destroyed``, ``opposing_base_destroyed``, or
        ``team_color``).  Use ``_get_base_interaction`` in combat.py for the
        full player-aware check.
        """
        if not self.base_sight_data:
            return None
        cell_key = f"{cell[0]},{cell[1]}"
        for neutral_type in _NEUTRAL_BASE_TYPES:
            if cell_key in self.base_sight_data.get(neutral_type, frozenset()):
                return 15
        for opp_type in ("red", "blue"):
            if cell_key in self.base_sight_data.get(opp_type, frozenset()):
                return 14  # caller must map to 13 for blue attackers
        return None

    def get_adjacency(self) -> dict[tuple[int, int], list[tuple[int, int]]]:
        """Return the 4-connected passable-cell adjacency graph."""
        return self.adj

    def get_spawn_cells(self) -> dict[str, tuple[int, int]]:
        """Return the spawn/base cell dict keyed by team color / base type."""
        return self.spawn_cells

    def get_zone_data(self) -> list[list[int]] | None:
        """Return the 2-D zone grid, or None when no map is active."""
        return self.zone_data

    def get_wall_meta(self) -> dict[str, Any]:
        """Return the wall metadata dict (may be empty)."""
        return self.wall_meta

    def get_los_count(self, cell: tuple[int, int]) -> int:
        """Return the number of cells that can see *cell* (pre-computed LOS count)."""
        return self.cell_los_counts.get(f"{cell[0]},{cell[1]}", 0)

    def walk_distances(
        self, start: tuple[int, int], limit: int | None = None
    ) -> dict[tuple[int, int], int]:
        """Walking distance in squares from *start* to every cell reachable
        over the 4-connected movement adjacency (within *limit* squares when
        given). Shared by the Downed option and the goal draw."""
        distances = {start: 0}
        frontier = [start]
        step = 0
        while frontier and (limit is None or step < limit):
            step += 1
            nxt = []
            for cell in frontier:
                for neighbour in self.adj.get(cell, ()):
                    if neighbour not in distances:
                        distances[neighbour] = step
                        nxt.append(neighbour)
            frontier = nxt
        return distances

    def cell_index(self) -> dict[tuple[int, int], int]:
        """Each floor cell's position in a ``walk_row``."""
        index = self.__dict__.get("_cell_index")
        if index is None:
            index = self.__dict__["_cell_index"] = {
                c: i for i, c in enumerate(self.adj)
            }
        return index

    def walk_row(self, start: tuple[int, int]) -> np.ndarray | list[int]:
        """``walk_distances(start)`` as an array (a list without numpy) over ``cell_index``; -1 is
        unreachable. Kept per start, because the goal draw asks for the same cells
        again and again. Read-only."""
        rows = self.__dict__.setdefault("_walk_rows", {})
        row = rows.get(start)
        if row is None:
            index = self.cell_index()
            if np is None:
                steps_to = self.walk_distances(start)
                rows[start] = [steps_to.get(cell, -1) for cell in index]
                return rows[start]
            small = len(index) <= np.iinfo(np.int16).max
            row = np.full(len(index), -1, dtype=np.int16 if small else np.int32)
            for cell, steps in self.walk_distances(start).items():
                row[index[cell]] = steps
            row.flags.writeable = False
            rows[start] = row
        return row

    def __getstate__(self) -> dict[str, Any]:
        """Leave the per-map caches out of a pickle, so a worker's copy stays small."""
        return {k: v for k, v in self.__dict__.items() if not k.startswith("_")}

    def on_main_floor(self, cell: tuple[int, int]) -> tuple[int, int] | None:
        """*cell* when it is on the main floor, else the main-floor cell nearest it
        (Manhattan, then row, then column), as ``reachable_spawn_pools`` picks. None
        with no floor. Kept per cell: a search draw asks every few ticks."""
        anchors = self.__dict__.setdefault("_main_floor_anchors", {})
        if cell not in anchors:
            floor = _main_floor(self.adj)
            anchors[cell] = (
                cell
                if cell in floor
                else min(
                    floor,
                    key=lambda c: (abs(c[0] - cell[0]) + abs(c[1] - cell[1]), c),
                    default=None,
                )
            )
        return anchors[cell]

    def los_rank(self, cell: tuple[int, int]) -> float:
        """MOVE-08: *cell*'s sight-line rank on the map, 0.0 .. 1.0.

        The share of the other cells whose LOS count is lower than this
        cell's (0 = most hidden, 1 = most open). The sorted counts and each
        cell's rank are worked out once per map and cached on the context.
        """
        ranks = self.__dict__.setdefault("_los_ranks", {})
        rank = ranks.get(cell)
        if rank is None:
            rank = ranks[cell] = self._los_rank(cell)
        return rank

    def _los_rank(self, cell: tuple[int, int]) -> float:
        ranked = self.__dict__.get("_los_sorted")
        if ranked is None:
            ranked = sorted(self.cell_los_counts.values())
            self.__dict__["_los_sorted"] = ranked
        if len(ranked) < 2:
            return 0.0
        lower = bisect_left(ranked, self.get_los_count(cell))
        return lower / (len(ranked) - 1)

    def get_high_los_cells(self) -> list[tuple[int, int]]:
        """Return the top-25%-LOS cells (Scout sniping positions)."""
        return self.high_los_cells

    def get_strong_spots(self) -> list[tuple[int, int]]:
        """Return the Heavy defensive position cells."""
        return self.strong_spots

    def get_team_spawn_pools(self) -> dict[str, list[tuple[int, int]]]:
        """Return the per-team spawn-point pools."""
        return self.team_spawn_pools

    # ------------------------------------------------------------------
    # Backward-compatibility bridges
    # ------------------------------------------------------------------

    @classmethod
    def from_dict(cls, d: dict) -> "MapContext":
        """Construct a ``MapContext`` from the legacy 11-key movement_ctx dict."""
        return cls(
            adj=d.get("adj", {}),
            spawn_cells=d.get("spawn_cells", {}),
            zone_data=d.get("zone_data"),
            sight_data=d.get("sight_data"),
            base_sight_data=d.get("base_sight_data", {}),
            cell_los_counts=d.get("cell_los_counts", {}),
            high_los_cells=d.get("high_los_cells", []),
            strong_spots=d.get("strong_spots", []),
            wall_meta=d.get("wall_meta", {}),
            team_spawn_pools=d.get("team_spawn_pools", {}),
            elevation_grid=d.get("elevation_grid"),
            feet_per_square=d.get("feet_per_square", DEFAULT_FEET_PER_SQUARE),
        )

    def to_dict(self) -> dict:
        """Serialize back to the legacy 11-key movement_ctx dict format."""
        return {
            "adj": self.adj,
            "spawn_cells": self.spawn_cells,
            "zone_data": self.zone_data,
            "sight_data": self.sight_data,
            "base_sight_data": self.base_sight_data,
            "cell_los_counts": self.cell_los_counts,
            "high_los_cells": self.high_los_cells,
            "strong_spots": self.strong_spots,
            "wall_meta": self.wall_meta,
            "team_spawn_pools": self.team_spawn_pools,
            "elevation_grid": self.elevation_grid,
            "feet_per_square": self.feet_per_square,
        }

    # ------------------------------------------------------------------
    # Legacy dict-style access (transitional — callers not yet migrated)
    # ------------------------------------------------------------------

    def get(self, key: str, default: Any = None) -> Any:
        """Dict-style ``.get()`` shim for callers not yet migrated to methods.

        Supports all 11 legacy keys.  Prefer the typed accessor methods above.
        """
        return self.to_dict().get(key, default)

    def __getitem__(self, key: str) -> Any:
        """Dict-style ``[]`` access shim for callers not yet migrated to methods."""
        d = self.to_dict()
        if key not in d:
            raise KeyError(key)
        return d[key]

    def __contains__(self, key: object) -> bool:
        """Dict-style ``in`` check — returns True for any of the 11 legacy key names."""
        return key in self.to_dict()
