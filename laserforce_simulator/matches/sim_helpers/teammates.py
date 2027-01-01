"""MECH-14: teammates look after each other.

A player low on lives or shots says so (a **Status call**), and a Commander says when
it is Down. Teammates in range remember the call for ``CALL_TICKS`` and act on it:

- **Cover** (``cover_weights``, ``cover_goal``). They shoot first at an enemy who has a
  teammate low on lives in its sights, and a Heavy or Scout nearby goes to a cell that
  sees the teammate.
- **The Ammo** (``needs``, ``heavy_for_free``) walks to whom it sees or heard is
  short of shots, and Resupplies the Heavy whenever its Commander is Down, without
  waiting for the Medic.

Map rounds only. RNG is drawn by a player with something to say, by a Heavy or Scout
who hears a call nearby, and by the draw of a Cover cell. Pure, Django-free.
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from typing import Any, Optional, Sequence

from . import knowledge, support_survival
from .follow_rule import Cell
from .map_context import comms_reach
from .modes import _resupply_share
from .time_constants import RESPAWN_TICKS

#: Off, nobody calls, nobody covers, and no RNG is drawn.
LOOK_AFTER: bool = True
#: A player calls at this share of its lives cap or less, or this share of its shots
#: cap (sooner, because the Ammo has to walk to it) ...
LOW_SHARE: float = 1 / 3
LOW_SHOTS_SHARE: float = 1 / 2
#: ... at most once in this many ticks ...
CALL_EVERY_TICKS: int = 10
#: ... and a teammate forgets the call after this many.
CALL_TICKS: int = 40

#: Cover: how much likelier a player shoots an enemy who can see a teammate it knows
#: to be low on lives. 1 turns it off.
COVER_WEIGHT: float = 3.0
#: The Roles that go and cover, from this close, with this chance a call.
COVER_ROLES: frozenset[str] = frozenset({"heavy", "scout"})
COVER_FEET: float = 40.0
COVER_CHANCE: float = 0.5

#: The Ammo Resupplies the Heavy alone while its Commander is Down.
FREE_HEAVY: bool = True


@dataclass(frozen=True)
class StatusCall:
    """What a player said about itself: lives and shots as shares of their caps, its
    cell, whether it was Down, and the tick."""

    lives: float
    shots: float
    cell: Cell
    down: bool
    tick: int


@dataclass(frozen=True)
class Cover:
    """A Heavy's or Scout's answer to one call: the ``cell`` it goes to, or None when
    it does not go. ``caller`` and ``tick`` name the call."""

    caller: str
    tick: int
    cell: Optional[Cell]


def _cell(player: Any) -> Cell:
    return (player.cell_row, player.cell_col)


def lives_share(player: Any) -> float:
    """*player*'s lives as a share of its cap."""
    return player.final_lives / max(1, player.max_lives)


def shots_share(player: Any) -> float:
    """*player*'s shots as a share of its cap; an Ammo never runs out."""
    if player.role == "ammo":
        return 1.0
    return player.final_shots / max(1, player.max_shots)


def call_status(player: Any, all_alive: list, movement_ctx: Any, tick: int) -> bool:
    """*player* tells the teammates in range how it is doing, when it is low or a
    Commander who is Down. One ``callout_chance`` roll a tick until it is said, then
    quiet for ``CALL_EVERY_TICKS``. Returns whether it called."""
    if not LOOK_AFTER or movement_ctx is None or player.cell_row is None:
        return False
    if player.status_called is not None:
        if tick - player.status_called < CALL_EVERY_TICKS:
            return False
    down = not player.is_active_at(tick)
    low = lives_share(player) <= LOW_SHARE or shots_share(player) <= LOW_SHOTS_SHARE
    lost = _looks_for_supports(player, all_alive, movement_ctx)
    if not low and not lost and not (down and player.role == "commander"):
        return False
    if random.random() * 100 >= support_survival.callout_chance(player):
        return False
    player.status_called = tick
    call = StatusCall(
        lives_share(player), shots_share(player), _cell(player), down, tick
    )
    reach = comms_reach(movement_ctx.get_zone_data())
    for mate in all_alive:
        if mate.team_color != player.team_color or mate is player:
            continue
        if mate.cell_row is None:
            continue
        dr, dc = mate.cell_row - player.cell_row, mate.cell_col - player.cell_col
        if dr * dr + dc * dc <= reach * reach:
            mate.status_calls[player.tag_id_key] = call
            # MECH-13: a support who hears it says where it is.
            if knowledge.KNOWN_ONLY and mate.role in support_survival.SUPPORT_ROLES:
                player.player_memory[mate.tag_id_key] = knowledge.sighting(mate, tick)
    return True


def _looks_for_supports(player: Any, all_alive: list, movement_ctx: Any) -> bool:
    """MECH-13: whether *player* is on a Resupply visit with a living support out of
    its sight, and asks where they are."""
    if not knowledge.KNOWN_ONLY or player.visit is None:
        return False
    return any(
        mate.role in support_survival.SUPPORT_ROLES
        and mate.team_color == player.team_color
        and mate.final_lives > 0
        and not knowledge.sees(player, mate, movement_ctx)
        for mate in all_alive
    )


