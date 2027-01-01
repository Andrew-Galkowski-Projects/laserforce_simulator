"""MECH-28: when a player starts a **Lock**, and when it keeps it.

In the real logs 69% of Locks are on a player in its Reset window, who cannot shoot
back, and 65% of those become a Missile; on an Active target only 23% do. So, on map
rounds only:

- **The target** (``lock_target``): an enemy in its Reset window comes first. An Active
  one is Locked with ``ACTIVE_LOCK_CHANCE``; otherwise the player does not Lock.
- **The aim** (``aims``): a player whose Lock started on a target in its Reset window
  keeps it. It fires no Shot of any kind until the Missile leaves or something else ends
  the Lock, and stands still unless a step or two brings a target who slipped out of
  sight back into it (``sight_step``). A Lock on an Active target ends as before with the
  locker's next Shot.

A person's own player (``is_live``) decides both itself.
"""

from __future__ import annotations

import random
from typing import Any

#: Off, any Taggable enemy in sight is Locked and every Shot ends the shooter's Lock.
LOCK_LIKE_PLAYERS: bool = True

#: The chance that a player with only Active enemies in sight Locks one of them.
ACTIVE_LOCK_CHANCE: float = 0.3

#: How far, in seconds of walking, a player steps to keep its target in sight.
FOLLOW_SECONDS: float = 0.5


def lock_target(targets: list, tick: float, movement_ctx: Any) -> Any | None:
    """Who of *targets* (Taggable, in sight) to Lock, or None."""
    if not targets:
        return None
    if not LOCK_LIKE_PLAYERS or movement_ctx is None:
        return random.choice(targets)
    downed = [p for p in targets if not p.is_active_at(tick)]
    if downed:
        return random.choice(downed)
    return random.choice(targets) if random.random() < ACTIVE_LOCK_CHANCE else None


def keeps(locker: Any, target: Any, tick: float, movement_ctx: Any) -> bool:
    """Whether a Lock starting now is one *locker* will keep."""
    return (
        LOCK_LIKE_PLAYERS
        and movement_ctx is not None
        and not locker.is_live
        and not target.is_active_at(tick)
    )


def aims(player: Any, ctx: Any) -> bool:
    """Whether *player* is holding its aim on a Lock it keeps."""
    lock = ctx.missile_locks.get(player.player_id)
    return lock is not None and lock.kept


def sight_step(
    player: Any, target: Any, reach: int, movement_ctx: Any
) -> tuple[int, int] | None:
    """The nearest cell within *reach* steps from which *player* sees *target* again,
    or None: it still does, or no cell that near does."""
    here = (player.cell_row, player.cell_col)
    there = (target.cell_row, target.cell_col)
    if movement_ctx.can_see(here, there):
        return None
    walk = movement_ctx.walk_distances(here, limit=reach)
    near = [c for c in walk if c != here and movement_ctx.can_see(c, there)]
    return min(near, key=lambda c: (walk[c], c)) if near else None
