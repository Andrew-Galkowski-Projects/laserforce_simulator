"""
Pure MVP scoring logic extracted from PlayerRoundState.get_mvp.

Accepts a PlayerRoundState instance (or any duck-typed equivalent that exposes
the same attributes) and returns the SM5 MVP float score.
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any, cast

from matches.sim_helpers.time_constants import TICK_SECONDS, TICKS_PER_ROUND

if TYPE_CHECKING:
    from matches.models import PlayerRoundState


def pack_accuracy(player_state: "PlayerRoundState") -> int:
    """Accuracy as LFStats counts it for MVP, an integer percentage: a Resupply is a
    shot that hit. ``get_accuracy`` (the scoreboard) counts only shots at players."""
    hits = player_state.tags_made + player_state.resupplies_given
    shots = hits + player_state.shots_missed
    return round(hits / shots * 100) if shots else 0


def mvp_components(player_state: "PlayerRoundState") -> dict[str, float]:
    """The parts of a player's **MVP score**, by component, unrounded.

    Only the components the player's role can earn are present, so a value may
    be 0. ``calculate_mvp`` is their sum: a rule changed here changes both.

    All attribute access is duck-typed so this works with both
    PlayerRoundState (ORM) and PlayerState (in-memory dataclass).

    A round from a match file keeps the parts the game itself scored
    (IMPORT-13), and those are used as they are.
    """
    ps = player_state
    recorded = getattr(ps, "recorded_card", None)
    if recorded is not None:
        return dict(recorded["mvp"])
    parts: dict[str, float] = {
        # Accuracy bonus, rounded up to nearest 0.5
        "accuracy": math.ceil(pack_accuracy(ps) * 0.1 * 2) / 2,
        "medic_hits": ps.final_medic_hits * 1,
        "enemy_nukes_cancelled": ps.enemy_nuke_cancels * 3,
        "ally_nukes_cancelled": -(ps.ally_nuke_cancels * 3),
        "times_missiled": -(ps.times_missiled * 1),
    }
    if ps.role != "medic" and ps.final_lives == 0:
        parts["eliminated"] = -1
    parts["elimination_bonus"] = _elimination_bonus(ps)
    parts.update(_role_components(ps))
    return parts


def _elimination_bonus(player_state: "PlayerRoundState") -> float:
    """What wiping out the other Side is worth to each player."""
    gr = player_state.game_round
    team_eliminated_opponent = (
        gr.blue_team_eliminated
        if player_state.team_color == "red"
        else gr.red_team_eliminated
    )
    if not team_eliminated_opponent:
        return 0
    # TIME-01: gr.eliminated_at is now in ticks. 4 base points for an
    # opponent wipe, +1 point per full minute the round ended early
    # beyond the first 3 minutes.  Constants converted to ticks:
    # 3 min = 360 ticks, 1 min = 120 ticks (1 tick = 0.5 s).
    ticks_per_minute = int(60 / TICK_SECONDS)  # 120
    three_min_ticks = 3 * ticks_per_minute  # 360
    time_remaining = TICKS_PER_ROUND - gr.eliminated_at
    extra_ticks_above_3_min = max(0, time_remaining - three_min_ticks)
    return 4 + extra_ticks_above_3_min / ticks_per_minute


def _role_components(player_state: "PlayerRoundState") -> dict[str, float]:
    """The components only this player's role earns."""
    ps = player_state
    if ps.role == "commander":
        return {
            "missiles_landed": ps.missiles_landed * 1,
            "nukes_detonated": max(0, ps.specials_used - ps.own_specials_cancelled),
            "score_bonus": max(0, ps.points_scored - 10_000) / 1000,
            "own_nukes_cancelled": -(ps.own_specials_cancelled * 1),
        }
    if ps.role == "heavy":
        return {
            "missiles_landed": ps.missiles_landed * 2,
            "score_bonus": max(0, ps.points_scored - 7_000) / 1000,
        }
    if ps.role == "scout":
        return {
            "three_hit_tags": _three_hit_tags(ps) * 0.2,
            "score_bonus": max(0, ps.points_scored - 6_000) / 1000,
        }
    if ps.role == "ammo":
        return {
            "ammo_boosts": ps.specials_used * 3,
            "score_bonus": max(0, ps.points_scored - 3_000) / 1000,
        }
    if ps.role == "medic":
        return {
            "life_boosts": ps.specials_used * 3,
            "survival_bonus": 2 if ps.final_lives > 0 else 0,
            "score_bonus": 2 * max(0, ps.points_scored - 2_000) / 1000,
        }
    return {}


