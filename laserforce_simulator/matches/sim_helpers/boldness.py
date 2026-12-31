"""SM5-03: playing to your own lives and shots, and to the enemy's.

On a map a Commander, Heavy or Scout with plenty of lives and shots draws its Attack,
Control and Tag goals nearer the enemy Base, and one who is running out nearer its own
(``with_depth``); ``resource_awareness`` sets how strongly. It counts on a nuke when
the enemy Commander has not fired one for a while. And everyone rather shoots at an
enemy they know to be nearly out of lives (``finish_weights``).

Pure, Django-free, no RNG. Map-less rounds never reach it.
"""

from __future__ import annotations

from typing import Any, Callable, Optional, Sequence

from .follow_rule import Cell

#: Who plays forward or back; the supports have their own places.
BOLD_ROLES: frozenset[str] = frozenset({"commander", "heavy", "scout"})
#: At this share of the cap or less a player is as careful as it gets, and at this one
#: or more as bold.
CAREFUL_SHARE: float = 1 / 3
BOLD_SHARE: float = 2 / 3
#: What the depth is worth in a goal's value (0..1) at full boldness. 0 turns it off.
DEPTH_WEIGHT: float = 0.4
#: A player this careful or more does not search near the enemy Base.
STAY_BACK: float = -0.25
#: A living enemy Commander likely holds a nuke this long after its last one ...
NUKE_LIKELY_TICKS: int = 400
#: ... which would take this many lives.
NUKE_LIVES: int = 3

#: How much likelier a player shoots an enemy it knows to have at most
#: ``FINISH_LIVES`` lives. 1 turns it off.
FINISH_WEIGHT: float = 2.0
FINISH_LIVES: int = 3
#: How long it goes by the lives it noticed.
LIVES_KNOWN_TICKS: int = 60


def nuke_is_likely(player: Any, all_alive: list, tick: float) -> bool:
    """Whether the enemy Commander is alive and has had time to earn a nuke since its
    last one, or since the start."""
    if tick - (player.last_enemy_nuke or 0) < NUKE_LIKELY_TICKS:
        return False
    return any(
        p.role == "commander"
        and p.team_color != player.team_color
        and p.final_lives > 0
        for p in all_alive
    )


def boldness(player: Any, all_alive: list, tick: float) -> float:
    """From -1 (go back) to 1 (push), by the shorter of *player*'s lives and shots, as
    strongly as its ``resource_awareness`` says. 0 for a support."""
    if player.role not in BOLD_ROLES:
        return 0.0
    lives = player.final_lives
    if nuke_is_likely(player, all_alive, tick):
        lives -= NUKE_LIVES
    share = min(
        lives / max(1, player.max_lives),
        player.final_shots / max(1, player.max_shots),
    )
    middle = (CAREFUL_SHARE + BOLD_SHARE) / 2
    scaled = (share - middle) / (BOLD_SHARE - middle)
    return max(-1.0, min(1.0, scaled)) * player.resource_awareness / 100


def stays_back(player: Any, all_alive: list, tick: float) -> bool:
    """Whether *player* is too low to go looking for enemies it knows nothing of."""
    return DEPTH_WEIGHT > 0 and boldness(player, all_alive, tick) <= STAY_BACK


def _walk_from(base: Optional[Cell], movement_ctx: Any) -> Any:
    anchor = None if base is None else movement_ctx.on_main_floor(tuple(base))
    return None if anchor is None else movement_ctx.walk_row(anchor)


def depth_of(player: Any, movement_ctx: Any) -> Callable[[Cell], float]:
    """How far forward a cell is: 0 at *player*'s own Base, 1 at the enemy's, by the
    walk to each; 0.5 where the map cannot tell."""
    bases = movement_ctx.get_spawn_cells()
    enemy = "blue" if player.team_color == "red" else "red"
    own = _walk_from(bases.get(player.team_color), movement_ctx)
    other = _walk_from(bases.get(enemy), movement_ctx)
    index = movement_ctx.cell_index()

    def depth(cell: Cell) -> float:
        at = index.get(cell)
        if own is None or other is None or at is None:
            return 0.5
        home, away = int(own[at]), int(other[at])
        return home / (home + away) if home >= 0 and away >= 0 and home + away else 0.5

    return depth


def with_depth(
    player: Any,
    value_of: Callable[[Cell], float],
    all_alive: list,
    movement_ctx: Any,
    tick: float,
) -> Callable[[Cell], float]:
    """*value_of* a cell, raised in front of the middle and lowered behind it for a
    bold player, and the other way round for a careful one."""
    pull = DEPTH_WEIGHT * boldness(player, all_alive, tick)
    if not pull:
        return value_of
    depth = depth_of(player, movement_ctx)
    return lambda cell: value_of(cell) + pull * (2 * depth(cell) - 1)


def known_lives(player: Any, enemy: Any, tick: float) -> Optional[int]:
    """The lives *player* last noticed or heard *enemy* has, or None."""
    entry = player.player_memory.get(enemy.tag_id_key)
    if entry is None or entry.get("lives") is None:
        return None
    if tick - entry.get("lives_at", entry["timestamp"]) > LIVES_KNOWN_TICKS:
        return None
    return entry["lives"]


def finish_weights(
    player: Any, targets: list, weights: Sequence[float], tick: float
) -> list[float]:
    """*weights* of *targets* with ``FINISH_WEIGHT`` on the ones nearly out of lives, as
    far as *player* knows."""
    if FINISH_WEIGHT == 1:
        return list(weights)
    return [
        (
            w * FINISH_WEIGHT
            if (lives := known_lives(player, t, tick)) is not None
            and lives <= FINISH_LIVES
            else w
        )
        for t, w in zip(targets, weights)
    ]
