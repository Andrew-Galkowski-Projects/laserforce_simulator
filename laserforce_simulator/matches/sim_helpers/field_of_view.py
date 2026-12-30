"""MECH-27: the **Field of view**, where a player looks and which enemies it notices.

Every player on a map has a **heading** and a sight cone ``CONE_DEGREES`` wide.

- **Heading** (``turn``, once a tick after the Advances): the enemy it shot at, or was
  hit by, in the last ``FACE_TICKS``; else the way it walked; standing still, the enemy
  it remembers best, or the most open side of its cell.
- **Spotting** (``spot``, once a tick before planning): of the enemies in line of sight
  a player notices the ones in its cone, the ones within ``CLOSE_FEET``, and any other
  by a glance (``glance_chance``). A spotted enemy stays spotted while it is in sight.
  Only a spotted enemy enters ``player_memory`` or can be picked as a target.
- **Trading** (``trade_attempts`` and ``reaction_share``): an enemy that stays in the
  cone is shot at, sooner the longer it stands there (MECH-22), and an attacker nobody
  saw coming gets fewer Reaction shots back.

Line of sight itself is unchanged, and teammates are always noticed. A player with no
heading (a map-less round, a person's slot) sees all round. Angles are whole degrees on
the map's image: 0 is right (columns up), 90 is down (rows up). Pure, Django-free.
"""

from __future__ import annotations

import math
import random
from functools import lru_cache
from typing import Any, Collection

from . import skill, support_survival
from .mechanics import choose_tag_target, cooldown_ticks

#: Off, everybody sees all round, nobody turns, and no RNG is drawn.
FIELD_OF_VIEW: bool = True

#: The cone's full width. The owner asked for 75 to 110.
CONE_DEGREES: int = 110
#: This close, an enemy is noticed on every side.
CLOSE_FEET: float = 3.0
#: The chance a tick, at player_awareness 100, to notice an enemy outside the cone.
GLANCE_CHANCE: float = 0.3
#: How long a player keeps facing the enemy it shot at or was hit by.
FACE_TICKS: int = 3

#: ``heading_trail``, for the Playback map, leaves out smaller turns than this.
TRAIL_STEP: int = 15

#: The chance a tick to shoot at an enemy in the cone, by how many ticks in a row it has
#: been there; the last one holds from then on.
TRADE_RAMP: tuple[float, ...] = (0.1, 0.3, 0.5)

#: The share of its Reaction chance a player keeps against an attacker it had not
#: spotted: after a Hit (the pack tells it), and after a Miss.
UNSEEN_HIT_REACTION: float = 0.5
UNSEEN_MISS_REACTION: float = 0.25


@lru_cache(maxsize=None)
def bearing(rows: int, cols: int) -> int:
    """The direction of a cell *rows* down and *cols* right, 0 to 359 degrees."""
    return round(math.degrees(math.atan2(rows, cols))) % 360


def _apart(one: int, other: int) -> int:
    """How far two headings are apart, 0 to 180 degrees."""
    off = abs(one - other) % 360
    return min(off, 360 - off)


def _bearing_to(player: Any, cell: tuple[int, int]) -> int:
    return bearing(cell[0] - player.cell_row, cell[1] - player.cell_col)


def _heading(player: Any) -> int | None:
    """*player*'s heading, or None when it sees all round: switched off, no heading
    yet, or a person's slot, whose own screen decides what they see."""
    if not FIELD_OF_VIEW or getattr(player, "is_live", False):
        return None
    return getattr(player, "heading", None)


def in_cone(player: Any, cell: tuple[int, int], movement_ctx: Any) -> bool:
    """Whether *cell* is inside *player*'s cone, or too close to miss. Says nothing
    about walls: the caller checks line of sight."""
    heading = _heading(player)
    if heading is None:
        return True
    rows, cols = cell[0] - player.cell_row, cell[1] - player.cell_col
    if math.hypot(rows, cols) * movement_ctx.feet_per_square <= CLOSE_FEET:
        return True
    return _apart(bearing(rows, cols), heading) * 2 <= CONE_DEGREES


def has_spotted(player: Any, enemy: Any, movement_ctx: Any) -> bool:
    """Whether *player* knows *enemy*, in its line of sight, is there right now."""
    if _heading(player) is None:
        return True
    return enemy.tag_id_key in player.spotted or in_cone(
        player, (enemy.cell_row, enemy.cell_col), movement_ctx
    )


def glance_chance(player: Any) -> float:
    """The chance a tick that *player* notices an enemy outside its cone."""
    return GLANCE_CHANCE * player.player_awareness / 100.0


def spot(player: Any, in_sight: list, movement_ctx: Any) -> list:
    """The players of *in_sight* (all in line of sight) that *player* notices, in the
    same order; sets ``player.spotted``. One roll per unnoticed enemy outside the cone.
    """
    if _heading(player) is None:
        return in_sight
    noticed = [
        p
        for p in in_sight
        if p.team_color == player.team_color
        or has_spotted(player, p, movement_ctx)
        or random.random() < glance_chance(player)
    ]
    player.spotted = {
        p.tag_id_key for p in noticed if p.team_color != player.team_color
    }
    return noticed


