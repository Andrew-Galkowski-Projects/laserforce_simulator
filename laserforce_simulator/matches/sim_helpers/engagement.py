"""Engagement switches (CAL-02, spec #563, 2026-11-08).

The sim's players tagged and were tagged far less than the arena's (287 Tags a
round against 403 over the 128 Internationals 2026 Test games). One reason was
one-sided: a tagged player learned nothing from the Hit, so it stood blind while
the attacker alone knew where its enemy was. The switch below gives the defender
the same sighting a real player gets from the flash and the direction of the shot.

It also holds MECH-08's Early shot constants.

Pure Python, no imports. Read at call time (``engagement.DEFENDER_LEARNS_ATTACKER``,
never ``from ... import``), so a probe or a test can flip it with ``monkeypatch``
or ``patch.object``. Off, the engine is exactly as it was.
"""

from __future__ import annotations

#: CAL-02 decision 12 (D4): at every Hit on a map, after the attacker's memory
#: write and call-out (``shot.resolve_shot``, phase 7), the attacker is written
#: into the defender's memory (cell, role, status, as any sighting through
#: ``round_loop._update_player_memory``) and the defender rolls its own call-out
#: (``_broadcast_communication``). The defender's draws come after the attacker's,
#: so a map-less round, which writes no memory on a Hit, draws nothing new.
#: Measured on the 128 Test games (one round, seed 42): Tags a round 288 -> 299,
#: times tagged Commander 28.7 -> 31.3. Off, only the attacker learns the
#: defender's cell.
DEFENDER_LEARNS_ATTACKER: bool = True

#: MECH-08: a player waiting on a Downed enemy in sight may fire before the enemy is
#: Taggable again (an **Early shot**): the Shot is spent and always misses. It can
#: happen only in the last ``EARLY_SHOT_TICKS`` of the Not-targetable window, on a
#: tag roll with nobody Taggable to shoot. 0 turns it off, with no RNG drawn.
EARLY_SHOT_TICKS: int = 2
#: The chance of an Early shot a tick at game_awareness 0; it falls in a straight
#: line to 0 at 100 (``early_shot_chance``).
EARLY_SHOT_MAX: float = 0.5


def early_shot_chance(game_awareness: float) -> float:
    """MECH-08: the chance a tick that a waiting player misjudges the timing."""
    return EARLY_SHOT_MAX * max(0.0, 1.0 - game_awareness / 100.0)
