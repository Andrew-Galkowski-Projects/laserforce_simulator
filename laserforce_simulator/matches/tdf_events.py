"""IMPORT-01: a parsed ``.tdf`` game as Event log rows and totals (spec #630 D4 - D9).

Pure: no Django. ``build_round_record`` gives rows in the ``EventLog`` 7-key
shape, so the same writers, Highlights and Playback read them as they read a
Simulated round's.

The log records each counter change as its own line, apart from the event that
caused it. Every change is attached to one event row, and the rows are then read
in order, so a row's metadata holds the values after it and the last row holds
the log's own end values. Two kinds of row the log has no code for are added: a
nuke cancellation and an Elimination.
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, NamedTuple

from .sim_helpers.player_counters import PlayerCounters
from .sim_helpers.role_constants import SPECIAL_COST
from .sim_helpers.time_constants import LOCK_TICKS
from .tdf_parser import (
    MS_PER_TICK,
    ROLE_BY_CODE,
    Counter,
    Side,
    TdfChange,
    TdfEntity,
    TdfGame,
    TdfState,
)

#: How far a counter change can be from the event that caused it.
_NEAR_MS = 50
#: A real log writes a player's end record this long after the last life went.
_END_RECORD_DELAY_MS = 2000

_SP_MAX = 99
_NUKE_POINTS = 500
_MISSILE_POINTS = 500

_TAG_CODES = frozenset({"0205", "0206"})
_MISSILE_CODES = frozenset({"0301", "0303", "0304", "0306"})
_NUKE_ARMED, _DETONATION, _BASE_AWARD = "0404", "0405", "0B03"
_BASE_IDS: dict[Side | None, int] = {"red": 13, "blue": 14, None: 15}
_ACTIVE, _DOWN, _RESET = "0", "3", "2"

#: Codes whose row type depends on nothing else.
_SIMPLE_TYPES = {
    "0201": "miss",
    "0202": "miss",
    "0203": "base_hit",
    "0204": "base_capture",
    "0301": "missile_miss",
    "0303": "base_capture",
    "0304": "missile_miss",
    "0306": "missiled",
    "0400": "special",
    "0404": "special",
    "0405": "special",
    "0500": "resupply_ammo",
    "0502": "resupply_lives",
    "0510": "special",
    "0512": "special",
    "0600": "penalty",
    "0B03": "base_capture",
}
_NEEDS_TARGET = frozenset({"0205", "0206", "0300", "0306", "0500", "0502"})
_ACTIVATIONS = frozenset({"0400", "0404", "0510", "0512"})

#: Role -> its ``PlayerRoundState.tag_id`` offset within a Side (a Side's third
#: and later Scouts share the second Scout's).
_TAG_IDS = {"commander": 1, "heavy": 2, "scout": 3, "ammo": 5, "medic": 6}
_BLUE_TAG_IDS = 6


class PlayerRef(NamedTuple):
    """The Player an entity became."""

    id: int
    name: str


@dataclass
class PlayerTotals:
    """What one ``PlayerRoundState`` row stores."""

    side: Side
    role: str
    starting_lives: int
    starting_shots: int
    starting_missiles: int
    final_lives: int = 0
    final_shots: int = 0
    final_missiles: int = 0
    final_special: int = 0
    medic_hits: int = 0
    neutral_base_destroyed: bool = False
    opposing_base_destroyed: bool = False
    eliminated_at: int | None = None
    ticks_active: int = 0
    ticks_not_targetable: int = 0
    ticks_reset_window: int = 0
    specific_tags: dict[str, dict[str, int]] = field(default_factory=dict)
    counters: PlayerCounters = field(default_factory=PlayerCounters)


@dataclass
class RoundRecord:
    """The rows and totals of one game; ``totals`` is keyed by entity id."""

    duration_ticks: int
    rows: list[dict[str, Any]]
    totals: dict[str, PlayerTotals]

    def eliminated_at(self, side: Side) -> int | None:
        """The tick a Side lost its last player, or ``None`` while one is left."""
        ticks = [t.eliminated_at for t in self.totals.values() if t.side == side]
        gone = [t for t in ticks if t is not None]
        return max(gone) if len(gone) == len(ticks) else None


@dataclass
class _Row:
    """An event on its way to a log row. ``code`` is empty for an added row."""

    ms: int
    code: str
    event_type: str
    actor: str
    target: str | None = None
    base: str | None = None
    extras: dict[str, Any] = field(default_factory=dict)
    changes: list[TdfChange] = field(default_factory=list)
    downs: list[str] = field(default_factory=list)

    @property
    def tick(self) -> int:
        return self.ms // MS_PER_TICK


@dataclass
class _Running:
    """One player's values after the rows read so far; ``None`` is unknown."""

    lives: int | None
    shots: int | None
    missiles: int
    score: int = 0
    sp: int = 0

    def apply(self, change: TdfChange) -> None:
        setattr(self, change.counter, change.new)


