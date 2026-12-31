"""MOVE-06+07: scored positioning goals (spec #540).

Positioning goals (Scout high-sight cells, a healthy Heavy's strong spots,
the Medic / Ammo cells the Heavy can see, the enemy-base default) are a
scored draw instead of "the nearest best cell", so teammates spread out.

**Formula** (tunable; also written out in docs/agents/matches/sim-helpers.md):

    score = VALUE_WEIGHT x value
            - DISTANCE_WEIGHT x (walk_ft / 100)
            - CROWDING_WEIGHT x crowding

``value`` (0..1) comes from the caller's role rule; ``walk_ft`` is the
walking distance in feet; ``crowding`` is the number of teammates whose cell
or committed goal is within ``CROWD_RADIUS_FEET`` (Chebyshev) of the cell.
The ``TOP_K`` best are drawn with weights ``exp((score - best) / T)``,
``T = T_MIN + T_SPAN x (1 - positioning / 100)``: one ``random.random()``.

Pure, Django-free; map-less rounds never reach it.
"""

from __future__ import annotations

import random
from math import exp
from typing import TYPE_CHECKING, Callable, Optional

try:
    import numpy as np
except ImportError:  # LIVE-03: the browser plays without it, to load 5 MB less
    np = None  # type: ignore[assignment]

from . import knowledge

if TYPE_CHECKING:
    from .map_context import MapContext

# ── Formula constants (MOVE-06 decisions 3, 4, 8) ────────────────────────
VALUE_WEIGHT: float = 1.0
#: Score lost per 100 ft of walking.
DISTANCE_WEIGHT: float = 0.5
#: Score lost per teammate on or heading to a cell within the radius.
CROWDING_WEIGHT: float = 0.5
CROWD_RADIUS_FEET: float = 15.0
TOP_K: int = 8
#: The enemy-base default: floor cells within this walk of the base cell.
BASE_RADIUS_FEET: float = 15.0
T_MIN: float = 0.05
T_SPAN: float = 0.45

Cell = tuple[int, int]


def temperature(player) -> float:
    """The draw's sharpness: low for high positioning (picks near the best)."""
    return T_MIN + T_SPAN * (1 - getattr(player, "positioning", 50) / 100)


def _teammate_marks(
    player, all_alive: list, tick: Optional[float], movement_ctx: MapContext
) -> list[list[Cell]]:
    """Per teammate, the cells that crowd: where the player thinks they are, and,
    while it sees them or they are in touch, their committed goal until it expires at
    ``tick`` (MECH-13). A teammate counts once."""
    marks = []
    for mate in all_alive:
        if mate is player or mate.team_color != player.team_color:
            continue
        cells = []
        cell = knowledge.mate_cell(player, mate, movement_ctx)
        if cell is not None:
            cells.append(cell)
        committed = (
            getattr(mate, "_committed_goal", None)
            if knowledge.in_touch(player, mate, movement_ctx)
            else None
        )
        if committed is not None and (tick is None or tick < committed[2]):
            cells.append(committed[0])
        if cells:
            marks.append(cells)
    return marks


def _score_without_numpy(
    player,
    candidates: list[Cell],
    value_of: Callable[[Cell], float],
    all_alive: list,
    movement_ctx: MapContext,
    tick: Optional[float],
) -> list[tuple[float, Cell]]:
    """``score_candidates`` cell by cell: the same doubles, in the same order."""
    row, col = start = (player.cell_row, player.cell_col)
    index = steps = None
    if start in movement_ctx.get_adjacency():
        index = movement_ctx.cell_index()
        steps = movement_ctx.walk_row(start)
    radius = movement_ctx.squares(CROWD_RADIUS_FEET)
    marks = _teammate_marks(player, all_alive, tick, movement_ctx)
    feet = float(movement_ctx.feet_per_square)
    scored = []
    for cell in dict.fromkeys(candidates):
        r, c = cell
        if index is None or steps is None:
            walk = abs(r - row) + abs(c - col)
        else:
            at = index.get(cell)
            if at is None or steps[at] < 0:
                continue
            walk = steps[at]
        crowding = 0
        for cells in marks:
            for mr, mc in cells:
                if abs(r - mr) <= radius and abs(c - mc) <= radius:
                    crowding += 1
                    break
        score = (
            VALUE_WEIGHT * value_of(cell)
            - DISTANCE_WEIGHT * (walk * feet / 100)
            - CROWDING_WEIGHT * crowding
        )
        scored.append((score, cell))
    scored.sort(key=lambda pair: (-pair[0], pair[1]))
    return scored


