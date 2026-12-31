"""
Pure game-mechanic functions shared by ResourceBasedSimulator and BatchSimulator.
No Django ORM imports or DB writes. Both player types (PlayerRoundState and PlayerState)
satisfy the duck-type interface required by these functions.
"""

import random
from collections.abc import Callable
from typing import Any

from . import boldness, engagement, skill, support_survival, teammates
from .follow_rule import may_tag
from .time_constants import TICK_SECONDS


def shot_cooldown(player, second: float) -> float:
    """Seconds a player must wait between shots.

    Rapid-fire scouts (special active) have no restriction.
    Heavies fire once per second. Everyone else twice per second.
    """
    if player.role == "scout" and player.special_active_until > second:
        return 0.0
    if player.role == "heavy":
        return 1.0
    return 0.5


def cooldown_ticks(player, tick: float) -> int:
    """``shot_cooldown`` rounded to whole ticks: a Heavy 2, every other role 1, a
    rapid-fire Scout 0. The one conversion the tick loop's Overwatch gate,
    ``plan_action``'s cooldown gate and the deferred shot queues share."""
    return int(round(shot_cooldown(player, tick) / TICK_SECONDS))


def _aware_of_target(player, target) -> bool:
    """Return True if the player correctly avoids wasting a shot on a locked reset target.

    game_awareness >= 35: always smart — never wastes a shot.
    game_awareness <  35: game_awareness/100 chance to be smart; otherwise wastes the shot.
    """
    ga = getattr(player, "game_awareness", 50)
    if ga >= 35:
        return True
    return random.random() < ga / 100.0


def same_target_barred(player: Any, target: Any, tick: float) -> bool:
    """The Same-target rule (MECH-02, MECH-09): whether *player* may not Tag *target*
    until it is Active again, being the last to hit it. It opens when *player* hits
    anything else (an enemy, a Base, a teammate) or anyone else hits *target*, a
    Resupply included. A *target* with no recorded hitter counts as hit by *player*."""
    if player.last_tagged_id != target.tag_id_key or target.is_active_at(tick):
        return False
    return getattr(target, "last_hit_by", None) in (None, player.tag_id_key)


def choose_tag_target(player, all_alive, second, movement_ctx=None, *, los_filter=None):
    """Return a random enemy target weighted by role, or None.

    los_filter: callable(actor, candidates, movement_ctx) -> filtered_candidates.
    Falls back to same-zone filtering when not provided (useful in tests).
    """
    if los_filter is None:
        los_filter = lambda actor, candidates, ctx: [
            c for c in candidates if c.current_zone == actor.current_zone
        ]
    role_weights = {"commander": 5, "heavy": 5, "scout": 3, "medic": 1, "ammo": 3}
    enemies = [
        p
        for p in all_alive
        if p.team_color != player.team_color
        and p.final_lives > 0
        and may_tag(player, p, second)  # MECH-10 Follow rule
        and (
            p.is_active_at(second)
            or (
                p.is_taggable_at(second)
                and (
                    not same_target_barred(player, p, second)
                    or not _aware_of_target(player, p)
                )
            )
        )
    ]
    targets = los_filter(player, enemies, movement_ctx)
    if not targets or player.final_shots <= 0:
        return None
    # CAL-08: a better player picks out an Active enemy Medic in sight.
    medic = next(
        (t for t in targets if t.role == "medic" and t.is_active_at(second)), None
    )
    if medic is not None and random.random() < skill.medic_hunt_chance(player):
        return medic
    if support_survival.TARGET_PRIORITY:
        targets = _priority_targets(targets, second)
        w = [
            support_survival._PRIORITY_ROLE_WEIGHTS.get(t.role, 1)
            * (
                support_survival.PRIORITY_ACTIVE_MULTIPLIER
                if t.is_active_at(second)
                else 1
            )
            for t in targets
        ]
        return random.choices(
            targets, _teamwork(player, all_alive, targets, w, movement_ctx, second)
        )[0]
    w = [
        role_weights.get(t.role, 1) + (10 if t.is_active_at(second) else 1)
        for t in targets
    ]
    return random.choices(
        targets, _teamwork(player, all_alive, targets, w, movement_ctx, second)
    )[0]


