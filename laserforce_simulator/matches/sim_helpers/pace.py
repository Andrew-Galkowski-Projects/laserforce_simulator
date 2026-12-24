"""Pace: whether a player sprints or jogs to its Goal cell (SM5-08).

A sprint moves at full speed and takes in less: each tick it moves, the player may
miss what it sees (``SPRINT_BLIND_CHANCE``). A jog moves at ``JOG_SPEED`` of full
speed with full awareness. The right pace is a jog while the player knows of a
threat (``PlayerState.known_threats``) and a sprint otherwise; ``game_awareness``
is the chance to read it right, and a wrong read picks the other one.

Only a committed goal has a choice. An override (a Resupply visit, a nuke reaction,
a Downed option, a Base run, a Board flip) is urgent and always a sprint. Stamina
plays no part yet (MECH-11). Pure Python; read the switch at call time.
"""

from __future__ import annotations

import random
from typing import Any

from .time_constants import GOAL_RECOMPUTE_PERIOD_TICKS

#: Off, every Advance is at full speed, sees everything and draws nothing.
PACE: bool = True
#: A jog's share of full speed (the talk's "about 60%").
JOG_SPEED: float = 0.6
#: The chance a tick that a sprinting player misses what it sees.
SPRINT_BLIND_CHANCE: float = 0.5


def choose_pace(player: Any, goal: tuple[int, int], tick: int) -> None:
    """Set ``player.is_jogging`` for this tick's Advance toward *goal*.

    One roll per committed goal, and at most one every
    ``GOAL_RECOMPUTE_PERIOD_TICKS``; no roll on an override goal or switched off.
    """
    committed = player._committed_goal
    if not PACE or committed is None or committed[0] != goal:
        player.is_jogging = False
        player._pace_goal = None
        return
    if player._pace_goal == goal or tick < player._pace_until:
        return
    reads_it = random.random() * 100 < player.game_awareness
    player.is_jogging = bool(player.known_threats) == reads_it
    player._pace_goal = goal
    player._pace_until = tick + GOAL_RECOMPUTE_PERIOD_TICKS


def misses_sightings(player: Any, tick: int) -> bool:
    """Whether *player* takes in nothing it sees this tick: it sprinted last tick
    and the roll says so. Draws only for a sprinter."""
    if not PACE or player._sprinted_at != tick - 1:
        return False
    return random.random() < SPRINT_BLIND_CHANCE