def heard(player: Any, mate: Any, tick: float) -> Optional[StatusCall]:
    """The last Status call of *mate* that *player* still remembers, or None."""
    call = player.status_calls.get(mate.tag_id_key)
    if call is None or tick - call.tick > CALL_TICKS or mate.final_lives <= 0:
        return None
    return call


def _in_trouble(player: Any, all_alive: list, tick: float) -> list[tuple[Any, Any]]:
    """``(mate, call)`` for every teammate *player* heard is low on lives."""
    if not player.status_calls:
        return []
    return [
        (mate, call)
        for mate in all_alive
        if mate.team_color == player.team_color
        and (call := heard(player, mate, tick)) is not None
        and call.lives <= LOW_SHARE
    ]


def cover_weights(
    player: Any,
    all_alive: list,
    targets: list,
    weights: Sequence[float],
    movement_ctx: Any,
    tick: float,
) -> list[float]:
    """*weights* of *targets* with ``COVER_WEIGHT`` on the Active ones who can see where
    a teammate low on lives called from. No RNG."""
    if not LOOK_AFTER or movement_ctx is None:
        return list(weights)
    cells = [call.cell for _, call in _in_trouble(player, all_alive, tick)]
    return [
        (
            w * COVER_WEIGHT
            if t.is_active_at(tick)
            and any(movement_ctx.can_see(_cell(t), c) for c in cells)
            else w
        )
        for t, w in zip(targets, weights)
    ]


def cover_goal(
    player: Any, all_alive: list, movement_ctx: Any, tick: int
) -> Optional[Cell]:
    """Where a Heavy or Scout goes to Cover a teammate it heard is low on lives, or None.

    The nearest such teammate counts, and one it already sees needs nothing. It decides
    once a call (``COVER_CHANCE``) and draws one cell that sees the caller, then stays
    there while the teammate keeps calling from where that cell sees it."""
    if (
        not LOOK_AFTER
        or player.role not in COVER_ROLES
        or not player.is_active_at(tick)
        or player.final_shots <= 0
        or lives_share(player) <= LOW_SHARE
    ):
        return None
    here = _cell(player)
    near = [
        (steps, mate.tag_id_key, call)
        for mate, call in _in_trouble(player, all_alive, tick)
        if (steps := abs(call.cell[0] - here[0]) + abs(call.cell[1] - here[1]))
        <= movement_ctx.squares(COVER_FEET)
    ]
    if not near:
        return None
    cover = player.cover
    for _, caller, call in near:
        if cover is None or cover.cell is None or cover.caller != caller:
            continue
        if movement_ctx.can_see(cover.cell, call.cell):
            return cover.cell
    _, caller, call = min(near, key=lambda row: row[:2])
    if movement_ctx.can_see(here, call.cell):
        return None
    if cover is None or (cover.caller, cover.tick) != (caller, call.tick):
        cell = None
        if random.random() < COVER_CHANCE:
            from .pathfinding import _goal_seeing  # it imports this module

            cell = _goal_seeing(player, call.cell, all_alive, movement_ctx, tick)
        cover = player.cover = Cover(caller, call.tick, cell)
    return cover.cell


def needs(
    support: Any, mates: list, movement_ctx: Any, tick: float
) -> list[tuple[Any, float, Cell]]:
    """``(mate, share, cell)`` for the *mates* a support could walk to: how full each
    is of what *support* gives, and where. It goes by what it sees now, then by
    what the mate said, and leaves out whoever it knows nothing about. No RNG."""
    said = {"medic": lambda call: call.lives, "ammo": lambda call: call.shots}
    known = []
    for mate in mates:
        share, cell = _resupply_share(mate, support.role), _cell(mate)
        if LOOK_AFTER and (support.role == "ammo" or knowledge.KNOWN_ONLY):
            if movement_ctx is not None and not movement_ctx.can_see(
                _cell(support), cell
            ):
                call = heard(support, mate, tick)
                if call is None:
                    continue
                share, cell = said[support.role](call), call.cell
        known.append((mate, share, cell))
    return known


def commander_down(player: Any, all_alive: list, tick: float) -> bool:
    """Whether *player* knows its Commander is out of action: Eliminated, or Down by its
    own call or by what *player* last saw, less than a Reset ago. No RNG."""
    commander = support_survival.own_teammate(player, "commander", all_alive)
    if commander is None:
        return player.role != "commander"
    call = heard(player, commander, tick)
    if call is not None and call.down and tick - call.tick < RESPAWN_TICKS:
        return True
    entry = player.player_memory.get(commander.tag_id_key)
    return (
        entry is not None
        and entry.get("status") in ("downed", "reset_window")
        and tick - entry["timestamp"] < RESPAWN_TICKS
    )


def heavy_for_free(ammo: Any, mate: Any, all_alive: list, tick: float) -> bool:
    """Whether *ammo* may Resupply *mate*, its Heavy, without waiting for the Medic: its
    Commander is out of action and does not need the shots. No RNG."""
    return (
        LOOK_AFTER
        and FREE_HEAVY
        and ammo.role == "ammo"
        and mate.role == "heavy"
        and commander_down(ammo, all_alive, tick)
    )
