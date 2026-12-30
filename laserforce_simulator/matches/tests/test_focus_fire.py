"""MECH-14: Focus fire and call-outs of news (``sim_helpers.engagement``)."""

from __future__ import annotations

import pytest

from matches.sim_helpers import engagement
from matches.sim_helpers.player_state import PlayerState
from matches.simulation.round_loop import _broadcast_communication
from matches.tests.test_downed_option import _ps

NOW = 100


def _heavy_hit_by(tag: str | None, ago: int = 1) -> tuple[PlayerState, PlayerState]:
    """A red Scout and a blue Heavy with a shield gone, hit by *tag*."""
    heavy = _ps("blue_heavy", "blue", (7, 20), "heavy")
    heavy.shields = heavy.max_shields - 1
    heavy.last_hit_by, heavy.last_hit_time = tag, NOW - ago
    return _ps("red_scout_1", "red", (7, 10)), heavy


@pytest.mark.parametrize(
    "tag, ago, on",
    [
        ("red_scout_2", 1, True),
        ("red_scout_2", engagement.FOCUS_TICKS, True),
        ("red_scout_2", engagement.FOCUS_TICKS + 1, False),
        ("red_scout_1", 1, False),  # its own hit is no teammate's
        (None, 1, False),
    ],
)
def test_who_is_under_fire(tag: str | None, ago: int, on: bool) -> None:
    player, heavy = _heavy_hit_by(tag, ago)
    assert engagement.under_fire(player, heavy, NOW) is on


def test_a_full_pack_is_not_under_fire() -> None:
    player, heavy = _heavy_hit_by("red_scout_2")
    heavy.shields = heavy.max_shields
    assert not engagement.under_fire(player, heavy, NOW)


def test_the_weight_goes_on_the_enemy_under_fire() -> None:
    player, heavy = _heavy_hit_by("red_scout_2")
    other = _ps("blue_scout_1", "blue", (7, 5))
    weights = engagement.focus_weights(player, [other, heavy], [2, 2], NOW)
    assert weights == [2, 2 * engagement.FOCUS_WEIGHT]


def _call(monkeypatch: pytest.MonkeyPatch) -> set[str]:
    """What a mate hears from a caller who sees a downed Scout now and remembers a
    Heavy from before."""
    caller = _ps("red_scout_1", "red", (7, 10))
    mate = _ps("red_scout_2", "red", (7, 11))
    caller.player_memory = {
        "blue_heavy": {"cell": (1, 1), "timestamp": NOW - 40, "role": "heavy"},
        "blue_scout_1": {
            "cell": (7, 12),
            "timestamp": NOW,
            "role": "scout",
            "status": "downed",
        },
    }
    monkeypatch.setattr("random.random", lambda: 0.0)
    _broadcast_communication(caller, [caller, mate], None, NOW)
    return set(mate.player_memory)


def test_a_call_out_is_what_the_caller_sees_now(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert _call(monkeypatch) == {"blue_scout_1"}


def test_switched_off_the_old_heavy_comes_first(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(engagement, "CALL_OUT_NEWS", False)
    assert _call(monkeypatch) == {"blue_heavy"}
