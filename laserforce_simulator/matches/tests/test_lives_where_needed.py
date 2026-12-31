"""CAL-13: a Medic's lives go to whoever needs them (``support_survival.ENOUGH_LIVES_SHARE``,
``VISIT_LIVES_SHARE``). In-memory ``PlayerState`` on an open grid; no draw here has more
than one outcome.
"""

from __future__ import annotations

import math

import pytest

from matches.sim_helpers import resupply_visit, support_survival
from matches.sim_helpers.combat import attempt_resupply
from matches.sim_helpers.map_context import MapContext
from matches.sim_helpers.mechanics import choose_resupply_target
from matches.sim_helpers.player_state import PlayerState
from matches.sim_helpers.resupply_queue import resolve_resupply_requests
from matches.sim_helpers.round_context import RoundContext
from matches.sim_helpers.support_survival import Visit
from matches.tests.test_support_survival import (
    _all_visible,
    _grid_map,
    _player,
)

NOW = 500


def _above(player: PlayerState, share: float) -> PlayerState:
    """*player* one life above *share* of its cap."""
    player.final_lives = math.floor(share * player.max_lives) + 1
    return player


def _pick(
    supporter: PlayerState, teammate: PlayerState, ctx: MapContext | None
) -> PlayerState | None:
    return choose_resupply_target(
        supporter, [supporter, teammate], NOW, ctx, los_filter=_all_visible
    )


@pytest.fixture(autouse=True)
def no_hold(monkeypatch: pytest.MonkeyPatch) -> None:
    """Rule 8's HOLD (no singles where a double could be given) is another test's."""
    monkeypatch.setattr(support_survival, "hold_allows", lambda *a: True)


class TestTheMedicTopsUpNobody:
    SHARE = support_survival.ENOUGH_LIVES_SHARE

    def test_an_ammo_above_the_share_gets_nothing(self) -> None:
        ammo = _above(_player("ammo"), self.SHARE)
        assert ammo.final_lives < ammo.max_lives
        assert _pick(_player("medic"), ammo, _grid_map()) is None

    def test_an_ammo_at_the_share_gets_lives(self) -> None:
        ammo = _player("ammo")
        ammo.final_lives = math.floor(self.SHARE * ammo.max_lives)
        assert _pick(_player("medic"), ammo, _grid_map()) is ammo

    def test_nor_does_a_visitor_there_for_shots(self) -> None:
        heavy = _above(_player("heavy"), self.SHARE)
        heavy.visit = Visit(phase="at", started=NOW - 10)
        assert _pick(_player("medic"), heavy, _grid_map()) is None

    def test_the_ammo_still_gives_shots(self) -> None:
        heavy = _above(_player("heavy"), self.SHARE)
        heavy.final_shots = 1
        assert _pick(_player("ammo"), heavy, _grid_map()) is heavy

    def test_a_map_less_round_is_unchanged(self) -> None:
        ammo = _above(_player("ammo"), self.SHARE)
        assert _pick(_player("medic"), ammo, None) is ammo


class TestTheMedicHalfOfADouble:
    SHARE = support_survival.ENOUGH_LIVES_SHARE

    def _visit(self, lives: int, first: str = "ammo") -> tuple[PlayerState, int, int]:
        """A Commander on a visit with *lives* and few shots gets a single from
        *first*, with the partner in sight: it, and its lives and shots before."""
        here, there, third = (0, 0), (0, 2), (2, 0)
        cells = {f"{r},{c}" for r, c in (here, there, third)}
        ctx = _grid_map(sight={c: cells - {c} for c in cells})
        commander = _player("commander", cell_row=0, cell_col=0, final_lives=lives)
        commander.final_shots = 5
        commander.visit = Visit(phase="at", started=NOW - 10, arrived=NOW - 5)
        medic = _player("medic", cell_row=0, cell_col=2)
        ammo = _player("ammo", cell_row=2, cell_col=0)
        round_ctx = RoundContext(all_alive=[commander, medic, ammo], movement_ctx=ctx)
        giver = ammo if first == "ammo" else medic
        attempt_resupply(giver, commander, NOW, ctx=round_ctx)
        return commander, lives, 5

    def test_a_commander_with_plenty_gets_shots_alone(self) -> None:
        above = math.floor(self.SHARE * 30) + 1
        commander, lives, shots = self._visit(above)
        assert commander.final_shots > shots
        assert commander.final_lives == lives

    def test_a_commander_at_the_share_gets_the_double(self) -> None:
        commander, lives, shots = self._visit(math.floor(self.SHARE * 30))
        assert commander.final_shots > shots
        assert commander.final_lives > lives

    def test_the_ammo_half_always_follows(self) -> None:
        above = math.floor(self.SHARE * 30) + 1
        commander, _, shots = self._visit(above, first="medic")
        assert commander.final_shots > shots


class TestARequest:
    """``resupply_queue.resolve_resupply_requests``, with only the Medic in sight."""

    def _ask(self, lives: int, **fields: bool) -> PlayerState:
        ctx = _grid_map(sight={"0,0": {"0,2"}, "0,2": {"0,0"}})
        heavy = _player("heavy", cell_row=0, cell_col=0, final_lives=lives)
        for name, value in fields.items():
            setattr(heavy, name, value)
        medic = _player("medic", cell_row=0, cell_col=2)
        alive = [heavy, medic]
        resolve_resupply_requests(
            [heavy],
            alive,
            NOW,
            ctx,
            ctx=RoundContext(all_alive=alive, movement_ctx=ctx),
        )
        return heavy

    LIMIT = math.floor(support_survival.ENOUGH_LIVES_SHARE * 20)

    def test_with_few_lives_is_answered(self) -> None:
        assert self._ask(self.LIMIT).final_lives > self.LIMIT

    def test_with_enough_is_not(self) -> None:
        assert self._ask(self.LIMIT + 1).final_lives == self.LIMIT + 1

    def test_a_person_playing_is_always_answered(self) -> None:
        assert self._ask(self.LIMIT + 1, is_live=True).final_lives > self.LIMIT + 1


class TestAScoutComesBackSooner:
    def _starts(self, role: str, lives_share: float, shots_share: float = 1.0) -> bool:
        player = _player(role, cell_row=0, cell_col=0)
        player.final_lives = math.floor(lives_share * player.max_lives)
        player.final_shots = math.floor(shots_share * player.max_shots)
        medic = _player("medic", cell_row=10, cell_col=10)
        ammo = _player("ammo", cell_row=10, cell_col=8)
        resupply_visit.visit_step(player, [player, medic, ammo], _grid_map(), NOW)
        return player.visit is not None

    def test_at_its_lives_share(self) -> None:
        assert self._starts("scout", support_survival.VISIT_LIVES_SHARE["scout"])

    def test_not_one_life_above(self) -> None:
        one = 1 / 30
        assert not self._starts(
            "scout", support_survival.VISIT_LIVES_SHARE["scout"] + one
        )

    def test_shots_keep_the_old_share(self) -> None:
        assert not self._starts("scout", 1.0, 0.5)

    @pytest.mark.parametrize("role", ["commander", "heavy"])
    def test_the_others_keep_their_share(self, role: str) -> None:
        assert not self._starts(role, 0.5)