def score_candidates(
    player,
    candidates: list[Cell],
    value_of: Callable[[Cell], float],
    all_alive: list,
    movement_ctx: MapContext,
    tick: Optional[float] = None,
) -> list[tuple[float, Cell]]:
    """``(score, cell)`` for every reachable candidate, best first (ties by
    row, col). ``tick`` drops teammates' expired commitments from crowding."""
    if player.cell_row is None:
        return []
    if np is None:
        return _score_without_numpy(
            player, candidates, value_of, all_alive, movement_ctx, tick
        )
    start = (player.cell_row, player.cell_col)
    cells = list(dict.fromkeys(candidates))
    if start in movement_ctx.get_adjacency():
        index = movement_ctx.cell_index()
        cells = [c for c in cells if c in index]
        walk = movement_ctx.walk_row(start)[[index[c] for c in cells]]
        reachable = walk >= 0
        cells = [c for c, ok in zip(cells, reachable) if ok]
        walk = walk[reachable]
    else:
        # No movement graph at the player's cell (hand-built contexts):
        # straight-line squares, so a candidate is never dropped for it.
        walk = np.array([abs(c[0] - start[0]) + abs(c[1] - start[1]) for c in cells])
    if not cells:
        return []
    coords = np.array(cells, dtype=np.int64)
    radius = movement_ctx.squares(CROWD_RADIUS_FEET)
    crowding = np.zeros(len(cells), dtype=np.int64)
    for marks in _teammate_marks(player, all_alive, tick, movement_ctx):
        near = np.zeros(len(cells), dtype=bool)
        for mark in marks:
            near |= np.abs(coords - mark).max(axis=1) <= radius
        crowding += near
    values = np.array([value_of(c) for c in cells], dtype=np.float64)
    walk_ft = walk * float(movement_ctx.feet_per_square)
    scores = (
        VALUE_WEIGHT * values
        - DISTANCE_WEIGHT * (walk_ft / 100)
        - CROWDING_WEIGHT * crowding
    )
    order = np.lexsort((coords[:, 1], coords[:, 0], -scores))
    ranked = scores.tolist()
    return [(ranked[i], cells[i]) for i in order.tolist()]


def draw_goal(
    player,
    candidates: list[Cell],
    value_of: Callable[[Cell], float],
    all_alive: list,
    movement_ctx: MapContext,
    tick: Optional[float] = None,
) -> Optional[Cell]:
    """Draw one of the ``TOP_K`` best candidates; None when none is reachable."""
    scored = score_candidates(
        player, candidates, value_of, all_alive, movement_ctx, tick
    )
    top = scored[:TOP_K]
    if not top:
        return None
    t = temperature(player)
    best = top[0][0]
    weights = [exp((score - best) / t) for score, _ in top]
    draw = random.random() * sum(weights)
    for weight, (_, cell) in zip(weights, top):
        if draw < weight:
            return cell
        draw -= weight
    return top[-1][1]


def enemy_base_cells(enemy_color: str, movement_ctx: MapContext) -> list[Cell]:
    """Floor cells within ``BASE_RADIUS_FEET`` walk of the enemy base cell, or of the
    main-floor cell nearest it: a base can sit in a wall or open on a cut-off pocket."""
    base = movement_ctx.get_spawn_cells().get(enemy_color)
    anchor = None if base is None else movement_ctx.on_main_floor(base)
    if anchor is None:
        return []
    radius = movement_ctx.squares(BASE_RADIUS_FEET)
    distances = movement_ctx.walk_distances(anchor, radius)
    return sorted(c for c, d in distances.items() if d <= radius)
