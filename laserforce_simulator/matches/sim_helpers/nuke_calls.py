"""SM5-07: who knows that an enemy Nuke is on its way, and when.

A Nuke's activation is a sound among many. An enemy who sees the Commander arm it knows
at once; anyone else takes ``DELAY_TICKS`` to notice. A player who sees it may say so, and
that **Call-out** ends the wait of every teammate who hears it. Until a player has noticed,
``round_loop._apply_nuke_reaction_flags`` gives it no reaction roll.

Only the news travels here. Where the Commander is goes by the usual sightings and
call-outs (``player_memory``). Pure Python; the RNG is the round's own, drawn in
``all_alive`` order.
"""

from __future__ import annotations

import math
import random
from typing import Any

from . import support_survival
from .map_context import comms_reach

#: How long after the activation a player notices it alone: the SM5 talk's 1 to 3 s.
DELAY_TICKS: tuple[int, int] = (2, 6)


def spread(pending_nukes: list, all_alive: list, tick: int, movement_ctx: Any) -> None:
    """Bring every pending Nuke's ``unaware`` up to *tick*: the enemies who have not
    noticed it yet, by ``tag_id_key``. Called once a tick, before the reaction flags."""
    for nuke in pending_nukes:
        enemies = [p for p in all_alive if p.team_color != nuke.player.team_color]
        if nuke.noticed_at is None:
            # The first tick after the activation, which was at ``tick - 1``.
            nuke.noticed_at = {
                p.tag_id_key: tick - 1 + random.randint(*DELAY_TICKS) for p in enemies
            }
        for player in enemies:
            if nuke.player.tag_id_key in player.enemies_in_sight:
                _notice(nuke, player, tick)
                _call_out(nuke, player, enemies, tick, movement_ctx)
        nuke.unaware = {k for k, at in nuke.noticed_at.items() if at > tick}


def _notice(nuke: Any, player: Any, tick: int) -> None:
    key = player.tag_id_key
    nuke.noticed_at[key] = min(tick, nuke.noticed_at.get(key, tick))


def _call_out(
    nuke: Any, caller: Any, mates: list, tick: int, movement_ctx: Any
) -> None:
    """Roll *caller*'s ``callout_chance`` and tell the teammates in range. No roll when
    everyone knows, or for a person's slot (they call for themselves)."""
    waiting = [
        m
        for m in mates
        if m is not caller and nuke.noticed_at.get(m.tag_id_key, tick) > tick
    ]
    if caller.is_live or not waiting:
        return
    if random.random() * 100 >= support_survival.callout_chance(caller):
        return
    reach = comms_reach(movement_ctx.get_zone_data()) if movement_ctx else math.inf
    for mate in waiting:
        if _distance(caller, mate) <= reach:
            _notice(nuke, mate, tick)


def _distance(a: Any, b: Any) -> float:
    if None in (a.cell_row, a.cell_col, b.cell_row, b.cell_col):
        return 0.0
    return math.hypot(a.cell_row - b.cell_row, a.cell_col - b.cell_col)
