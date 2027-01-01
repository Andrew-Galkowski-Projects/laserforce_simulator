"""The wide-Shot resolver — the single Shot → Hit → Tag → Down → Elimination
ladder consumed by all four call-site ``kind`` s (initial / follow_up /
reaction / overwatch).

Replaces the five inline copies of shot-resolution logic that previously
lived in ``BatchSimulator._resolve_tag_attempts`` (3 branches: initial,
immediate-reaction, immediate-follow-up) and ``_simulate_round`` (2
branches: queued ``due_rx``, queued ``due_fu``). Each call site now
dispatches one line to ``resolve_shot``; the immediate-vs-deferred
distinction is handled by the resolver via shot-cooldown gating.

Pinned by the seam contract at
``.claude/worktrees/shot-resolver-seam-contract.md`` §1 (the 10-phase
spec). Two behaviour changes are deliberate and fold into the
already-pending post-MOVE-01 Score Calibration re-baseline:

  - **Uniform hide-50%-miss roll** across all four ``kind`` s
    (pre-refactor only ``SHOT_KIND_INITIAL`` rolled it). MECH-23 removed
    the roll altogether: a hider is shot like anyone else.
  - **Uniform Ammo non-decrement of ``final_shots``** across all four
    ``kind`` s (pre-refactor the initial-tag hit/miss branches
    decremented even for Ammo).

Per-attempt one-pass interleaving means seeded games **differ** from
pre-refactor; the internal SIM-07/SIM-08 contract (same seed +
Orientation + rosters + map ⇒ identical game, serial == parallel,
faithful Replay) holds in form.
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from typing import Any

from .board_flip import note_tag
from .combat import _elevation_hit_modifier, _get_los_targets, cancel_missile_lock
from .down import record_down
from .follow_rule import may_tag
from .mechanics import cooldown_ticks, same_target_barred
from .pending_events import PendingFollowup, PendingReaction
from .round_context import RoundContext
from .skill import skill_edge
from . import composure, engagement, field_of_view, locks

# ---------------------------------------------------------------------------
# Public constants
# ---------------------------------------------------------------------------

SHOT_KIND_INITIAL: str = "initial"
SHOT_KIND_FOLLOW_UP: str = "follow_up"
SHOT_KIND_REACTION: str = "reaction"
SHOT_KIND_OVERWATCH: str = "overwatch"

_VALID_KINDS = frozenset(
    {
        SHOT_KIND_INITIAL,
        SHOT_KIND_FOLLOW_UP,
        SHOT_KIND_REACTION,
        SHOT_KIND_OVERWATCH,
    }
)

#: MECH-30: off, a planned Shot, a Follow-up or a Reaction lands without a new sight check.
SIGHT_WHEN_IT_LANDS: bool = True

#: The hit roll's base: ``(HIT_BASE + accuracy - survival + skill edge) *
#: elevation * stamina``, clamped to 10-95 (CAL-07 added ``skill.skill_edge``). MECH-23
#: (decisions 13 and 16) dropped it from 70 to 49 when it retired the 50% miss on a
#: hider. CAL-08 raised it to 61, because imported accuracy now counts only shots at
#: enemies and an average survival is 50 at every position.
HIT_BASE: int = 61

#: CAL-14: on a map, what a simulated defender's Role adds to the hit roll
#: (``role_hit_bonus``). In real games a Commander stands and fights where everybody can
#: shoot at it, while an Ammo and a Medic keep to cover; tuned so each is tagged about as
#: often as in the Internationals 2026 logs.
ROLE_HIT_BONUS: dict[str, int] = {"commander": 20, "ammo": -12, "medic": -8}

#: Maximum follow-up chain depth. A ``SHOT_KIND_FOLLOW_UP`` at
#: ``chain_depth == _MAX_CHAIN_DEPTH`` will NOT schedule another follow-up
#: regardless of the player_awareness roll.
_MAX_CHAIN_DEPTH: int = 2


@dataclass(frozen=True)
class ShotOutcome:
    """Per-shot summary returned by ``resolve_shot``.

    ``invalid`` / ``miss`` both surface as
    ``hit=False, downed=False, eliminated=False``. Tests pin on the
    fields directly; production callers ignore the return value.
    """

    hit: bool
    downed: bool
    eliminated: bool


# ---------------------------------------------------------------------------
# Kind → elimination_action translation. The EventLog candidate moved the
# metadata builders (_actor_meta / _target_meta / _build_meta) and the kind
# flag translation (_kind_extras) into sim_helpers/event_log.py — they are
# the single owner of the GameEvent-dict shape now. Only this shot-resolver-
# specific kind → elimination_action mapping stays here: it's a domain
# concept of the Shot module, not the EventLog (the EventLog takes a
# pre-translated ``action=...`` string).
# ---------------------------------------------------------------------------


def _elimination_action(kind: str) -> str:
    """Translate SHOT_KIND_* to the elimination_action string the
    EventLog ``elimination`` verb expects.

    Per the shot-resolver seam contract: OVERWATCH maps to ``"tag"``
    (not ``"overwatch"``); only the initiating overwatch shot is
    flagged on tag/miss events, not on its elimination row.
    """
    if kind == SHOT_KIND_FOLLOW_UP:
        return "follow_up_tag"
    if kind == SHOT_KIND_REACTION:
        return "reaction"
    return "tag"  # INITIAL and OVERWATCH both map here


# ---------------------------------------------------------------------------
# Cooldown -> tick conversion
# ---------------------------------------------------------------------------


# TIME-01: the seconds cooldown in whole ticks, ``mechanics.cooldown_ticks`` (the
# tick loop's Overwatch gate and ``plan_action`` use the same helper).
_cooldown_ticks = cooldown_ticks


# ---------------------------------------------------------------------------
# Scheduling helpers (phases 9 & 10)
# ---------------------------------------------------------------------------


def _maybe_schedule_reaction(
    attacker, defender, tick: int, ctx: RoundContext, share: float = 1.0
) -> None:
    """Phase 9. Defender rolls player_awareness; on success, react.

    Eligibility (matches the pre-refactor immediate-tag reaction block):
    defender alive, attacker alive, defender active, defender has shots
    (or is Ammo). Roll is ``defender.player_awareness >=
    random.randint(0, 100)``. MECH-27: *share* of that awareness counts, below 1 for
    an attacker the defender had not spotted.

    If the cooldown rounds to 0 ticks, dispatch immediately via a
    recursive ``resolve_shot`` call with ``kind=SHOT_KIND_REACTION``.
    Otherwise, defer to ``ctx.pending_reactions``.
    """
    if defender.final_lives <= 0 or attacker.final_lives <= 0:
        return
    if getattr(defender, "is_live", False):  # LIVE-01: a person reacts themselves
        return
    if not defender.is_active_at(tick):
        return
    if defender.final_shots <= 0 and defender.role != "ammo":
        return
    if defender.player_awareness * share < random.randint(0, 100):
        return
    cd_ticks = _cooldown_ticks(defender, tick)
    if cd_ticks == 0:
        resolve_shot(defender, attacker, tick, kind=SHOT_KIND_REACTION, ctx=ctx)
    else:
        ctx.pending_reactions.append(
            PendingReaction(tick + cd_ticks, defender, attacker)
        )


def _maybe_schedule_followup(
    attacker, defender, tick: int, ctx: RoundContext, next_chain: int
) -> None:
    """Phase 10. Defender rolls player_awareness; on FAILURE, chain.

    Eligibility (matches the pre-refactor immediate-tag follow-up
    block): defender alive, attacker has shots (or is Ammo). Roll is
    ``defender.player_awareness < random.randint(0, 100)`` —
    contrastive with the reaction roll (low defender awareness ⇒ more
    likely to be follow-up-able).

    If the cooldown rounds to 0 ticks (rapid-fire scout), dispatch
    immediately via a recursive ``resolve_shot`` call with
    ``kind=SHOT_KIND_FOLLOW_UP, chain_depth=next_chain``. Otherwise,
    defer to ``ctx.pending_followups``.
    """
    if defender.final_lives <= 0:
        return
    if getattr(attacker, "is_live", False):  # LIVE-01: a person fires every Shot
        return
    if attacker.final_shots <= 0 and attacker.role != "ammo":
        return
    if defender.player_awareness >= random.randint(0, 100):
        return  # defender saw it coming — no follow-up
    cd_ticks = _cooldown_ticks(attacker, tick)
    if cd_ticks == 0:
        resolve_shot(
            attacker,
            defender,
            tick,
            kind=SHOT_KIND_FOLLOW_UP,
            ctx=ctx,
            chain_depth=next_chain,
        )
    else:
        ctx.pending_followups.append(
            PendingFollowup(tick + cd_ticks, attacker, defender, next_chain)
        )


def resolve_early_shot(attacker, defender, tick: int, ctx: RoundContext) -> bool:
    """MECH-08: fire at a Downed *defender* before it is Taggable: the Shot is
    spent, starts the cooldown and always misses. Returns whether it was fired
    (False when *attacker* was Downed, or *defender* put out, earlier in the
    tick). The defender's pack is dark, so it neither reacts nor is followed up."""
    if not attacker.is_active_at(tick) or defender.final_lives <= 0:
        return False
    if attacker.final_shots <= 0 and attacker.role != "ammo":
        return False
    if locks.aims(attacker, ctx):  # MECH-28
        return False
    cancel_missile_lock(ctx, attacker, tick, "shot")
    if attacker.role != "ammo":
        attacker.final_shots -= 1
    attacker.last_shot_time = tick
    attacker.counters.shots_missed += 1
    ctx.events.miss(attacker, defender, tick, early=True)
    return True


