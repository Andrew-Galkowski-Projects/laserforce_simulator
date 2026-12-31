"""MECH-09: the **Re-tag**, going after a Downed enemy to Tag it again in its
Reset window.

A player who saw an enemy go Down (its memory of the enemy is newer than the Down)
does two things, both on map rounds only:

- **The goal** (``retag_goal``, a step of ``pathfinding.choose_goal_cell``). A
  Commander, Heavy or Scout keeps the remembered cell in its sights, or walks to a
  cell that sees it when it can be there before the enemy is Active again. It gives
  up when it sees the cell empty, and after ``MAX_RESETS`` Reset Downs in a row.
  CAL-11: each player goes for a given Down with ``GOAL_CHANCE``, one roll a Down.
- **The Shot** (``retag_attempts``, beside ``sighting.sighting_attempts``). The tick
  the enemy is Taggable it fires, with the chance ``player_awareness`` in 100: one
  roll a Down, waiting for the shot cooldown. Any Role, and a Holding player whose
  Overwatch did not fire.

The Same-target rule (``mechanics.same_target_barred``) and the Follow rule
(``may_tag``) bar both. Most real Reset Tags are therefore a teammate's, not the first tagger's.
"""

from __future__ import annotations

import random
from typing import Any, Collection

from . import field_of_view
from .follow_rule import may_tag
from .mechanics import cooldown_ticks, medic_passed_over, same_target_barred
from .time_constants import RESPAWN_TICKS, TICK_SECONDS

#: Off, nobody goes for a Re-tag and no RNG is drawn.
RETAG: bool = True

#: Reset Downs in a row on one enemy before a player stops waiting for the next.
MAX_RESETS: int = 1

#: CAL-11: the chance that a player who could go for a Re-tag does, decided once a
#: Down. With everybody going, whole teams stood guard over one Reset player, and
#: skirmishes ended more one-sided than in the real logs.
GOAL_CHANCE: float = 0.5

#: The Roles that leave what they were doing for it; the supports only shoot.
GOAL_ROLES: frozenset[str] = frozenset({"commander", "heavy", "scout"})


def _saw_down(player: Any, enemy: Any) -> bool:
    """Whether *player*'s memory of *enemy* dates from the current Down."""
    entry = player.player_memory.get(enemy.tag_id_key)
    return (
        entry is not None
        and enemy.last_downed_time is not None
        and entry["timestamp"] >= enemy.last_downed_time
    )


def _open_to(player: Any, enemy: Any, tick: int) -> bool:
    """Whether *enemy* is a Downed enemy *player* knows of and may Tag again."""
    return (
        enemy.team_color != player.team_color
        and enemy.final_lives > 0
        and not enemy.is_active_at(tick)
        and _saw_down(player, enemy)
        and not same_target_barred(player, enemy, tick)
        and may_tag(player, enemy, tick)
    )


def _busy_with_others(
    player: Any, all_alive: list, target: Any, tick: int, here: Any, movement_ctx: Any
) -> bool:
    """CAL-09: whether *target* is a Medic *player* leaves for an Active enemy."""
    if target.role != "medic":
        return False
    in_sight = [
        p for p in all_alive if movement_ctx.can_see(here, (p.cell_row, p.cell_col))
    ]
    return medic_passed_over(player, in_sight, target, tick)


def retag_attempts(
    all_alive: list, tick: int, movement_ctx: Any, busy: Collection[int] = ()
) -> list[dict[str, Any]]:
    """The tag attempts of this tick's Re-tags, in *all_alive*'s order.

    *busy* holds the ``id`` of every player who already used this tick. One
    awareness roll per player with a target; no RNG without one.
    """
    if not RETAG or movement_ctx is None:
        return []
    windows = [
        enemy
        for enemy in all_alive
        if enemy.is_taggable_at(tick) and not enemy.is_active_at(tick)
    ]
    attempts: list[dict[str, Any]] = []
    for player in all_alive if windows else ():
        if (
            id(player) in busy
            or not player.is_active_at(tick)
            or player.final_shots <= 0
            or tick - player.last_shot_time < cooldown_ticks(player, tick)
        ):
            continue
        here = (player.cell_row, player.cell_col)
        target = next(
            (
                enemy
                for enemy in windows
                if player.retag_rolls.get(enemy.tag_id_key) != enemy.last_downed_time
                and _open_to(player, enemy, tick)
                and movement_ctx.can_see(here, (enemy.cell_row, enemy.cell_col))
                and field_of_view.has_spotted(player, enemy, movement_ctx)
            ),
            None,
        )
        if target is None or _busy_with_others(
            player, all_alive, target, tick, here, movement_ctx
        ):
            continue
        player.retag_rolls[target.tag_id_key] = target.last_downed_time
        if random.random() * 100 < player.player_awareness:
            attempts.append(
                {"attacker": player, "defender": target, "overwatch": False}
            )
    return attempts


def _goes(player: Any, enemy: Any) -> bool:
    """Whether *player* makes this Down of *enemy* its goal: one roll a Down."""
    down, goes = player.retag_goes.get(enemy.tag_id_key, (None, False))
    if down != enemy.last_downed_time:
        goes = random.random() < GOAL_CHANCE
        player.retag_goes[enemy.tag_id_key] = (enemy.last_downed_time, goes)
    return goes


def retag_goal(
    player: Any, all_alive: list, movement_ctx: Any, tick: int
) -> tuple[int, int] | None:
    """Where *player* goes to Tag a Downed enemy again, or None.

    Its own cell when it already sees the remembered one. The nearest remembered
    enemy comes first. Reads the remembered cell, never the true one, except to
    notice that a cell in sight is empty.
    """
    if (
        not RETAG
        or player.role not in GOAL_ROLES
        or not player.is_active_at(tick)
        or player.final_shots <= 0
    ):
        return None
    here = (player.cell_row, player.cell_col)
    known = []
    for enemy in all_alive:
        if enemy.down_chain_count > MAX_RESETS or not _open_to(player, enemy, tick):
            continue
        cell = tuple(player.player_memory[enemy.tag_id_key]["cell"])
        sees_cell = movement_ctx.can_see(here, cell)
        if sees_cell and not movement_ctx.can_see(
            here, (enemy.cell_row, enemy.cell_col)
        ):
            continue
        if not _goes(player, enemy):
            continue
        steps = abs(cell[0] - here[0]) + abs(cell[1] - here[1])
        known.append((not sees_cell, steps, enemy.tag_id_key, cell, enemy))
    if not known:
        return None
    unseen, _, _, cell, enemy = min(known, key=lambda row: row[:3])
    if not unseen:
        return here
    from .pathfinding import feet_per_second  # it imports this module

    seconds = (enemy.last_downed_time + RESPAWN_TICKS - 1 - tick) * TICK_SECONDS
    reach = int(feet_per_second(player) * seconds / movement_ctx.feet_per_square)
    walk = movement_ctx.walk_distances(here, limit=max(0, reach))
    near = [c for c in movement_ctx.cells_visible_from(cell) if c in walk]
    if not near:
        return None
    return min(near, key=lambda c: (walk[c], c))
