"""CAL-07: the Skill rating, one number for how good a player is overall.

It is the player's stats weighted by the skill areas in Kodama's talk "How to Improve
in SM5" (docs/lfstats-import.md). The hit roll adds the gap between the two players'
ratings, so awareness, positioning, communication and the rest decide fights as well
as accuracy and survival do.

Pure, Django-free.
"""

from __future__ import annotations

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

#: Points of hit chance per point of rating gap. Chosen so simulated wins are about as
#: large as real ones (docs/lfstats-import.md "Skill rating").
SKILL_WEIGHT: float = 0.5


def skill_rating(player: Any) -> float:
    """*player*'s 0-100 Skill rating; a stat it does not carry counts as 50."""
    return sum(
        share * sum(getattr(player, stat, 50) for stat in stats) / len(stats)
        for share, stats in SKILL_AREAS.values()
    )


def skill_edge(attacker: Any, defender: Any) -> float:
    """What the rating gap adds to *attacker*'s hit chance on *defender*."""
    return SKILL_WEIGHT * (skill_rating(attacker) - skill_rating(defender))
