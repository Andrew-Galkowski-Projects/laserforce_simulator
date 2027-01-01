"""MECH-13: what a player knows about its teammates.

On a map a player decides by what it sees now, then by the newest of what it
remembers (``player_memory``) and what the teammate said (a **Status call**,
``teammates``), and never by where the teammate really is. Whether a teammate is
Eliminated is known to all.

It also forgets a teammate's remembered cell it can see is empty (``forget_empty``).
Pure, Django-free, no RNG.
"""

from __future__ import annotations

from typing import Any, Optional

from .follow_rule import Cell
from .map_context import comms_reach
from .time_constants import RESPAWN_TICKS

#: Off, players read where every teammate is and how it is doing, as before MECH-13.
KNOWN_ONLY: bool = True
#: Off, a player goes on believing in a teammate's remembered cell it sees is empty.
FORGET_EMPTY: bool = True


def cell_of(player: Any) -> Optional[Cell]:
    """*player*'s true cell, or None without a map."""
    if player.cell_row is None:
        return None
    return (player.cell_row, player.cell_col)


def sighting(seen: Any, tick: float) -> dict[str, Any]:
    """The ``player_memory`` entry for *seen* as it is at *tick*."""
    if not seen.is_taggable_at(tick):
        status = "downed"
    elif not seen.is_active_at(tick):
        status = "reset_window"
    else:
        status = "active"
    return {
        "cell": cell_of(seen),
        "timestamp": tick,
        "role": seen.role,
        "status": status,
        "zone": seen.current_zone,
    }


def sees(player: Any, mate: Any, movement_ctx: Any) -> bool:
    """Whether *mate* is in *player*'s line of sight. Always without the rule, or
    where there is no map (or no sight lines on it) to be out of sight on."""
    if not KNOWN_ONLY or movement_ctx is None or not movement_ctx.sight_data:
        return True
    here, there = cell_of(player), cell_of(mate)
    return here is None or there is None or movement_ctx.can_see(here, there)


def in_touch(player: Any, mate: Any, movement_ctx: Any) -> bool:
    """Whether *player* and *mate* can hear each other."""
    if not KNOWN_ONLY or movement_ctx is None:
        return True
    here, there = cell_of(player), cell_of(mate)
    if here is None or there is None:
        return True
    dr, dc = here[0] - there[0], here[1] - there[1]
    reach = comms_reach(movement_ctx.get_zone_data())
    return dr * dr + dc * dc <= reach * reach


def mate_cell(player: Any, mate: Any, movement_ctx: Any) -> Optional[Cell]:
    """Where *player* thinks *mate* is: where it sees it, else the newest cell it
    remembers or heard, however old, else None."""
    if sees(player, mate, movement_ctx):
        return cell_of(mate)
    known = []
    entry = player.player_memory.get(mate.tag_id_key)
    if entry is not None and entry.get("cell") is not None:
        cell = entry["cell"]
        known.append((entry["timestamp"], (int(cell[0]), int(cell[1]))))
    call = player.status_calls.get(mate.tag_id_key)
    if call is not None and (entry is None or call.tick > entry["timestamp"]):
        known.append((call.tick, call.cell))
    return max(known)[1] if known else None


def seems_active(player: Any, mate: Any, movement_ctx: Any, tick: float) -> bool:
    """Whether *player* thinks *mate* is Active: as it sees, else not while a Down it
    saw or heard of could still be on."""
    if sees(player, mate, movement_ctx):
        return mate.is_active_at(tick)
    return not remembers_down(player, mate, tick)


def remembers_down(player: Any, mate: Any, tick: float) -> bool:
    """Whether the last *player* saw or heard of *mate* is a Down that could still be
    on."""
    entry = player.player_memory.get(mate.tag_id_key)
    call = player.status_calls.get(mate.tag_id_key)
    when, down = max(
        (
            (entry["timestamp"], entry.get("status", "active") != "active")
            if entry is not None
            else (-1, False)
        ),
        (call.tick, call.down) if call is not None else (-1, False),
    )
    return down and tick - when < RESPAWN_TICKS


def forget_empty(player: Any, in_sight: list, visible: Any) -> None:
    """*player* drops a teammate's remembered cell that it sees (*visible*, ``"row,col"``
    keys) with that teammate no longer on it. *in_sight* is who stands in its line of
    sight. The rest of the entry stays. An enemy's stays whole until it is stale: one
    who just left a cell is still about, and a player who forgets it steps out."""
    if not (KNOWN_ONLY and FORGET_EMPTY):
        return
    there = {p.tag_id_key: cell_of(p) for p in in_sight}
    for tag, entry in player.player_memory.items():
        cell = entry.get("cell")
        if cell is None or not tag.startswith(player.team_color):
            continue
        if f"{cell[0]},{cell[1]}" in visible and there.get(tag) != tuple(cell):
            player.player_memory[tag] = {**entry, "cell": None}
