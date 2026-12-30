"""LIVE-01: a round one person plays, against and beside the simulator's own players.

A ``LiveRound`` is a normal round, stepped one tick at a time (``RoundRun``). From
``take_over`` on, one slot is moved and fired by a person; the other eleven are
the same AI every simulated Round uses. With nobody in a slot it plays exactly
the recorded Round of the same seed and rosters, so a person can drop into a
saved Round at any tick.

Pure Python: no ORM, so the browser can run it (LIVE-02). ``pack_map`` /
``unpack_map`` carry a ``MapContext`` there as JSON.
"""

from __future__ import annotations

import copy
import random
from collections.abc import Mapping, Sequence
from typing import Any

from .sim_helpers.combat import (
    _get_base_interaction,
    cancel_missile_lock,
)
from .sim_helpers.follow_rule import may_tag, record_step
from .sim_helpers.map_context import MapContext, zone_from_cell
from .sim_helpers.mechanics import same_target_barred
from .sim_helpers.pathfinding import build_movement_adjacency
from .sim_helpers.player_state import PlayerState
from .sim_helpers.time_constants import RESPAWN_TICKS, TICKS_PER_ROUND
from .simulation import BatchSimulator
from .simulation.entrypoints import _roster_from_snapshot

#: How long a called Medic or Ammo keeps coming (30 s).
CALL_TICKS = 60

#: Rows the person's screen does not use.
_QUIET_EVENTS = frozenset({"game_start", "board_flip", "base_run"})

_RESUPPLIES = frozenset({"resupply_lives", "resupply_ammo"})

Cell = tuple[int, int]


