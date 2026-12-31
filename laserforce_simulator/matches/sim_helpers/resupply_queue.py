"""
Resupply request queue resolution for MECH-01.

Resolves all request_resupply actions for a single tick.
"""

from __future__ import annotations

import random
from typing import Any

from . import support_survival
from .mechanics import shot_cooldown
from .round_context import RoundContext

# Priority order for the queue sort (lower = higher priority)
_ROLE_QUEUE_PRIORITY: dict[str, int] = {
    "heavy": 0,
    "commander": 1,
    "scout": 2,
    "ammo": 3,
    "medic": 4,
}


def _priority_param(player: Any) -> str:
    """Determine which resource the player most needs.

    Returns ``"lives"`` or ``"shots"``.

    - Ammo player → always ``"lives"``
    - Medic player → always ``"shots"``
    - Others → ``"lives"`` if lives ratio <= shots ratio, else ``"shots"``
    """
    if player.role == "ammo":
        return "lives"
    if player.role == "medic":
        return "shots"
    lives_ratio = player.final_lives / player.max_lives if player.max_lives > 0 else 1.0
    shots_ratio = player.final_shots / player.max_shots if player.max_shots > 0 else 1.0
    return "lives" if lives_ratio <= shots_ratio else "shots"


def _queue_priority(player: Any) -> int:
    """Return the queue sort key for a player (lower = higher priority)."""
    return _ROLE_QUEUE_PRIORITY.get(player.role, 99)


def _combo_chance(ammo: Any, medic: Any) -> float:
    """Compute the double-resupply (combo) chance for a given Ammo+Medic pair.

    Formula: min(0.95, 0.20 + (ammo.resupply_synergy/100 * medic.resupply_synergy/100)
                                + (ammo.resupply_efficiency/100 * medic.resupply_efficiency/100))
    """
    rs_m = getattr(medic, "resupply_synergy", 50)
    rs_a = getattr(ammo, "resupply_synergy", 50)
    re_m = getattr(medic, "resupply_efficiency", 50)
    re_a = getattr(ammo, "resupply_efficiency", 50)
    return min(
        0.95,
        0.20 + (rs_a / 100.0 * rs_m / 100.0) + (re_a / 100.0 * re_m / 100.0),
    )


def _is_in_los(requestor: Any, support: Any, movement_ctx: Any) -> bool:
    """Check if support can see requestor (LOS or same-zone fallback)."""
    if movement_ctx is None:
        return requestor.current_zone == support.current_zone
    if requestor.cell_row is None or support.cell_row is None:
        return requestor.current_zone == support.current_zone
    return movement_ctx.can_see(
        (requestor.cell_row, requestor.cell_col),
        (support.cell_row, support.cell_col),
    )


def _is_available(
    support: Any, second: float, movement_ctx: Any, requestor: Any
) -> bool:
    """Return True if a support player is available to resupply this tick."""
    if support.final_lives <= 0:
        return False
    # SM5-02: the support must be Active (out of the whole Respawn cooldown).
    # The old seconds-era ``second - last_down <= 7`` freed it 7 ticks into
    # its 16-tick cooldown.
    if not support.is_active_at(second):
        return False
    if support.final_shots <= 0:
        return False
    if not _is_in_los(requestor, support, movement_ctx):
        return False
    cooldown = shot_cooldown(support, second)
    last_shot = getattr(support, "last_shot_time", -99.0)
    if cooldown > 0.0 and (second - last_shot) < cooldown:
        return False
    return True


def _stress_fail_pct(support: Any, prior_request_count: int) -> float:
    """Total percent chance a support player fails under stress, capped at 100.

    SM5-01: higher decision_making and teamwork lower the chance; 0-20% for
    each earlier request this tick, 10% each at the 50/50 default.
    """
    dm = getattr(support, "decision_making", 50)
    tw = getattr(support, "teamwork", 50)
    return min(100.0, (200 - dm - tw) / 10.0 * prior_request_count)


def _stress_fail(support: Any, prior_request_count: int) -> bool:
    """Roll whether a support player fails under stress.

    Returns True if the support player fails (treat as unavailable).
    """
    return random.random() * 100 < _stress_fail_pct(support, prior_request_count)