def build_round_record(
    game: TdfGame,
    players: Mapping[str, PlayerRef],
    starting_resources: Mapping[str, Mapping[str, int]],
) -> RoundRecord:
    """Turn ``game`` into Event log rows and per-player totals.

    ``players`` maps every player entity to its Player. ``starting_resources``
    is ``BatchSimulator.ROLE_STARTING_RESOURCES``, used where the log does not
    record a player's opening values.
    """
    return _Builder(game, players, starting_resources).build()


class _Builder:
    def __init__(
        self,
        game: TdfGame,
        players: Mapping[str, PlayerRef],
        starting_resources: Mapping[str, Mapping[str, int]],
    ) -> None:
        self.game = game
        self.refs = players
        self.entities: dict[str, TdfEntity] = {e.id: e for e in game.players}
        self.duration = game.end_ms // MS_PER_TICK
        self.states: dict[str, list[TdfState]] = defaultdict(list)
        for state in game.states:
            if state.entity in self.entities:
                self.states[state.entity].append(state)
        self.counts_missiles = not any(c.counter == "missiles" for c in game.changes)
        #: Only a match file records special points; a .tdf's are worked out.
        self.counts_sp = not any(c.counter == "sp" for c in game.changes)
        self.totals = self._opening_totals(starting_resources)
        self.running = {
            pid: _Running(
                lives=t.starting_lives if game.has_counters else None,
                shots=t.starting_shots if game.has_counters else None,
                missiles=t.starting_missiles,
            )
            for pid, t in self.totals.items()
        }

    def build(self) -> RoundRecord:
        rows = self._event_rows()
        _attach(self.game, rows, set(self.entities))
        self._time_locks(rows)
        rows = self._add_eliminations(rows)
        rows = self._add_nuke_ends(rows)
        out = [self._log_row(row) for row in rows]
        self._finish_totals()
        return RoundRecord(self.duration, out, self.totals)

    # -- opening ------------------------------------------------------------

    def _opening_totals(
        self, starting_resources: Mapping[str, Mapping[str, int]]
    ) -> dict[str, PlayerTotals]:
        first: dict[tuple[str, Counter], int] = {}
        for c in self.game.changes:
            first.setdefault((c.entity, c.counter), c.new - c.delta)
        totals = {}
        for pid, entity in self.entities.items():
            role = ROLE_BY_CODE[entity.role_code]
            usual = starting_resources[role]
            totals[pid] = PlayerTotals(
                side=self.game.sides[entity.team],
                role=role,
                starting_lives=first.get((pid, "lives"), usual["lives"]),
                starting_shots=first.get((pid, "shots"), usual["shots"]),
                starting_missiles=first.get((pid, "missiles"), usual["missiles"]),
            )
        return totals

    # -- the log's events ---------------------------------------------------

    def _event_rows(self) -> list[_Row]:
        """The events that become rows, in time order (the file's within a ms)."""
        rows = []
        for ev in sorted(self.game.events, key=lambda e: e.ms):
            if ev.actor not in self.entities:
                continue
            target = ev.target if ev.target in self.entities else None
            if target is None and ev.code in _NEEDS_TARGET:
                continue
            event_type = self._event_type(ev.code, ev.actor, target)
            if event_type is None:
                continue
            base = ev.target if target is None else None
            rows.append(_Row(ev.ms, ev.code, event_type, ev.actor, target, base))
        return rows

    def _event_type(self, code: str, actor: str, target: str | None) -> str | None:
        if code in _TAG_CODES and target is not None:
            return "tag" if self._are_enemies(actor, target) else "team_hit"
        if code == "0300":
            return "locking"
        return _SIMPLE_TYPES.get(code)

    def _are_enemies(self, a: str, b: str) -> bool:
        return self.totals[a].side != self.totals[b].side

    @staticmethod
    def _time_locks(rows: list[_Row]) -> None:
        """Give each lock the ticks to its launch, else the usual lock length."""
        open_locks: dict[str, _Row] = {}
        for row in rows:
            if row.event_type == "locking":
                row.extras["lock_ticks"] = LOCK_TICKS
                open_locks[row.actor] = row
            elif row.code in _MISSILE_CODES:
                lock = open_locks.pop(row.actor, None)
                if lock is not None and lock.target == row.target:
                    lock.extras["lock_ticks"] = row.tick - lock.tick

    # -- added rows ---------------------------------------------------------

    def _add_nuke_ends(self, rows: list[_Row]) -> list[_Row]:
        """Say when each activated nuke ended, adding a row for a cancellation."""
        cancels = []
        # Read backwards, so each activation knows its player's next one and the
        # first detonation after it.
        next_armed: dict[str, int] = {}
        next_detonation: dict[str, _Row] = {}
        never = self.game.end_ms + 1
        for row in reversed(rows):
            if row.code == _DETONATION:
                next_detonation[row.actor] = row
            if row.code != _NUKE_ARMED:
                continue
            until = next_armed.get(row.actor, never)
            next_armed[row.actor] = row.ms
            fired = next_detonation.get(row.actor)
            if fired is not None and fired.ms >= until:
                fired = None
            downs = (
                s.ms
                for s in self.states[row.actor]
                if s.state == _DOWN and row.ms < s.ms < until
            )
            down_ms = None if fired is not None else next(downs, None)
            if fired is not None:
                row.extras["fires_at"] = fired.tick
            elif down_ms is not None:
                cancel = _Row(down_ms, "", "nuke_cancelled", row.actor)
                row.extras["fires_at"] = cancel.tick
                cancels.append(cancel)
            else:
                row.extras["fires_at"] = self.duration + 1
        # Stable: a cancellation follows the rows already at its moment.
        return sorted([*rows, *reversed(cancels)], key=lambda r: r.ms)

    def _add_eliminations(self, rows: list[_Row]) -> list[_Row]:
        """Put each Elimination right after the hit that took the last life."""
        after: dict[int, list[_Row]] = defaultdict(list)
        unhit = []
        for pid, end in self.game.ends.items():
            if pid not in self.entities or end.code != "04":
                continue
            hit = self._last_hit(rows, pid, end.ms)
            if hit is None:
                row = _Row(end.ms, "", "elimination", pid, pid)
                unhit.append(row)
            else:
                source = rows[hit]
                row = _Row(source.ms, "", "elimination", source.actor, pid)
                actions = {"0306": "missile", _DETONATION: "nuke"}
                row.extras["elimination_action"] = actions.get(source.code, "tag")
                after[hit].append(row)
            self.totals[pid].eliminated_at = row.tick
        placed = []
        for i, row in enumerate(rows):
            placed.append(row)
            placed.extend(after[i])
        return sorted([*placed, *unhit], key=lambda r: r.ms)

    def _last_hit(self, rows: list[_Row], pid: str, end_ms: int) -> int | None:
        """The index of the hit that took ``pid``'s last life, if there was one.

        Recorded lives say when that was. Without them it is the end record's
        time less its delay, which keeps out a nuke that fell in between.
        """
        zeros = [
            c.ms
            for c in self.game.changes
            if c.entity == pid and c.counter == "lives" and c.new == 0 and c.delta < 0
        ]
        gone_ms = zeros[-1] if zeros else end_ms - _END_RECORD_DELAY_MS
        hits = [i for i, row in enumerate(rows) if self._is_hit_on(row, pid)]
        in_time = [i for i in hits if rows[i].ms <= gone_ms + _NEAR_MS]
        late = [i for i in hits if rows[i].ms <= end_ms]
        return max(in_time or late, default=None)

    def _is_hit_on(self, row: _Row, pid: str) -> bool:
        if row.code == _DETONATION:
            return self._are_enemies(row.actor, pid)
        return row.code in ("0206", "0306") and row.target == pid

    # -- the log rows -------------------------------------------------------

    def _log_row(self, row: _Row) -> dict[str, Any]:
        """Apply one row to the running values and totals, and write it out."""
        points = sum(
            c.delta
            for c in row.changes
            if c.entity == row.actor and c.counter == "score"
        )
        for change in row.changes:
            self.running[change.entity].apply(change)
        self._count(row)
        if row.event_type == "special":
            points = _NUKE_POINTS if row.code == _DETONATION else 0
        return {
            "event_type": row.event_type,
            "actor_id": self.refs[row.actor].id,
            "target_id": self.refs[row.target].id if row.target else None,
            "timestamp": row.tick,
            "points_awarded": points,
            "description": self._description(row),
            "metadata": self._metadata(row),
        }

    def _count(self, row: _Row) -> None:
        """Fold one row into its players' totals and SP."""
        actor, now = self.totals[row.actor], self.running[row.actor]
        counters = actor.counters
        target = self.totals[row.target] if row.target else None
        if row.code in _MISSILE_CODES and self.counts_missiles:
            now.missiles -= 1
        if row.event_type == "tag" and target is not None:
            target.counters.times_tagged += 1
            if self._state_before(row) == _RESET:
                target.counters.times_tagged_in_reset_window += 1
            counters.tags_made += 1
            _count_tag(actor, target)
            self._earn(row.actor, 1)
        elif row.event_type == "team_hit" and target is not None:
            _count_tag(actor, target)
        elif row.event_type == "miss":
            counters.shots_missed += 1
        elif row.event_type == "missiled" and target is not None:
            counters.missiles_landed += 1
            counters.missile_points += _MISSILE_POINTS
            target.counters.times_missiled += 1
            if target.side != actor.side:
                self._earn(row.actor, 2)
        elif row.event_type == "base_capture":
            if self._base_side(row) is None:
                actor.neutral_base_destroyed = True
            else:
                actor.opposing_base_destroyed = True
            if row.code != _BASE_AWARD:
                self._earn(row.actor, 5)
        elif row.event_type in ("resupply_ammo", "resupply_lives"):
            counters.resupplies_given += 1
        elif row.event_type == "nuke_cancelled":
            counters.own_specials_cancelled += 1
        self._count_special(row)

    def _count_special(self, row: _Row) -> None:
        """An activation's SP cost, and the lives a detonation took."""
        actor, now = self.totals[row.actor], self.running[row.actor]
        if row.code in _ACTIVATIONS:
            actor.counters.specials_used += 1
            if self.counts_sp:
                now.sp = max(0, now.sp - SPECIAL_COST.get(actor.role, 0))
        if row.code == _DETONATION:
            for c in row.changes:
                if c.counter == "lives" and self._are_enemies(row.actor, c.entity):
                    lost = max(0, -c.delta)
                    self.totals[c.entity].counters.lives_lost_to_nukes += lost

    def _earn(self, pid: str, sp: int) -> None:
        if self.counts_sp and self.totals[pid].role != "heavy":
            now = self.running[pid]
            now.sp = min(_SP_MAX, now.sp + sp)

    def _state_before(self, row: _Row) -> str:
        """The target's state as ``row`` hit it (a Down it caused comes after)."""
        states = self.states[row.target] if row.target else []
        earlier = [s.state for s in states if s.ms < row.ms]
        return earlier[-1] if earlier else _ACTIVE

    def _base_side(self, row: _Row) -> Side | None:
        return self.game.side_of(row.base) if row.base else None

    def _metadata(self, row: _Row) -> dict[str, Any]:
        now = self.running[row.actor]
        meta: dict[str, Any] = {
            "actor_role": self.totals[row.actor].role,
            "actor_shots": now.shots,
            "actor_lives": now.lives,
            "actor_points": now.score,
            "actor_missiles": now.missiles,
            "sp": now.sp,
        }
        if row.target:
            other = self.running[row.target]
            meta |= {
                "target_role": self.totals[row.target].role,
                "target_shots": other.shots,
                "target_lives": other.lives,
                "target_points": other.score,
                "target_missiles": other.missiles,
            }
        if row.event_type == "missiled" and row.target:
            meta["result"] = "hit"
            meta["friendly_fire"] = not self._are_enemies(row.actor, row.target)
        if row.event_type in ("base_hit", "base_capture"):
            meta["base_id"] = _BASE_IDS[self._base_side(row)]
        if row.code == _BASE_AWARD:
            meta["awarded"] = True
        if row.code in ("0204", "0303"):
            meta["shots_remaining"] = now.shots
        others = self._others(row)
        if others or row.code == _DETONATION:
            meta["targets"] = others
        if row.downs:
            meta["downs"] = [self.refs[pid].id for pid in row.downs]
        return meta | row.extras

    def _others(self, row: _Row) -> list[dict[str, Any]]:
        """The new values of each changed player who is not the actor or target."""
        changed = dict.fromkeys([c.entity for c in row.changes] + row.downs)
        return [
            {
                "pid": self.refs[pid].id,
                "name": self.refs[pid].name,
                "lives": self.running[pid].lives,
                "shots": self.running[pid].shots,
                "points": self.running[pid].score,
                "missiles": self.running[pid].missiles,
            }
            for pid in changed
            if pid not in (row.actor, row.target)
        ]

    def _description(self, row: _Row) -> str:
        """The Simulator's wording where it has the event."""
        actor = self.refs[row.actor].name
        target = self.refs[row.target].name if row.target else ""
        base = "neutral" if self._base_side(row) is None else "opposing"
        match row.event_type:
            case "tag":
                return f"{actor} tags {target}"
            case "team_hit":
                return f"{actor} hits teammate {target}"
            case "miss":
                return f"{actor} misses"
            case "base_hit":
                return f"{actor} hits {base} base"
            case "base_capture" if row.code == _BASE_AWARD:
                return f"{actor} awarded {base} base"
            case "base_capture":
                return f"{actor} captures base {base}"
            case "locking":
                return f"{actor} locks on {target}"
            case "missiled":
                return f"{actor} hits {target} with missile"
            case "missile_miss":
                return f"{actor} misses {target or 'a base'} with missile"
            case "resupply_ammo":
                return f"{actor} resupplies {target}"
            case "resupply_lives":
                return f"{actor} heals {target}"
            case "penalty":
                return f"{actor} is penalized"
            case "nuke_cancelled":
                return f"{actor} nuke cancelled"
            case "elimination":
                return self._elimination_text(row, actor, target)
        # ``playback._special_kind`` recognises the first two by these words.
        return {
            "0400": f"{actor} activates rapid fire",
            "0404": f"{actor} activates nuke",
            "0405": f"{actor} nuke detonates",
            "0510": f"{actor} team ammo special",
            "0512": f"{actor} team heal special",
        }[row.code]

    @staticmethod
    def _elimination_text(row: _Row, actor: str, target: str) -> str:
        match row.extras.get("elimination_action"):
            case "missile":
                return f"{target} eliminated by missile from {actor}"
            case "nuke":
                return f"{target} eliminated by nuke"
            case "tag":
                return f"{target} eliminated by {actor}"
        return f"{target} eliminated"

    # -- closing ------------------------------------------------------------

    def _finish_totals(self) -> None:
        for pid, totals in self.totals.items():
            now = self.running[pid]
            end, stats = self.game.ends.get(pid), self.game.stats.get(pid)
            totals.counters.points_scored = end.score if end else now.score
            totals.final_lives = stats.lives_left if stats else now.lives or 0
            totals.final_shots = stats.shots_left if stats else now.shots or 0
            if stats:
                totals.medic_hits = stats.medic_hits
                totals.counters.medic_lives_removed_from_nuke = stats.medic_lives_nuked
            totals.final_missiles = max(0, now.missiles)
            totals.final_special = now.sp
            self._time_states(pid, totals)

    def _time_states(self, pid: str, totals: PlayerTotals) -> None:
        """Ticks spent Active, not targetable and resettable, while in the game."""
        until = self.duration if totals.eliminated_at is None else totals.eliminated_at
        spent = {_ACTIVE: 0, _DOWN: 0, _RESET: 0}
        since, state = 0, _ACTIVE
        for ms, _entity, new in [
            *self.states[pid],
            TdfState(until * MS_PER_TICK, pid, ""),
        ]:
            tick = min(ms // MS_PER_TICK, until)
            spent[state] = spent.get(state, 0) + tick - since
            since, state = tick, new
        totals.ticks_active = spent[_ACTIVE]
        totals.ticks_not_targetable = spent[_DOWN]
        totals.ticks_reset_window = spent[_RESET]


def _count_tag(actor: PlayerTotals, target: PlayerTotals) -> None:
    key = str(_tag_id(target))
    actor.specific_tags.setdefault(key, {"tags": 0})["tags"] += 1


def _tag_id(player: PlayerTotals) -> int:
    offset = _BLUE_TAG_IDS if player.side == "blue" else 0
    return _TAG_IDS[player.role] + offset


def _attach(game: TdfGame, rows: list[_Row], players: set[str]) -> None:
    """Give every counter change and every Down to the row that caused it.

    A row of the player it happened to, within ``_NEAR_MS``, comes first; then
    any row that near; then the nearest row. One player's changes of one kind
    keep their order, so the values read off the rows only move forward.
    """
    if not rows:
        return
    times = [row.ms for row in rows]
    everyone = range(len(rows))
    own_rows: dict[str, list[int]] = defaultdict(list)
    for i, row in enumerate(rows):
        for pid in {row.actor, row.target or row.actor}:
            own_rows[pid].append(i)
    last: dict[tuple[str, str], int] = {}

    def nearest(among: Sequence[int], lowest: int, ms: int) -> list[int]:
        """The rows of ``among``, from ``lowest`` on, that can be nearest to
        ``ms``: the first two at the closest time before it, and the next two
        after it. The second is for when the first already has a change of this
        kind."""
        start = bisect_left(among, lowest)
        split = bisect_right(among, ms, lo=start, key=times.__getitem__)
        found = [*among[split : split + 2]]
        if split > start:
            closest = times[among[split - 1]]
            at = bisect_left(among, closest, lo=start, key=times.__getitem__)
            found += among[at : min(at + 2, split)]
        return found

    def place(ms: int, pid: str, kind: str) -> _Row:
        before = last.get((pid, kind))
        lowest = before or 0

        def rank(i: int) -> tuple[bool, int, bool, int]:
            away = abs(times[i] - ms)
            own = away <= _NEAR_MS and pid in (rows[i].actor, rows[i].target)
            return (not own, away, i == before, i)

        beyond = bisect_right(times, ms + _NEAR_MS)
        if max(lowest, bisect_left(times, ms - _NEAR_MS)) < beyond:
            among = nearest(own_rows[pid], lowest, ms) + nearest(everyone, lowest, ms)
        else:
            # With no row near, the nearest is one of the two around the gap.
            around = (beyond - 1, beyond)
            among = [i for i in around if lowest <= i < len(rows)] or [lowest]
        best = last[pid, kind] = min(among, key=rank)
        return rows[best]

    for change in game.changes:
        if change.entity in players and change.delta != 0:
            row = place(change.ms, change.entity, change.counter)
            row.changes.append(change)
    for state in game.states:
        if state.entity in players and state.state == _DOWN:
            row = place(state.ms, state.entity, "down")
            if state.entity not in row.downs:
                row.downs.append(state.entity)