class LiveRound:
    """One round in play. ``run_to`` the moment to join, ``take_over`` a slot, then
    ``step`` once every half second with what the person did."""

    def __init__(
        self,
        red: Sequence[Mapping[str, Any]],
        blue: Sequence[Mapping[str, Any]],
        movement_ctx: MapContext,
        seed: int,
    ) -> None:
        """*red* and *blue* are the sides of a ``GameRound.roster_snapshot_json``."""
        self._sim = BatchSimulator()
        self._map = movement_ctx
        self._events: list[dict[str, Any]] = []
        self._sent = 0
        self.tick = 0
        self.over = False
        self.live: PlayerState | None = None
        self._call_until = -1
        self._called_from = 0  # the first event after the call
        self._stood: dict[str, Any] = {}  # where each player was a tick ago
        random.seed(seed)
        self._run = self._sim._begin_round(
            _roster_from_snapshot(list(red)),
            _roster_from_snapshot(list(blue)),
            self._events,
            movement_ctx,
        )

    @property
    def players(self) -> list[PlayerState]:
        """All twelve, red first."""
        return self._run.red_players + self._run.blue_players

    def run_to(self, tick: int) -> None:
        """Play on, with nobody in a slot, until *tick* is the next one."""
        while self.tick < tick and not self.over:
            self._advance()
        self._sent = len(self._events)

    def save(self) -> tuple[LiveRound, Any]:
        """This moment, to ``load`` as often as wanted. The map is shared, not copied."""
        return copy.deepcopy(self, {id(self._map): self._map}), random.getstate()

    @staticmethod
    def load(saved: tuple[LiveRound, Any]) -> LiveRound:
        """A round that plays on from *saved*, and leaves *saved* as it was."""
        live, rng_state = saved
        random.setstate(rng_state)
        return live.save()[0]

    def take_over(self, tag_id: str) -> PlayerState:
        """Hand the slot *tag_id* (``"red_scout_1"``) to the person, as it stands.

        Raises ``ValueError`` for an unknown or eliminated player, or a second one.
        """
        player = next((p for p in self.players if p.tag_id == tag_id), None)
        if player is None or player.final_lives <= 0 or self.live is not None:
            raise ValueError(f"cannot take over {tag_id!r}")
        ctx = self._run.ctx
        cancel_missile_lock(ctx, player, self.tick, "retarget")
        for pending in (ctx.pending_reactions, ctx.pending_followups):
            pending[:] = [shot for shot in pending if shot.attacker is not player]
        player.is_live = True
        player.is_hiding = player.is_holding = player.is_jogging = False
        player.last_chosen_action = ""
        player.flip = player.base_run = None
        self.live = player
        return player

    def step(self, action: Mapping[str, Any] | None = None) -> dict[str, Any]:
        """Play one tick with the person's *action*; the frame to draw next.

        Every key of *action* is optional: ``path`` (the cells walked, last one
        standing), ``shots`` (one entry a Shot: the enemy's ``tag_id``, or ``None``
        for a miss), ``resupply`` (a teammate's ``tag_id``, as Medic or Ammo),
        ``lock`` (the enemy the missile is held on), ``base`` / ``special`` /
        ``call`` (true to capture, to use the special, to ask for a Resupply).
        """
        if not self.over:
            self._act(action or {})
            self._advance()
        return self.frame()

    def frame(self) -> dict[str, Any]:
        """The state after the last tick and the events since the last frame."""
        fresh = self._events[self._sent :]
        self._sent = len(self._events)
        fuses = {n.player.tag_id: n.complete_time for n in self._run.pending_nukes}
        locks = {
            lock.attacker.tag_id: lock.defender.tag_id
            for lock in self._run.ctx.missile_locks.values()
        }
        return {
            "tick": self.tick,
            "over": self.over,
            "players": [self._player_row(p, fuses, locks) for p in self.players],
            "base": self._base_in_reach(),
            "called": sorted(p.role for p in self.players if p.called_by is not None),
            "events": [
                _event_row(e) for e in fresh if e["event_type"] not in _QUIET_EVENTS
            ],
        }

    # ------------------------------------------------------------------ #

    def _advance(self) -> None:
        self._stood = {p.tag_id: (p.cell_row, p.cell_col) for p in self.players}
        self.over = self._sim._step_round(self._run, self.tick)
        self._run.live_plans = []
        self.tick += 1
        if self.tick >= TICKS_PER_ROUND:
            self.over = True
        if self.over:
            self._sim._finish_round(self._run)

    def _act(self, action: Mapping[str, Any]) -> None:
        """Turn *action* into the plans the tick loop resolves."""
        me = self.live
        self._run.live_plans = []
        if me is None or me.final_lives <= 0:
            return
        self._walk(me, [(int(r), int(c)) for r, c in action.get("path") or []])
        by_tag: dict[Any, PlayerState] = {
            p.tag_id: p for p in self.players if p.final_lives > 0
        }
        plans = self._run.live_plans
        for tag_id in action.get("shots") or []:
            target = by_tag.get(tag_id)
            if target is not None and target.team_color != me.team_color:
                plans.append(
                    {"type": "tag", "actor": me, "target": target, "aimed": True}
                )
            else:
                self._miss(me)
        mate = by_tag.get(action.get("resupply"))
        if mate is not None and me.role in ("medic", "ammo"):
            if mate is not me and mate.team_color == me.team_color:
                kind = "resupply_ammo" if me.role == "ammo" else "resupply_lives"
                plans.append({"type": kind, "actor": me, "target": mate})
        held = by_tag.get(action.get("lock"))
        if held is not None and held.team_color != me.team_color:
            plans.append({"type": "missile", "actor": me, "target": held})
        elif me.player_id in self._run.ctx.missile_locks:
            cancel_missile_lock(self._run.ctx, me, self.tick, "retarget")
        if action.get("base"):
            base_id = self._base_in_reach()
            if base_id is not None:
                plans.append(
                    {
                        "type": "capture_base",
                        "actor": me,
                        "base_id": base_id,
                        "movement_ctx": self._map,
                    }
                )
        if action.get("special"):
            plans.append({"type": "use_special", "actor": me})
        self._call(me, bool(action.get("call")))

    def _walk(self, me: PlayerState, path: list[Cell]) -> None:
        """Move *me* along *path*, whose cells off the floor are dropped."""
        path = [cell for cell in path if cell in self._map.adj]
        start: Any = (me.cell_row, me.cell_col)
        me._last_step_cells = path
        if not path or path[-1] == start:
            return
        me.cell_row, me.cell_col = path[-1]
        me.current_zone = zone_from_cell(*path[-1], self._map.spawn_cells)
        me.movement_trail.append((start, path[-1], self.tick))
        me.movement_routes.append([list(cell) for cell in path])
        living = [p for p in self.players if p.final_lives > 0]
        record_step(me, [start, *path], self.tick, living, self._map)

    def _miss(self, me: PlayerState) -> None:
        """A Shot at nobody: spent, and it ends a Lock, like any trigger pull."""
        if not me.is_active_at(self.tick) or (
            me.final_shots <= 0 and me.role != "ammo"
        ):
            return
        cancel_missile_lock(self._run.ctx, me, self.tick, "shot")
        if me.role != "ammo":
            me.final_shots -= 1
        me.last_shot_time = self.tick
        me.counters.shots_missed += 1

    def _needs(self, me: PlayerState, support: PlayerState) -> bool:
        if support.role == "ammo":
            return me.role != "ammo" and me.final_shots < me.max_shots
        return support.role == "medic" and me.final_lives < me.max_lives

    def _call(self, me: PlayerState, asked: bool) -> None:
        """Send the Medic and Ammo *me* needs over, until they came or 30 s passed."""
        supports = [
            p
            for p in self.players
            if p is not me and p.team_color == me.team_color and p.final_lives > 0
        ]
        if asked:
            self._call_until = self.tick + CALL_TICKS
            self._called_from = len(self._events)
            for support in supports:
                if support.role in ("medic", "ammo") and self._needs(me, support):
                    support.called_by = me
        for support in supports:
            if support.called_by is None:
                continue
            came = any(
                e["event_type"] in _RESUPPLIES
                and e["actor_id"] == support.player_id
                and e["target_id"] == me.player_id
                for e in self._events[self._called_from :]
            )
            if came or self.tick >= self._call_until:
                support.called_by = None
        if any(s.called_by is not None for s in supports):
            self._run.live_plans.append({"type": "request_resupply", "actor": me})

    def _base_in_reach(self) -> int | None:
        me = self.live
        if me is None or me.final_lives <= 0 or not me.is_active_at(self.tick):
            return None
        return _get_base_interaction(me, self._map)

    def _player_row(
        self,
        player: PlayerState,
        fuses: Mapping[str, float],
        locks: Mapping[str, str],
    ) -> dict[str, Any]:
        down = player.last_downed_time
        back = 0 if down is None else max(0, down + RESPAWN_TICKS - self.tick)
        cell = (player.cell_row, player.cell_col)
        # ``_last_step_cells`` outlives the tick it was walked in.
        moved = player.is_live or self._stood.get(player.tag_id, cell) != cell
        return {
            "id": player.player_id,
            "tag": player.tag_id,
            "cell": list(cell),
            "path": [list(c) for c in player._last_step_cells] if moved else [],
            "lives": player.final_lives,
            "shots": player.final_shots,
            "shields": player.shields,
            "sp": player.final_special,
            "missiles": player.final_missiles,
            "score": player.counters.points_scored,
            "tags": player.counters.tags_made,
            "reset": back,
            "rapid": player.role == "scout" and player.special_active_until > self.tick,
            "nuke": fuses.get(player.tag_id),
            "locking": locks.get(player.tag_id),
            "barred": self._barred(player),
        }

    def _barred(self, target: PlayerState) -> str | None:
        """The rule that keeps the person's Shot from tagging *target*: ``"chased"``
        (the Follow rule), ``"last"`` (the Same-target rule: they were the last to hit
        them) or ``None``. A Chase comes first: tagging someone else does not end it.
        """
        me = self.live
        if me is None or target.team_color == me.team_color:
            return None
        if not may_tag(me, target, self.tick):
            return "chased"
        return "last" if same_target_barred(me, target, self.tick) else None