def _teamwork(
    player: Any, all_alive: list, targets: list, w: list, movement_ctx: Any, tick: float
) -> list:
    """MECH-14: *w* on a map, raised for the enemies a teammate is taking down (Focus
    fire), for those the player knows to be nearly out of lives (SM5-03) and for those
    who threaten a teammate low on lives (Cover)."""
    if movement_ctx is None:
        return w
    w = engagement.focus_weights(player, targets, w, tick)
    w = boldness.finish_weights(player, targets, w, tick)
    return teammates.cover_weights(player, all_alive, targets, w, movement_ctx, tick)


def _priority_targets(targets: list, second: float) -> list:
    """Support-survival switch 1: the targets worth a shot. An enemy Medic is passed
    over while another enemy in sight is Active. A hider in sight is a target like
    any other (MECH-23 removed the pass-over of hiders). Keeps *targets*' order;
    never empties it."""
    others_active = any(t.role != "medic" and t.is_active_at(second) for t in targets)
    if others_active:
        targets = [t for t in targets if t.role != "medic"]
    return targets


def medic_passed_over(player: Any, enemies: list, target: Any, second: float) -> bool:
    """CAL-09: whether *target*, a Medic, is left alone because *player* has another
    Active enemy in sight (*enemies*, everyone it can see): the same priority as
    ``_priority_targets``, for a shot aimed at one known enemy."""
    return (
        support_survival.TARGET_PRIORITY
        and target.role == "medic"
        and any(
            e.role != "medic"
            and e.team_color != player.team_color
            and e.final_lives > 0
            and e.is_active_at(second)
            for e in enemies
        )
    )


def choose_resupply_target(
    player: Any,
    all_alive: list,
    second: float,
    movement_ctx: Any = None,
    *,
    los_filter: Callable[[Any, list, Any], list] | None = None,
) -> Any:
    """Return a teammate to resupply (lives or shots), or None.

    Prioritizes teammates with the greatest resource deficit, weighted by role.
    Returns None when all reachable teammates are at full resources.

    los_filter: callable(actor, candidates, movement_ctx) -> filtered_candidates.
    Falls back to same-zone filtering when not provided (a map-less round).
    """
    if los_filter is None:
        los_filter = lambda actor, candidates, ctx: [
            c for c in candidates if c.current_zone == actor.current_zone
        ]
    role_weights = {"commander": 5, "heavy": 8, "scout": 3, "medic": 1, "ammo": 6}
    teammates = los_filter(
        player,
        [
            p
            for p in all_alive
            if p.team_color == player.team_color
            and p is not player
            and p.final_lives > 0
            and (
                p.is_resupplyable_at(second)
                # CAL-03 rule 1: the second kind of a double.
                or support_survival.double_window_open(p, player, second)
            )
        ],
        movement_ctx,
    )
    # CAL-03 rule 8: a support holds a single nobody but it could give a double to.
    teammates = [
        t
        for t in teammates
        if support_survival.hold_allows(player, t, all_alive, second, movement_ctx)
        and not support_survival.has_enough_lives(t, player, movement_ctx)
    ]
    if not teammates:
        return None
    all_full = True
    tw = []
    for t in teammates:
        deficit = (
            (t.max_shots - t.final_shots)
            if player.role == "ammo"
            else (t.max_lives - t.final_lives)
        ) * 10
        if deficit > 0:
            all_full = False
        tw.append(role_weights.get(t.role, 1) * deficit)
    return None if all_full else random.choices(teammates, tw)[0]


def choose_zone_change(player, all_alive) -> int | None:
    """Return the zone index to move toward (0=red, 1=neutral, 2=blue), or None.

    Seeks an allied Medic when critically low on lives, or an Ammo when critically
    low on shots. Returns None when no reactive movement is warranted.
    """
    lives_critical = player.max_lives * 0.3
    shots_critical = player.max_shots * 0.3
    if player.final_lives <= lives_critical and player.role != "medic":
        medics = [
            p
            for p in all_alive
            if p.team_color == player.team_color and p.role == "medic"
        ]
        if medics and player.current_zone != medics[0].current_zone:
            return medics[0].current_zone
    elif player.final_shots <= shots_critical:
        ammos = [
            p
            for p in all_alive
            if p.team_color == player.team_color and p.role == "ammo"
        ]
        if ammos and player.current_zone != ammos[0].current_zone:
            return ammos[0].current_zone
    return None
