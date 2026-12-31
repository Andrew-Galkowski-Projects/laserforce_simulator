"""SM5-05: how a player copes with losing (``adaptability``).

On a map, while the score players last heard says their team is behind, a player who
does not adapt shoots worse and decides less sharply. The further behind, the worse;
from ``STEADY`` adaptability on a player holds steady.

Pure, Django-free, no RNG. Map-less rounds never reach it.
"""

from __future__ import annotations

from typing import Any

#: Adaptability from which a player is not bothered by losing: an average player.
STEADY: int = 50
#: This many points behind is as bad as it gets.
FULL_DEFICIT: int = 5000
#: What a player with no adaptability loses then: points of hit chance ...
HIT_COST: float = 15.0
#: ... and this share of its ``decision_making``. 0 and 0 turn the rule off.
DECISION_COST: float = 0.5


def strain(player: Any) -> float:
    """0 (steady) to 1 (rattled), by how far behind *player*'s team was at the last
    score broadcast. 0 for a person playing (LIVE-01), who brings their own nerves."""
    heard = player.score_broadcast_state
    behind = heard.get("winning_team") not in (None, "tied", player.team_color)
    if not behind or player.is_live:
        return 0.0
    weakness = max(0.0, 1.0 - player.adaptability / STEADY)
    return weakness * min(1.0, heard.get("margin", 0) / FULL_DEFICIT)


def hit_cost(attacker: Any, movement_ctx: Any) -> float:
    """What *attacker*'s strain takes off the hit roll."""
    return 0.0 if movement_ctx is None else HIT_COST * strain(attacker)


def decision_making(player: Any, movement_ctx: Any) -> int:
    """*player*'s ``decision_making`` as it chooses its next Action."""
    if movement_ctx is None:
        return getattr(player, "decision_making", 50)
    return round(player.decision_making * (1.0 - DECISION_COST * strain(player)))