# ---------------------------------------------------------------------------
# Public resolver — the 10-phase wide Shot
# ---------------------------------------------------------------------------


#: CAL-11: the chance that a player Downed by an enemy it was facing, gun ready, had
#: pulled the trigger in the same instant. Tuned to the real logs, where 7% of Downs
#: are answered by the Downed player within 0.15 s. Map rounds only.
CROSSED_SHOT_CHANCE: float = 0.3


def role_hit_bonus(defender: Any, movement_ctx: Any) -> int:
    """CAL-14: *defender*'s ``ROLE_HIT_BONUS``. 0 without a map, and for a person
    playing (LIVE-01), who finds their own cover. No RNG."""
    if movement_ctx is None or defender.is_live:
        return 0
    return ROLE_HIT_BONUS.get(defender.role, 0)


def _can_cross(defender: Any, attacker: Any, tick: int, ctx: RoundContext) -> bool:
    """Whether *defender*, about to be Hit, could be firing at *attacker* right now."""
    return (
        ctx.movement_ctx is not None
        and not defender.is_live
        and defender.is_active_at(tick)
        and (defender.final_shots > 0 or defender.role == "ammo")
        and tick - defender.last_shot_time >= cooldown_ticks(defender, tick)
        and field_of_view.has_spotted(defender, attacker, ctx.movement_ctx)
    )


