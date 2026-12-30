"""``RoundRun``: a round in play, between two ticks (LIVE-01).

``BatchSimulator._begin_round`` builds one, ``_step_round`` advances it a tick at
a time and ``_finish_round`` settles it. ``_simulate_round`` runs all three in a
row; a live game (``matches.live_round``) steps in real time.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ..sim_helpers.pending_events import PendingNuke
from ..sim_helpers.round_context import RoundContext
from ..sim_helpers.time_constants import SURVIVED_SENTINEL


@dataclass
class RoundRun:
    """What one round carries from tick to tick."""

    red_players: list[Any]
    blue_players: list[Any]
    #: Rebound every tick, so ``ctx.pending_nukes`` is a different, empty list.
    pending_nukes: list[PendingNuke]
    ctx: RoundContext
    event_log: list[dict[str, Any]] | None = None
    #: LIVE-01: what the live player does this tick, as the AI's own plan dicts.
    live_plans: list[dict[str, Any]] = field(default_factory=list)
    #: The tick a team went out, else ``SURVIVED_SENTINEL``.
    eliminated_at: int = SURVIVED_SENTINEL