def _three_hit_tags(player_state: "PlayerRoundState") -> int:
    """A Scout's Tags on the opposing Commander and Heavy."""
    by_target = getattr(player_state, "tags_by_target", None)
    if by_target is not None:  # LIVE-05: still in play, where there is no ORM
        enemy = "blue" if player_state.team_color == "red" else "red"
        return sum(by_target.get(f"{enemy}_{r}", 0) for r in ("commander", "heavy"))
    from matches.models import PlayerRoundState as PRS

    if player_state.team_color == "red":
        keys = (str(PRS.tag_id.blue_commander), str(PRS.tag_id.blue_heavy))
    else:
        keys = (str(PRS.tag_id.red_commander), str(PRS.tag_id.red_heavy))
    return sum(player_state.specific_tags.get(k, {}).get("tags", 0) for k in keys)


def stored_tags(tags_by_target: dict[str, int]) -> dict[str, dict[str, int]]:
    """``PlayerState.tags_by_target`` in the shape of ``PlayerRoundState.specific_tags``.

    The keys become the ``PlayerRoundState.tag_id`` numbers an Imported round
    stores too. A Side's third and later Scouts share the second Scout's.
    """
    from matches.models import PlayerRoundState as PRS

    ids = dict(zip(PRS.tag_id.names, PRS.tag_id.values))
    stored: dict[str, dict[str, int]] = {}
    for name, count in tags_by_target.items():
        known = name if name in ids else f"{name.split('_')[0]}_scout_2"
        entry = stored.setdefault(str(ids[known]), {"tags": 0})
        entry["tags"] += count
    return stored


def calculate_mvp(player_state: "PlayerRoundState") -> float:
    """Compute the SM5 MVP score for a player at the end of a round."""
    score = 0.0
    # Added one by one, not with sum(): since Python 3.12 that compensates for
    # float error, which could move a score that sits on a rounding edge.
    for points in mvp_components(player_state).values():
        score += points
    return round(score, 2)


class _RoundView:
    """The three ``GameRound`` fields ``calculate_mvp`` reads, from a round result."""

    def __init__(self, result: dict[str, Any]) -> None:
        self.red_team_eliminated = result["red_eliminated"]
        self.blue_team_eliminated = result["blue_eliminated"]
        self.eliminated_at = result["eliminated_at"]


class _MvpView:
    """A ``PlayerState`` seen through the ``PlayerRoundState`` names ``calculate_mvp`` reads."""

    def __init__(self, player_state: Any, result: dict[str, Any]) -> None:
        counters = player_state.counters
        self.role = player_state.role
        self.team_color = player_state.team_color
        self.final_lives = player_state.final_lives
        self.final_medic_hits = player_state.medic_hits
        self.tags_made = counters.tags_made
        self.shots_missed = counters.shots_missed
        self.resupplies_given = counters.resupplies_given
        self.enemy_nuke_cancels = counters.enemy_nuke_cancels
        self.ally_nuke_cancels = counters.ally_nuke_cancels
        self.times_missiled = counters.times_missiled
        self.missiles_landed = counters.missiles_landed
        self.specials_used = counters.specials_used
        self.own_specials_cancelled = counters.own_specials_cancelled
        self.points_scored = counters.points_scored
        self.tags_by_target = player_state.tags_by_target
        self.game_round = _RoundView(result)


def simulated_mvp(player_state: Any, result: dict[str, Any]) -> float:
    """The MVP score of a ``PlayerState``, without the ORM. Of *result*, a round's result
    from ``BatchSimulator._simulate_round``, only who was wiped out and when is read."""
    return calculate_mvp(cast(Any, _MvpView(player_state, result)))