def spotted_only(player: Any, enemies: list, movement_ctx: Any) -> list:
    """The *enemies* (all in line of sight) that *player* may shoot at."""
    if movement_ctx is None:
        return enemies
    return [e for e in enemies if has_spotted(player, e, movement_ctx)]


def _record_turn(player: Any, tick: float) -> None:
    """Keep a clear turn for the Playback map, the last one of each tick."""
    trail = player.heading_trail
    if trail and _apart(trail[-1][1], player.heading) < TRAIL_STEP:
        return
    if trail and trail[-1][0] == int(tick):
        trail.pop()
    trail.append((int(tick), player.heading))


def face(player: Any, enemy: Any, tick: float) -> None:
    """Turn *player* to *enemy*, whose Shot it felt or whom it shot at."""
    if _heading(player) is None or enemy.cell_row is None:
        return
    player.heading = _bearing_to(player, (enemy.cell_row, enemy.cell_col))
    player.facing_until = tick + FACE_TICKS
    _record_turn(player, tick)
    player.spotted.add(enemy.tag_id_key)


def _known_enemy_cell(player: Any, tick: float) -> tuple[int, int] | None:
    """The cell of the enemy *player* remembers best: the newest sighting that is not
    stale, then the nearest."""
    table = support_survival.stale_table("ticks")
    known = []
    for tag, entry in player.player_memory.items():
        cell = entry.get("cell")
        age = tick - entry.get("timestamp", 0)
        if tag.startswith(player.team_color) or cell is None:
            continue
        if age <= table.get(entry.get("role"), table["scout"]):
            steps = abs(cell[0] - player.cell_row) + abs(cell[1] - player.cell_col)
            if steps:
                known.append((age, steps, tag, (int(cell[0]), int(cell[1]))))
    return min(known)[3] if known else None


def turn(player: Any, tick: float, movement_ctx: Any) -> None:
    """Set *player*'s heading once its Advance of *tick* is done. No RNG."""
    if not FIELD_OF_VIEW or player.is_live or player.cell_row is None:
        return
    here = (player.cell_row, player.cell_col)
    before, player.looked_from = player.looked_from, here
    if player.heading is not None and tick < player.facing_until:
        pass
    elif before is not None and before != here:
        player.heading = bearing(here[0] - before[0], here[1] - before[1])
    else:
        known = _known_enemy_cell(player, tick)
        player.heading = (
            _bearing_to(player, known)
            if known is not None
            else movement_ctx.open_side(here)
        )
    _record_turn(player, tick)


def reaction_share(defender: Any, attacker: Any, hit: bool, movement_ctx: Any) -> float:
    """The share of its Reaction chance *defender* keeps against *attacker*'s Shot."""
    if movement_ctx is None or has_spotted(defender, attacker, movement_ctx):
        return 1.0
    return UNSEEN_HIT_REACTION if hit else UNSEEN_MISS_REACTION


def _trade_chance(player: Any, ticks: int) -> float:
    chance = TRADE_RAMP[min(ticks, len(TRADE_RAMP)) - 1]
    if player.role in support_survival.SUPPORT_ROLES:
        chance *= support_survival.IDLE_TRADE_RATE
    return chance * (1.0 - skill.hesitation_chance(player))


def trade_attempts(
    all_alive: list,
    tick: int,
    movement_ctx: Any,
    los_filter: Any,
    busy: Collection[int] = (),
) -> list[dict[str, Any]]:
    """The Shots at enemies standing in a player's cone, in *all_alive*'s order.

    *busy* holds the ``id`` of every player who already used this tick. One roll per
    player with an enemy in its cone and its gun ready.
    """
    if not FIELD_OF_VIEW or movement_ctx is None:
        return []
    attempts: list[dict[str, Any]] = []
    for player in all_alive:
        if _heading(player) is None:
            continue
        enemies = [
            p
            for p in all_alive
            if p.team_color != player.team_color
            and p.is_active_at(tick)
            and in_cone(player, (p.cell_row, p.cell_col), movement_ctx)
        ]
        seen = los_filter(player, enemies, movement_ctx) if enemies else []
        player.in_view_ticks = {
            p.tag_id_key: player.in_view_ticks.get(p.tag_id_key, 0) + 1 for p in seen
        }
        if (
            not seen
            or id(player) in busy
            or player.is_holding
            or player.is_hiding
            or not player.is_active_at(tick)
            or player.final_shots <= 0
            or tick - player.last_shot_time < cooldown_ticks(player, tick)
        ):
            continue
        target = choose_tag_target(
            player, seen, tick, movement_ctx, los_filter=lambda _p, rows, _c: rows
        )
        if target is not None and random.random() < _trade_chance(
            player, player.in_view_ticks[target.tag_id_key]
        ):
            attempts.append(
                {"attacker": player, "defender": target, "overwatch": False}
            )
    return attempts
