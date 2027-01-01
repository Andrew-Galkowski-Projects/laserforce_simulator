"""LIVE-01: a round people play, against and beside the simulator's own players.

A ``LiveRound`` is a normal round, stepped one tick at a time (``RoundRun``). From
``take_over`` on, a slot is moved and fired by a person; the others are the same AI
every simulated Round uses. LIVE-08: several people may each have a slot, in a
*shared* round, which checks what they claim and tells each only what they notice. With nobody in a slot it plays exactly
the recorded Round of the same seed and rosters, so a person can drop into a
saved Round at any tick.

Pure Python: no ORM, so the browser can run it (LIVE-02). ``pack_map`` /
``unpack_map`` carry a ``MapContext`` there as JSON.
"""

from __future__ import annotations

import copy
import math
import random
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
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
from .sim_helpers.score_calculator import simulated_mvp
from .sim_helpers.time_constants import RESPAWN_TICKS, TICKS_PER_ROUND
from .simulation import BatchSimulator
from .simulation.entrypoints import _roster_from_snapshot

#: How long a called Medic or Ammo keeps coming (30 s).
CALL_TICKS = 60

#: How a round stands before a side is wiped out, for an MVP score (LIVE-05).
_NO_WIPE = {"red_eliminated": False, "blue_eliminated": False, "eliminated_at": None}

#: Rows the person's screen does not use.
_QUIET_EVENTS = frozenset({"game_start", "board_flip", "base_run"})

_RESUPPLIES = frozenset({"resupply_lives", "resupply_ammo"})

#: LIVE-08, what a shared round accepts from a person: feet and Shots gained a tick,
#: and the most saved up, so a late message costs nobody their walk. A sprint is
#: 6.5 ft a tick; Shots leave 0.5 s apart (Heavy 1 s, rapid fire 0.15 s).
_FEET_A_TICK = 8.0
_FEET_SAVED = 16.0
_SHOTS_A_TICK = 1.0
_HEAVY_SHOTS_A_TICK = 0.5
_RAPID_SHOTS_A_TICK = 3.5
_SHOTS_SAVED = 2.0
#: A Shot counts if its target could be seen this many ticks ago or since: the
#: shooter's screen is that late.
_SEEN_TICKS = 2

#: How many feet away each thing is heard, as the page plays it.
_HEARD_FEET = {
    "tag": 55,
    "miss": 55,
    "resupply_lives": 32,
    "resupply_ammo": 32,
    "missiled": 90,
}
_STEPS_FEET = 20
#: What is heard and not seen is placed only to this many feet.
_VAGUE_FEET = 8

Cell = tuple[int, int]


@dataclass
class _Person:
    """A slot a person plays."""

    player: PlayerState
    call_until: int = -1
    called_from: int = 0  # the first event after the call
    feet: float = _FEET_SAVED
    shots: float = _SHOTS_SAVED


