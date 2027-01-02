"""CAL-07: the Skill rating, one number for how good a player is overall.

It is the player's stats weighted by the skill areas in Kodama's talk "How to Improve
in SM5" (docs/lfstats-import.md). The hit roll adds the gap between the two players'
ratings, so awareness, positioning, communication and the rest decide fights as well
as accuracy and survival do. CAL-08: a better player also does more: hesitates less
before a shot, goes for missiles more often, and picks out an enemy Medic in sight.

Pure, Django-free.
"""

from __future__ import annotations

import random
from collections.abc import Mapping
from typing import Any

#: Each area's share of the rating, and the stats that are averaged for it.
SKILL_AREAS: dict[str, tuple[float, tuple[str, ...]]] = {
    "awareness": (
        0.35,
        ("player_awareness", "game_awareness", "resource_awareness", "decision_making"),
    ),
    "positioning": (0.25, ("positioning",)),
    "physical": (0.15, ("stamina", "speed", "flexibility")),
    "adaptability": (0.10, ("adaptability",)),
    "communication": (0.10, ("communication", "teamwork")),
    "mechanical": (0.05, ("accuracy", "survival", "special_usage")),
}

#: SM5-09: each area's share of the Overall rating. More awareness and less positioning
#: than the talk, which puts imported players closer to LFStats' order (ADR-0057).
OVERALL_SHARES: dict[str, float] = {
    "awareness": 0.50,
    "positioning": 0.10,
    "physical": 0.15,
    "adaptability": 0.10,
    "communication": 0.10,
    "mechanical": 0.05,
}

#: Those shares a stat at a time, out of ``WEIGHT_TOTAL``: whole numbers, so equal
#: stats give exactly that number and the database and the browser can repeat the sum.
WEIGHT_TOTAL: int = 1200
STAT_WEIGHTS: dict[str, int] = {
    stat: round(OVERALL_SHARES[area] * WEIGHT_TOTAL / len(stats))
    for area, (_, stats) in SKILL_AREAS.items()
    for stat in stats
}

#: Points of hit chance per point of rating gap. Chosen so simulated wins are about as
#: large as real ones (docs/lfstats-import.md "Skill rating").
SKILL_WEIGHT: float = 0.25

#: The rating of an average player at any Role.
AVERAGE_RATING: float = 50.0

#: Role -> (chance an average player passes up a shot it could take, how much each
#: point of rating takes off that chance). Commanders' ratings lie closest together,
#: so a point counts for more there.
HESITATION: dict[str, tuple[float, float]] = {
    "commander": (0.35, 0.05),
    "heavy": (0.45, 0.04),
    "scout": (0.15, 0.035),
    "ammo": (0.15, 0.045),
    "medic": (0.15, 0.03),
}
HESITATION_MAX: float = 0.9

#: This many points of rating double a player's pull toward a missile.
MISSILE_DOUBLING: float = 7.0

#: The chance to go for an Active enemy Medic in sight, at an average rating and per
#: point above it. An average player leaves it to the normal target pick.
MEDIC_HUNT_BASE: float = -0.05
MEDIC_HUNT_PER_POINT: float = 0.03
MEDIC_HUNT_MAX: float = 0.9


def skill_rating(player: Any) -> float:
    """*player*'s 0-100 Skill rating; a stat it does not carry counts as 50."""
    return sum(
        share * sum(getattr(player, stat, 50) for stat in stats) / len(stats)
        for share, stats in SKILL_AREAS.values()
    )


def overall_rating(stats: Mapping[str, float]) -> float:
    """SM5-09: the Overall rating of a mapping of *stats*. A stat outside the six
    areas does not count."""
    total = sum(weight * stats[stat] for stat, weight in STAT_WEIGHTS.items())
    return total / WEIGHT_TOTAL


def skill_edge(attacker: Any, defender: Any) -> float:
    """What the rating gap adds to *attacker*'s hit chance on *defender*."""
    return SKILL_WEIGHT * (skill_rating(attacker) - skill_rating(defender))


def hesitation_chance(player: Any) -> float:
    """The chance *player* passes up a shot it could take (0 to ``HESITATION_MAX``)."""
    base, per_point = HESITATION.get(player.role, (0.0, 0.0))
    chance = base - per_point * (skill_rating(player) - AVERAGE_RATING)
    return max(0.0, min(HESITATION_MAX, chance))


def hesitates(player: Any) -> bool:
    """Roll *player*'s hesitation. Always one draw, whatever the chance."""
    return random.random() < hesitation_chance(player)


def missile_weight(player: Any, base: int) -> int:
    """*base*, a missile's action weight, scaled by *player*'s rating."""
    return round(
        base * 2 ** ((skill_rating(player) - AVERAGE_RATING) / MISSILE_DOUBLING)
    )


def medic_hunt_chance(player: Any) -> float:
    """The chance *player* goes for an Active enemy Medic it can see."""
    chance = MEDIC_HUNT_BASE + MEDIC_HUNT_PER_POINT * (
        skill_rating(player) - AVERAGE_RATING
    )
    return max(0.0, min(MEDIC_HUNT_MAX, chance))