def resolve_resupply_requests(
    requestors: list,
    all_alive: list,
    second: float,
    movement_ctx: Any,
    *,
    ctx: RoundContext,
) -> None:
    """Resolve all request_resupply actions for a single tick.

    Parameters
    ----------
    requestors:
        Players who chose ``request_resupply`` this tick, in arrival order.
    all_alive:
        All alive players this tick.
    second:
        Current simulation time.
    movement_ctx:
        MapContext or None (for LOS checks).
    ctx:
        Per-round context. The single-resupply emit happens inside
        ``attempt_resupply`` (which now takes ``ctx`` directly); the
        combo_resupply emit happens here via
        ``ctx.events.combo_resupply``.

    EventLog candidate: the legacy ``emit_event=None`` callable seam
    and the ``_do_resupply`` dict-vs-kwargs adapter are gone — both
    were a one-adapter stand-in for what EventLog now is.
    """
    # Local import to avoid circular dependency:
    # resupply_queue → combat → weights (no back-reference at module level).
    from .combat import attempt_resupply

    if not requestors:
        return

    # Stable sort preserves arrival order within same priority tier.
    sorted_queue = sorted(requestors, key=_queue_priority)

    prior_request_count = 0

    for requestor in sorted_queue:
        priority = _priority_param(requestor)

        # Gather available support players for each role (same team as requestor).
        available_medics = [
            p
            for p in all_alive
            if p.role == "medic"
            and p is not requestor
            and p.team_color == requestor.team_color
            and _is_available(p, second, movement_ctx, requestor)
            and not support_survival.has_enough_lives(requestor, p, movement_ctx)
        ]
        available_ammos = [
            p
            for p in all_alive
            if p.role == "ammo"
            and p is not requestor
            and p.team_color == requestor.team_color
            and _is_available(p, second, movement_ctx, requestor)
        ]

        # Stress failure check — each support player rolls independently.
        if prior_request_count > 0:
            available_medics = [
                m for m in available_medics if not _stress_fail(m, prior_request_count)
            ]
            available_ammos = [
                a for a in available_ammos if not _stress_fail(a, prior_request_count)
            ]

        # Attempt combo if both Medic and Ammo are available.
        if available_medics and available_ammos:
            medic = available_medics[0]
            ammo = available_ammos[0]
            chance = _combo_chance(ammo, medic)
            if random.random() < chance:
                # Combo resupply: medic gives lives, ammo gives shots. CAL-03:
                # the second lands through the double window
                # (``support_survival.double_window_open``), and the combo counts
                # only when both Resupplies landed.
                given = (
                    medic.counters.resupplies_given,
                    ammo.counters.resupplies_given,
                )
                attempt_resupply(medic, requestor, second, ctx=ctx)
                attempt_resupply(ammo, requestor, second, ctx=ctx)
                if (
                    medic.counters.resupplies_given > given[0]
                    and ammo.counters.resupplies_given > given[1]
                ):
                    requestor.counters.combo_resupply_count += 1
                medic.last_shot_time = second
                ammo.last_shot_time = second
                # RES-02b: combo_resupply carries the medic actor +
                # requestor target snapshots + medic_tag/ammo_tag extras
                # (the EventLog combo_resupply verb owns this shape).
                ctx.events.combo_resupply(requestor, medic, ammo, second)
                prior_request_count += 1
                continue

        # Single fallback: only one support available, or combo roll failed.
        if available_medics and available_ammos:
            # Combo failed — pick based on priority_param with 75%/25% split.
            if random.random() < 0.75:
                chosen_role = priority  # "lives" → medic, "shots" → ammo
            else:
                chosen_role = "shots" if priority == "lives" else "lives"
            support = (
                available_medics[0] if chosen_role == "lives" else available_ammos[0]
            )
        elif available_medics:
            support = available_medics[0]
        elif available_ammos:
            support = available_ammos[0]
        else:
            # No support available — skip.
            prior_request_count += 1
            continue

        # CAL-03 rule 8: HOLD keeps back a single (the double above is always
        # allowed).
        if not support_survival.hold_allows(
            support, requestor, all_alive, second, movement_ctx
        ):
            prior_request_count += 1
            continue
        attempt_resupply(support, requestor, second, ctx=ctx)
        support.last_shot_time = second
        prior_request_count += 1