class LiveRound:
    """One round in play. ``run_to`` the moment to join, ``take_over`` a slot, then
    ``step`` once every half second with what the person did."""

    def __init__(
        self,
        red: Sequence[Mapping[str, Any]],
        blue: Sequence[Mapping[str, Any]],
        movement_ctx: MapContext,
        seed: int,
        *,
        shared: bool = False,
    ) -> None:
        """*red* and *blue* are the sides of a ``GameRound.roster_snapshot_json``.

        *shared* is a round on a server, for people who do not run it themselves.
        """
        self._sim = BatchSimulator()
        self._map = movement_ctx
        self._events: list[dict[str, Any]] = []
        self._sent = 0
        self.tick = 0
        self.over = False
        self.shared = shared
        self._result: dict[str, Any] = _NO_WIPE
        self._people: dict[str, _Person] = {}  # by tag_id
        self._stood: dict[str, Any] = {}  # where each player was a tick ago
        self._walks: list[dict[str, list[Cell]]] = []  # the last ticks' ways walked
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

        Raises ``ValueError`` for an unknown or eliminated player, one a person has
        already, or a second person in a round that is not *shared*.
        """
        player = next((p for p in self.players if p.tag_id == tag_id), None)
        full = tag_id in self._people or (self._people and not self.shared)
        if player is None or player.final_lives <= 0 or full:
            raise ValueError(f"cannot take over {tag_id!r}")
        ctx = self._run.ctx
        cancel_missile_lock(ctx, player, self.tick, "retarget")
        for pending in (ctx.pending_reactions, ctx.pending_followups):
            pending[:] = [shot for shot in pending if shot.attacker is not player]
        player.is_live = True
        player.is_hiding = player.is_holding = player.is_jogging = False
        player.last_chosen_action = ""
        player.flip = player.base_run = None
        self._people[tag_id] = _Person(player)
        return player

    def give_back(self, tag_id: str) -> None:
        """LIVE-08: the person left; the simulator plays the slot on as it stands."""
        person = self._people.pop(tag_id, None)
        if person is None:
            return
        player = person.player
        cancel_missile_lock(self._run.ctx, player, self.tick, "retarget")
        player.is_live = False
        # Goals and memories from before the person: it stands somewhere else now.
        player._committed_goal = None
        for other in self.players:
            if other.called_by is player:
                other.called_by = None

    def step(self, action: Mapping[str, Any] | None = None) -> dict[str, Any]:
        """Play one tick with the one person's *action*; the frame to draw next.

        Every key of *action* is optional: ``path`` (the cells walked, last one
        standing), ``shots`` (one entry a Shot: the enemy's ``tag_id``, or ``None``
        for a miss), ``resupply`` (a teammate's ``tag_id``, as Medic or Ammo),
        ``lock`` (the enemy the missile is held on), ``base`` / ``special`` /
        ``call`` (true to capture, to use the special, to ask for a Resupply).
        """
        self.play({tag_id: action or {} for tag_id in self._people})
        return self.frame()

    def play(self, actions: Mapping[str, Mapping[str, Any]]) -> None:
        """Play one tick with what each person did, by ``tag_id``. Someone with no
        action stands still. Ask ``frame`` for each person's answer."""
        self._sent = len(self._events)
        if self.over:
            return
        self._run.live_plans = []
        for tag_id, person in self._people.items():
            self._act(person, actions.get(tag_id) or {})
        self._advance()

    def frame(self, tag_id: str | None = None) -> dict[str, Any]:
        """The state after the last tick and what happened in it, for the person in
        *tag_id* (``None``: the only one). A *shared* round leaves out what that
        person can neither see nor hear (``_noticed``).
        """
        if tag_id is None:
            tag_id = next(iter(self._people), None)
        me = self._people[tag_id].player if tag_id in self._people else None
        fresh = self._events[self._sent :]
        fuses = {n.player.tag_id: n.complete_time for n in self._run.pending_nukes}
        locks = {
            lock.attacker.tag_id: lock.defender.tag_id
            for lock in self._run.ctx.missile_locks.values()
        }
        frame = {
            "tick": self.tick,
            "over": self.over,
            "players": [self._player_row(p, me, fuses, locks) for p in self.players],
            "base": None if me is None else self._base_in_reach(me),
            "mvp": self._mvp(me),
            "called": sorted(
                p.role for p in self.players if me is not None and p.called_by is me
            ),
            "events": [
                _event_row(e) for e in fresh if e["event_type"] not in _QUIET_EVENTS
            ],
        }
        return self._noticed(me, frame) if self.shared and me is not None else frame

    # ------------------------------------------------------------------ #

    def _advance(self) -> None:
        self._stood = {p.tag_id: (p.cell_row, p.cell_col) for p in self.players}
        self.over = self._sim._step_round(self._run, self.tick)
        self._run.live_plans = []
        if self.shared:
            now = {p.tag_id: self._way(p) for p in self.players}
            self._walks = [*self._walks[1 - _SEEN_TICKS :], now]
        self.tick += 1
        if self.tick >= TICKS_PER_ROUND:
            self.over = True
        if self.over:
            self._result = self._sim._finish_round(self._run)[0]

    def _act(self, person: _Person, action: Mapping[str, Any]) -> None:
        """Turn *action* into the plans the tick loop resolves."""
        me = person.player
        if me.final_lives <= 0:
            return
        path = [(int(r), int(c)) for r, c in action.get("path") or []]
        self._walk(me, self._walkable(person, path) if self.shared else path)
        by_tag: dict[Any, PlayerState] = {
            p.tag_id: p for p in self.players if p.final_lives > 0
        }
        plans = self._run.live_plans
        shots = list(action.get("shots") or [])
        if self.shared:
            shots = self._fireable(person, shots)
        for tag_id in shots:
            target = by_tag.get(tag_id)
            if target is not None and self.shared and not self._was_seen(me, target):
                target = None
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
            base_id = self._base_in_reach(me)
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
        self._call(person, bool(action.get("call")))

    # --- LIVE-08: a shared round takes nobody's word for it ----------------

    def _feet(self, a: Cell, b: Cell) -> float:
        return math.dist(a, b) * self._map.feet_per_square

    def _walkable(self, person: _Person, path: list[Cell]) -> list[Cell]:
        """*path* as far as a person could walk it by now, through no wall."""
        at: Any = (person.player.cell_row, person.player.cell_col)
        # Always room for one square, however large the map's squares are.
        most = max(_FEET_SAVED, 1.5 * self._map.feet_per_square)
        person.feet = min(most, person.feet + _FEET_A_TICK)
        done: list[Cell] = []
        for cell in path:
            feet = self._feet(at, cell)
            if feet > person.feet or not self._open_between(at, cell):
                break
            person.feet -= feet
            done.append(cell)
            at = cell
        return done

    def _fireable(self, person: _Person, shots: list[Any]) -> list[Any]:
        """The first of *shots*, as many as the phaser can have fired by now."""
        me = person.player
        rapid = me.role == "scout" and me.special_active_until > self.tick
        gain = (
            _RAPID_SHOTS_A_TICK
            if rapid
            else _HEAVY_SHOTS_A_TICK if me.role == "heavy" else _SHOTS_A_TICK
        )
        person.shots = min(max(_SHOTS_SAVED, 2 * gain), person.shots + gain)
        fired = shots[: int(person.shots)]
        person.shots -= len(fired)
        return fired

    def _open_between(self, a: Cell, b: Cell) -> bool:
        """Whether floor joins *a* and *b*, along one and then across: the page reports
        the square it is on, so a corner cut in one frame skips a square."""
        rows = range(min(a[0], b[0]), max(a[0], b[0]) + 1)
        cols = range(min(a[1], b[1]), max(a[1], b[1]) + 1)
        return any(
            all((r, col) in self._map.adj for r in rows)
            and all((row, c) in self._map.adj for c in cols)
            for row, col in ((a[0], b[1]), (b[0], a[1]))
        )

    def _way(self, player: PlayerState) -> list[Cell]:
        """The cells *player* was on in the last tick, where it stands last."""
        cell: Any = (player.cell_row, player.cell_col)
        start = self._stood.get(player.tag_id, cell)
        return (
            [start, *(tuple(c) for c in player._last_step_cells), cell]
            if (player.is_live or start != cell)
            else [cell]
        )

    def _sees(self, a: Cell, b: Cell) -> bool:
        """Whether *b* is in sight from *a*. The map does not list a square as in
        sight of itself."""
        return a == b or self._map.can_see(a, b)

    def _was_seen(self, me: PlayerState, target: PlayerState) -> bool:
        """Whether *me* can have had *target* in view on a screen a moment late."""
        mine: set[Any] = {(me.cell_row, me.cell_col), *map(tuple, me._last_step_cells)}
        theirs: set[Any] = {(target.cell_row, target.cell_col)}
        for walk in self._walks:
            mine.update(walk[me.tag_id])
            theirs.update(walk[target.tag_id])
        return any(self._sees(a, b) for a in mine for b in theirs)

    def _noticed(self, me: PlayerState, frame: dict[str, Any]) -> dict[str, Any]:
        """*frame* without what *me* cannot see or hear.

        A row out of sight has ``cell: None``, and of the rest only what everyone
        knows: the score, whether they are in, a burning nuke, a Lock on *me*. Sight
        is all round, not the cone: turning is quicker than a tick. An unseen event
        stays when it is about *me*, is for all to hear (no entry in ``_HEARD_FEET``)
        or is near enough; ``heard`` says roughly where.
        """
        here: Any = (me.cell_row, me.cell_col)
        # Around the corner they are about to turn.
        near = [here, *self._map.adj.get(here, ())]
        ways = {p.player_id: self._way(p) for p in self.players}
        seen = {me.player_id} | {
            player_id
            for player_id, way in ways.items()
            if any(self._sees(a, b) for a in near for b in way)
        }
        heard: list[dict[str, Any]] = []

        def hears(kind: str, player_id: int, feet: float) -> bool:
            at = ways[player_id][-1]
            if self._feet(here, at) > feet:
                return False
            heard.append({"type": kind, "cell": self._vague(at)})
            return True

        for row in frame["players"]:
            mine = row["id"] == me.player_id
            if not mine:
                row.update(shots=0, sp=0, missiles=0)
                if row["locking"] != me.tag_id:
                    row["locking"] = None
            if row["id"] in seen:
                continue
            if row["path"] and row["lives"] > 0:
                hears("steps", row["id"], _STEPS_FEET)
            row.update(cell=None, path=[], shields=0, reset=0, rapid=False)
            row["lives"] = min(row["lives"], 1)
        events = []
        for event in frame["events"]:
            both = {event["actor"], event["target"]}
            if me.player_id not in both and not both & seen:
                feet = _HEARD_FEET.get(event["type"])
                if feet is not None:
                    if event["actor"] in ways:
                        hears(event["type"], event["actor"], feet)
                    continue
            events.append(event)
        return {**frame, "events": events, "heard": heard}

    def _vague(self, cell: Cell) -> list[int]:
        step = max(1, round(_VAGUE_FEET / self._map.feet_per_square))
        return [n // step * step + step // 2 for n in cell]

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

    def _call(self, person: _Person, asked: bool) -> None:
        """Send the Medic and Ammo a person needs over, until they came or 30 s passed.
        One who is a person decides for themselves."""
        me = person.player
        supports = [
            p
            for p in self.players
            if p is not me
            and p.team_color == me.team_color
            and p.final_lives > 0
            and not p.is_live
        ]
        if asked:
            person.call_until = self.tick + CALL_TICKS
            person.called_from = len(self._events)
            for support in supports:
                if support.role in ("medic", "ammo") and self._needs(me, support):
                    support.called_by = me
        for support in supports:
            if support.called_by is not me:
                continue
            came = any(
                e["event_type"] in _RESUPPLIES
                and e["actor_id"] == support.player_id
                and e["target_id"] == me.player_id
                for e in self._events[person.called_from :]
            )
            if came or self.tick >= person.call_until:
                support.called_by = None
        if any(s.called_by is me for s in supports):
            self._run.live_plans.append({"type": "request_resupply", "actor": me})

    def _mvp(self, me: PlayerState | None) -> float | None:
        """LIVE-05: *me*'s MVP score for the whole round, once they are out or it is over."""
        if me is None or not (self.over or me.final_lives <= 0):
            return None
        return simulated_mvp(me, self._result)

    def _base_in_reach(self, me: PlayerState) -> int | None:
        if me.final_lives <= 0 or not me.is_active_at(self.tick):
            return None
        return _get_base_interaction(me, self._map)

    def _player_row(
        self,
        player: PlayerState,
        me: PlayerState | None,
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
            "barred": self._barred(me, player),
        }

    def _barred(self, me: PlayerState | None, target: PlayerState) -> str | None:
        """The rule that keeps *me*'s Shot from tagging *target*: ``"chased"``
        (the Follow rule), ``"last"`` (the Same-target rule: they were the last to hit
        them) or ``None``. A Chase comes first: tagging someone else does not end it.
        """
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
