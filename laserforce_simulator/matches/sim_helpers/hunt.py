"""CAL-10: the Hunt, a team finishing off the last enemies.

When a team has ``HUNT_LEFT`` players or fewer left, the other team's Commander,
Heavy and Scouts stop taking their usual places and go looking for them. They share
what they saw: a hunter heads for the newest sighting any living teammate remembers,
then sweeps the floor around it, and with no sighting it sweeps the whole arena.

Reads memories, never an enemy's true cell, except to notice that a remembered cell
in sight is empty. Pure, Django-free; map rounds only.
"""

from __future__ import annotations

import random
from typing import Any, Optional

from .follow_rule import Cell, chased_tag_ids

#: The Hunt is on while the enemy team has this many players left, or fewer. 0: off.
HUNT_LEFT: int = 2
#: Supports stay behind the front.
HUNT_ROLES: tuple[str, ...] = ("commander", "heavy", "scout")
#: A shared sighting counts for this long, by the clock.
HUNT_SIGHTING_TICKS: int = 60
#: The sweep around a sighting whose cell turned out empty.
HUNT_SWEEP_FEET: float = 40.0


def hunting(player: Any, all_alive: list) -> bool:
    """Whether *player* is on the Hunt: a hunter with Shots, against a team down to
    ``HUNT_LEFT`` players. No RNG."""
    if player.role not in HUNT_ROLES or player.final_shots <= 0:
        return False
    left = sum(
        p.team_color != player.team_color and p.final_lives > 0 for p in all_alive
    )
    return 0 < left <= HUNT_LEFT


def newest_sighting(
    player: Any, all_alive: list, tick: float
) -> Optional[tuple[str, Cell, float]]:
    """``(tag id, cell, tick)`` of the newest sighting of a living enemy that any
    living player of *player*'s team remembers, at most ``HUNT_SIGHTING_TICKS`` old;
    ties by tag id. Leaves out the enemies *player* Chased (the Follow rule)."""
    chased = chased_tag_ids(player, all_alive, tick)
    prey = [
        p.tag_id_key
        for p in all_alive
        if p.team_color != player.team_color
        and p.final_lives > 0
        and p.tag_id_key not in chased
    ]
    seen = [
        (-entry["timestamp"], tag, (int(entry["cell"][0]), int(entry["cell"][1])))
        for mate in all_alive
        if mate.team_color == player.team_color and mate.final_lives > 0
        for tag in prey
        if (entry := mate.player_memory.get(tag)) is not None
        and entry.get("cell") is not None
        and tick - entry.get("timestamp", 0) <= HUNT_SIGHTING_TICKS
    ]
    if not seen:
        return None
    when, tag, cell = min(seen)
    return tag, cell, -when


def _sweep_cell(
    player: Any, around: Optional[Cell], movement_ctx: Any
) -> Optional[Cell]:
    """The cell *player* sweeps to: the one it has until it gets there, else a new
    one at random, within ``HUNT_SWEEP_FEET`` of walking from *around* when given."""
    here = (player.cell_row, player.cell_col)
    if player.hunt_cell is not None and player.hunt_cell != here:
        return player.hunt_cell
    start = movement_ctx.on_main_floor(around if around is not None else here)
    if start is None:
        return None
    limit = None if around is None else movement_ctx.squares(HUNT_SWEEP_FEET)
    cells = sorted(movement_ctx.walk_distances(start, limit))
    player.hunt_cell = random.choice(cells) if cells else None
    return player.hunt_cell


def hunt_goal(
    player: Any, all_alive: list, movement_ctx: Any, tick: float
) -> Optional[Cell]:
    """Where *player* goes on the Hunt, or None when it is not on one."""
    if not hunting(player, all_alive):
        player.hunt_cell = None
        return None
    here = (player.cell_row, player.cell_col)
    sighting = newest_sighting(player, all_alive, tick)
    if sighting is None:
        return _sweep_cell(player, None, movement_ctx)
    tag, cell, when = sighting
    enemy = next(p for p in all_alive if p.tag_id_key == tag)
    if movement_ctx.can_see(here, cell):
        if not movement_ctx.can_see(here, (enemy.cell_row, enemy.cell_col)):
            player.hunt_empty = when
    if player.hunt_empty >= when:
        return _sweep_cell(player, cell, movement_ctx)
    player.hunt_cell = None
    return cell
