"""MECH-18: the **Re-sighting**, shooting at a known enemy the tick it comes back
into sight.

A player who remembers an enemy (a fresh ``player_memory`` entry) and has it come
into line of sight during the tick's Advances fires at it on that tick, without
waiting for a ``tag_player`` roll, with the chance ``player_awareness`` in 100. Both
players of a trade get the rule, so the one who steps out is shot at as it shoots.

``sighting_attempts`` runs once a tick after the Advances, beside the Overwatch
collection, and its Shots go through the same ``resolve_shot``. A Re-sighting is
used up on its tick, fired or not, except that it waits while the enemy stays in
sight for a player still on shot cooldown, or one whose sprint made it miss the
sight (``pace.misses_sightings``). A Holding player is left to its Overwatch, which
fires anyway. Map rounds only: a map-less one has no line of sight.
"""

from __future__ import annotations

import random
from typing import Any, Collection

from . import field_of_view, pace, support_survival
from .combat import _get_los_targets
from .mechanics import choose_tag_target, cooldown_ticks, medic_passed_over

#: Off, nobody fires on a Re-sighting and no RNG is drawn.
REENGAGE: bool = True


def _remembers(player: Any, enemy: Any, tick: int) -> bool:
    """Whether *player*'s memory of *enemy* is fresh enough to expect it."""
    entry = player.player_memory.get(enemy.tag_id_key)
    if entry is None:
        return False
    table = support_survival.stale_table("ticks")
    return tick - entry["timestamp"] <= table.get(enemy.role, table["scout"])


def _can_fire(player: Any, tick: int, busy: Collection[int]) -> bool:
    return (
        id(player) not in busy
        and not player.is_holding
        and player.is_active_at(tick)
        and player.final_shots > 0
    )


def sighting_attempts(
    all_alive: list, tick: int, movement_ctx: Any, busy: Collection[int] = ()
) -> list[dict[str, Any]]:
    """The tag attempts of this tick's Re-sightings, in *all_alive*'s order.

    *busy* holds the ``id`` of every player who already used this tick (a Shot, a
    Resupply, a Lock, a capture...). Updates every player's ``enemies_in_sight``.
    One awareness roll per player with a target; no RNG without one.
    """
    if not REENGAGE or movement_ctx is None:
        return []
    attempts: list[dict[str, Any]] = []
    sight_data = movement_ctx.sight_data or {}
    for player in all_alive:
        seen_cells = sight_data.get(f"{player.cell_row},{player.cell_col}", ())
        in_sight = [
            enemy
            for enemy in all_alive
            if enemy.team_color != player.team_color
            and f"{enemy.cell_row},{enemy.cell_col}" in seen_cells
            and field_of_view.has_spotted(player, enemy, movement_ctx)
        ]
        before = player.enemies_in_sight
        player.enemies_in_sight = {enemy.tag_id_key for enemy in in_sight}
        back = [
            enemy
            for enemy in in_sight
            if enemy.tag_id_key not in before
            and _remembers(player, enemy, tick)
            and not medic_passed_over(player, in_sight, enemy, tick)
        ]
        if not back or not _can_fire(player, tick, busy):
            continue
        cooling = tick - player.last_shot_time < cooldown_ticks(player, tick)
        # A sprint this tick is what the next tick's sightings would miss.
        if cooling or pace.misses_sightings(player, tick + 1):
            player.enemies_in_sight -= {enemy.tag_id_key for enemy in back}
            continue
        target = choose_tag_target(
            player, back, tick, movement_ctx, los_filter=_get_los_targets
        )
        if target is not None and random.random() * 100 < player.player_awareness:
            attempts.append(
                {"attacker": player, "defender": target, "overwatch": False}
            )
    return attempts