def _event_row(event: Mapping[str, Any]) -> dict[str, Any]:
    meta = event.get("metadata") or {}
    row = {
        "type": event["event_type"],
        "tick": event["timestamp"],
        "actor": event["actor_id"],
        "target": event["target_id"],
        "points": event["points_awarded"],
    }
    for key in ("amount", "reason", "base_type", "elimination_action", "fires_at"):
        if key in meta:
            row[key] = meta[key]
    return row


def pack_map(ctx: MapContext) -> dict[str, Any]:
    """*ctx* as JSON values. Each cell's sight set is a list of runs over the grid,
    read row by row: a gap, a length, a gap, ... (a tenth of the raw size)."""
    zones = ctx.zone_data or []
    cols = len(zones[0]) if zones else 0

    def index(key: str) -> int:
        row, col = key.split(",")
        return int(row) * cols + int(col)

    def runs(keys: frozenset[str]) -> list[int]:
        out: list[int] = []
        end = 0
        for i in sorted(map(index, keys)):
            if out and i == end:
                out[-1] += 1
            else:
                out += [i - end, 1]
            end = i + 1
        return out

    return {
        "zones": zones,
        "sight": {k: runs(v) for k, v in (ctx.sight_data or {}).items()},
        "base_sight": {k: sorted(v) for k, v in ctx.base_sight_data.items()},
        "spawn_cells": ctx.spawn_cells,
        "spawn_pools": ctx.team_spawn_pools,
        "high_los_cells": ctx.high_los_cells,
        "strong_spots": ctx.strong_spots,
        "wall_meta": ctx.wall_meta,
        "elevation": ctx.elevation_grid,
        "feet_per_square": ctx.feet_per_square,
    }


def unpack_map(data: Mapping[str, Any]) -> MapContext:
    """The ``MapContext`` *data* was packed from."""
    zones = data["zones"]
    cols = len(zones[0])
    keys = [f"{i // cols},{i % cols}" for i in range(len(zones) * cols)]

    def cells(runs: list[int]) -> frozenset[str]:
        out: list[str] = []
        at = 0
        for gap, length in zip(runs[::2], runs[1::2]):
            out += keys[at + gap : at + gap + length]
            at += gap + length
        return frozenset(out)

    def pairs(rows: Sequence[Sequence[int]]) -> list[Cell]:
        return [(r, c) for r, c in rows]

    sight = {k: cells(v) for k, v in data["sight"].items()}
    return MapContext(
        adj=build_movement_adjacency(zones),
        spawn_cells={k: (v[0], v[1]) for k, v in data["spawn_cells"].items()},
        zone_data=zones,
        sight_data=sight,
        base_sight_data={k: frozenset(v) for k, v in data["base_sight"].items()},
        cell_los_counts={k: len(v) for k, v in sight.items()},
        high_los_cells=pairs(data["high_los_cells"]),
        strong_spots=pairs(data["strong_spots"]),
        wall_meta=data["wall_meta"],
        team_spawn_pools={k: pairs(v) for k, v in data["spawn_pools"].items()},
        elevation_grid=data["elevation"],
        feet_per_square=data["feet_per_square"],
    )