def resolve_shot(
    attacker,
    defender,
    tick: int,
    *,
    kind: str,
    ctx: RoundContext,
    chain_depth: int = 0,
    aimed: bool = False,
    crossed: bool = False,
) -> ShotOutcome:
    """Resolve one Shot end-to-end. See the module docstring and the
    seam contract for the 10-phase spec.

    LIVE-01: *aimed* is a live player's Shot that was on target on their screen. It
    skips the sight check and the Hit roll (no RNG); every other rule holds.
    CAL-11: *crossed* is a Crossed shot, whose shooter went Down this very instant.

    Returns ``ShotOutcome(hit, downed, eliminated)``. Invalid / miss
    both return ``(False, False, False)``.
    """
    assert kind in _VALID_KINDS, f"unknown shot kind {kind!r}"

    # ── Phase 1. Validity gate ─────────────────────────────────────────
    # SM5-02: a Downed pack is dark — it fires nothing until it is Active
    # again, and a defender in its Not-targetable window cannot be shot.
    # Checked here (not only at planning) so a queued Follow-up / Reaction,
    # or a holder / target Downed earlier in the tick, is caught too.
    if not crossed and not attacker.is_active_at(tick):
        return ShotOutcome(False, False, False)
    if attacker.final_shots <= 0 and attacker.role != "ammo":
        return ShotOutcome(False, False, False)
    # MECH-28: a player who keeps its Lock holds its fire, whoever shoots at it.
    if locks.aims(attacker, ctx):
        return ShotOutcome(False, False, False)
    if defender.final_lives <= 0 or not defender.is_taggable_at(tick):
        return ShotOutcome(False, False, False)
    # MECH-10: a Chaser cannot Tag the player they Chased (every shot kind).
    if not may_tag(attacker, defender, tick):
        return ShotOutcome(False, False, False)

    # MECH-09: the Same-target rule. Nobody fires a Follow-up, Reaction or Overwatch
    # Shot at an enemy it cannot Tag; an unaware player's own Shot is spent and misses.
    barred = same_target_barred(attacker, defender, tick)
    if barred and kind != SHOT_KIND_INITIAL:
        return ShotOutcome(False, False, False)

    # MECH-30: a Shot needs sight when it lands. A target who stepped out of view
    # since it was planned (the Advance runs in between) is not shot at. Overwatch
    # may fire at a mover who only crossed its view, so it keeps its own check.
    if (
        SIGHT_WHEN_IT_LANDS
        and not aimed
        and kind != SHOT_KIND_OVERWATCH
        and ctx.movement_ctx is not None
        and not _get_los_targets(attacker, [defender], ctx.movement_ctx)
    ):
        return ShotOutcome(False, False, False)

    # MECH-21: a trigger pull ends the shooter's own Lock, every kind.
    cancel_missile_lock(ctx, attacker, tick, "shot")

    # ── Phase 2. (retired) The 50% hiding miss went with MECH-23: a hider is
    # shot like anyone else, and hiding protects only by being out of sight.

    # ── Phase 3. Hit roll ─────────────────────────────────────────────
    elev_mod = _elevation_hit_modifier(
        attacker.cell_row,
        attacker.cell_col,
        defender.cell_row,
        defender.cell_col,
        ctx.movement_ctx,
    )
    hit_chance = max(
        10,
        min(
            95,
            int(
                (
                    HIT_BASE
                    + attacker.accuracy
                    - defender.survival
                    + skill_edge(attacker, defender)
                    + role_hit_bonus(defender, ctx.movement_ctx)
                    - composure.hit_cost(attacker, ctx.movement_ctx)
                )
                * elev_mod
                * attacker.stamina_hit_modifier
            ),
        ),
    )
    hit = (aimed or random.randint(1, 100) < hit_chance) and not barred

    # ── Phase 4. Kind-specific counter ───────────────────────────────
    if kind == SHOT_KIND_FOLLOW_UP:
        attacker.counters.follow_up_shots += 1
    elif kind == SHOT_KIND_REACTION:
        attacker.counters.reaction_shots += 1

    # ── Phase 5. Decrement final_shots (uniform Ammo non-decrement) ──
    if attacker.role != "ammo":
        attacker.final_shots = max(0, attacker.final_shots - 1)

    # ── Phase 6. Stamp last_shot_time ────────────────────────────────
    attacker.last_shot_time = tick

    downed = False
    eliminated = False
    # MECH-27: read before the Hit turns the defender round.
    share = field_of_view.reaction_share(defender, attacker, hit, ctx.movement_ctx)
    may_cross = hit and not crossed and _can_cross(defender, attacker, tick, ctx)
    if ctx.movement_ctx is not None:
        field_of_view.face(attacker, defender, tick)
        if hit:
            field_of_view.face(defender, attacker, tick)

    if hit:
        # ── Phase 7. Hit cascade ─────────────────────────────────────
        attacker.counters.tags_made += 1
        attacker.tags_by_target[defender.tag_id] = (
            attacker.tags_by_target.get(defender.tag_id, 0) + 1
        )
        if defender.role == "medic":
            attacker.medic_hits += 1
        if attacker.role != "heavy":
            attacker.final_special = min(
                attacker.max_special, attacker.final_special + 1
            )
        attacker.counters.points_scored += 100
        attacker.last_tagged_id = defender.tag_id
        defender.last_hit_by = attacker.tag_id
        defender.last_hit_time = tick
        defender.counters.times_tagged += 1
        note_tag(defender, tick)  # MECH-25: the Tag streak, before the Down
        defender.counters.points_scored -= 20
        if not defender.is_active_at(tick) and defender.is_taggable_at(tick):
            defender.counters.times_tagged_in_reset_window += 1
        defender.shields = max(0, defender.shields - attacker.shot_power)
        downed = defender.shields == 0
        if downed:
            if defender.role == "commander" and defender.special_active_until > tick:
                defender.special_active_until = 0
            defender.final_lives = max(0, defender.final_lives - 1)
            record_down(defender, tick, ctx, tagger=attacker)
            defender.shields = defender.max_shields
            eliminated = defender.final_lives <= 0
            if eliminated:
                defender.was_eliminated_at = tick
                ctx.events.elimination(
                    attacker, defender, tick, action=_elimination_action(kind)
                )
        ctx.events.tag(attacker, defender, tick, kind=kind, chain_depth=chain_depth)

        # MECH-06 side effects: medic-under-fire alert + memory update +
        # broadcast. Lazy-imported from simulation.py to keep shot.py
        # Django-free at module load and to avoid a circular import once
        # step 5 wires simulation.py to import resolve_shot. The
        # EventLog deepening candidate (#2) will consolidate these into
        # sim_helpers proper.
        if defender.role == "medic" and ctx.all_alive:
            from matches.simulation import _check_medic_under_fire

            _check_medic_under_fire(defender, ctx.all_alive, tick)
        if ctx.movement_ctx is not None and ctx.all_alive:
            from matches.simulation import (
                _broadcast_communication,
                _update_player_memory,
            )

            _update_player_memory(attacker, [defender], tick)
            _broadcast_communication(attacker, ctx.all_alive, ctx.movement_ctx, tick)
            if engagement.DEFENDER_LEARNS_ATTACKER:
                # CAL-02 decision 12 (D4): the tagged player saw the flash, so
                # it learns the attacker's cell and calls it out. Its draws come
                # after the attacker's; a map-less round never reaches here.
                _update_player_memory(defender, [attacker], tick)
                _broadcast_communication(
                    defender, ctx.all_alive, ctx.movement_ctx, tick
                )
    else:
        # ── Phase 8. Miss ────────────────────────────────────────────
        attacker.counters.shots_missed += 1
        ctx.events.miss(attacker, defender, tick, kind=kind, chain_depth=chain_depth)

    # ── Phase 9. Schedule reaction (skipped when kind == REACTION;
    #            also skipped on FOLLOW_UP — the pre-refactor follow-up
    #            blocks did not provoke victim reactions). INITIAL and
    #            OVERWATCH both invite a reaction. ──
    if kind in (SHOT_KIND_INITIAL, SHOT_KIND_OVERWATCH):
        _maybe_schedule_reaction(attacker, defender, tick, ctx, share)

    # ── Phase 10. Schedule follow-up (only on a non-downing hit; never
    #             after a REACTION; chain capped at _MAX_CHAIN_DEPTH). ──
    if (
        hit
        and not downed
        and kind != SHOT_KIND_REACTION
        and chain_depth < _MAX_CHAIN_DEPTH
    ):
        _maybe_schedule_followup(attacker, defender, tick, ctx, chain_depth + 1)

    # ── CAL-11. Crossed shots: both fired at the same instant, both land. ──
    if downed and may_cross and random.random() < CROSSED_SHOT_CHANCE:
        resolve_shot(
            defender, attacker, tick, kind=SHOT_KIND_REACTION, ctx=ctx, crossed=True
        )

    return ShotOutcome(hit=hit, downed=downed, eliminated=eliminated)
