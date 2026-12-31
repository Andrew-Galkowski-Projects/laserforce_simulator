"""CAL-18: home arena advantage.

A player whose home site is the arena's site knows the place: where to stand, where
enemies come from, what to do next. Their aim is no better. Sized on LFstats events
where the teams were mixed, so a strong local team cannot be mistaken for a home
advantage (docs/lfstats-import.md "Home arena").

Pure, Django-free, no RNG. No effect in an arena without a site or in a map-less Round.
"""

from __future__ import annotations

#: The stats that knowing the arena helps.
HOME_STATS: tuple[str, ...] = (
    "player_awareness",
    "game_awareness",
    "decision_making",
    "positioning",
)
#: Points a home player gains on each. 0 turns the rule off.
HOME_BONUS: int = 2

#: Generated players and the LFstats import name some sites differently.
_SAME_SITE: dict[str, str] = {
    "new york": "syracuse",
    "invasion": "san marcos",
    "saint george": "st george",
    "auckland wairau": "auckland",
}


def _site_key(site: str) -> str:
    key = site.strip().casefold()
    return _SAME_SITE.get(key, key)


def is_home(home_site: str, arena_site: str) -> bool:
    """Whether a player from *home_site* is at home in an arena at *arena_site*."""
    return bool(arena_site.strip()) and _site_key(home_site) == _site_key(arena_site)


def home_stats(
    stats: dict[str, int], home_site: str, arena_site: str
) -> dict[str, int]:
    """*stats* as the player has them in an arena at *arena_site*: a home player's
    ``HOME_STATS`` are higher, up to 100."""
    if not is_home(home_site, arena_site):
        return stats
    return {
        s: min(100, v + HOME_BONUS) if s in HOME_STATS else v for s, v in stats.items()
    }
