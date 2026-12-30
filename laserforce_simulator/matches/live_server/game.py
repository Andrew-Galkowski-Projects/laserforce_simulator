"""LIVE-08: one shared game, from the lobby to the end. No sockets and no clock: the
server hands it what people send and calls ``tick`` every half second.

People are *members*. A member may have a slot, one of the twelve; the simulator plays
every slot without one, and takes a slot back when its member leaves. Each member hears
only what their player notices (``LiveRound.frame`` of a shared round).
"""

from __future__ import annotations

import math
import random
import secrets
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any

from ..live_round import LiveRound, unpack_map
from .errors import GameError

#: Slots, and so the most people who play.
MAX_MEMBERS = 12
_NAME_LENGTH = 24
#: People who left and can still come back to their slot.
_MAX_AWAY = 24
#: Squares and Shots kept of one message, before the round's own limits.
_LONGEST_LIST = 60
#: How far from their square a member's reported spot may be, in feet.
_STRAY_FEET = 20

Message = dict[str, Any]


@dataclass
class Member:
    """Someone in the game."""

    id: int
    name: str
    #: Proves who they are when they come back after a lost connection.
    key: str
    slot: str | None = None
    connected: bool = True
    #: What they did since the last tick.
    action: dict[str, Any] = field(default_factory=dict)
    #: The number of their last message in ``action``, sent back with the frame.
    ack: int = 0
    #: Where they say they are: x, y in squares and the way they face.
    spot: tuple[float, float, float] | None = None
    #: Whose the results are (``shared_results.Owner``); without one, nobody keeps them.
    owner: dict[str, Any] | None = None
    #: The tick they got their slot and its counters then.
    since: tuple[int, dict[str, int]] | None = None


#: Of a result, by its field: the engine's counter.
_COUNTED = {
    "points": "points_scored",
    "tags": "tags_made",
    "shots_missed": "shots_missed",
    "times_tagged": "times_tagged",
}


class SharedGame:
    """One game and the people in it."""

    def __init__(self, setup: Mapping[str, Any], *, public: bool, seed: int) -> None:
        """*setup* is ``live_bundle.new_game_payload``."""
        self.setup = setup
        self.public = public
        self.seed = seed
        self.members: dict[int, Member] = {}
        self.host: int | None = None
        self.round: LiveRound | None = None
        self._map = unpack_map(setup["map"])
        self._dice: Any = None
        self._next_id = 1
        #: What each person did with each slot, by (member id, slot).
        self._done: dict[tuple[int, str], dict[str, Any]] = {}
        self.slots = {
            tag: player["id"] for tag, player in zip(_tags(setup), setup["players"])
        }

    # --- people -------------------------------------------------------------

    @property
    def present(self) -> list[Member]:
        return [m for m in self.members.values() if m.connected]

    @property
    def state(self) -> str:
        if self.round is None:
            return "lobby"
        return "over" if self.round.over else "playing"

    def join(self, name: str, owner: dict[str, Any] | None = None) -> Member:
        """A new member. The first one is the host."""
        if len(self.present) >= MAX_MEMBERS:
            raise GameError("This game is full.")
        away = [m.id for m in self.members.values() if not m.connected]
        for old in away[: max(0, len(away) - _MAX_AWAY)]:
            del self.members[old]
        member = Member(self._next_id, self._free_name(name), secrets.token_urlsafe(16))
        member.owner = owner
        self._next_id += 1
        self.members[member.id] = member
        if self.host is None:
            self.host = member.id
        return member

    def come_back(self, key: str) -> Member | None:
        """The member *key* belongs to, back in their slot if it is still free."""
        member = next(
            (m for m in self.members.values() if secrets.compare_digest(m.key, key)),
            None,
        )
        if member is None:
            return None
        slot, member.connected = member.slot, True
        member.slot = None
        if slot is not None:
            try:
                self.pick(member, slot)
            except GameError:
                pass  # someone else has it, or that player is out
        if self.host is None:
            self.host = member.id
        return member

    def leave(self, member: Member) -> None:
        """Lost or left: the simulator plays their slot, the next member hosts."""
        member.connected = False
        member.action = {}
        member.spot = None
        self._count(member)
        if self.round is not None and member.slot is not None:
            with self._own_dice():
                self.round.give_back(member.slot)
        if self.host == member.id:
            self.host = next((m.id for m in self.present), None)

    def pick(self, member: Member, slot: str | None) -> None:
        """Take *slot* (a ``tag_id``), or none. While playing too: that is a drop in."""
        if slot is not None and slot not in self.slots:
            raise GameError("There is no such player.")
        if slot is not None and slot == member.slot:
            return
        if any(m.slot == slot for m in self.present if m is not member and slot):
            raise GameError("Someone else has that player.")
        if self.round is not None:
            with self._own_dice():
                if slot is not None:
                    try:
                        self.round.take_over(slot)
                    except ValueError as exc:
                        raise GameError("That player is out.") from exc
                self._count(member)
                if member.slot is not None:
                    self.round.give_back(member.slot)
        member.slot = slot
        member.action, member.spot, member.ack = {}, None, 0
        self._count_from_now(member)

    def again(self, member: Member, seed: int) -> None:
        """Back to the lobby after a game, with the same people and another *seed*."""
        if member.id != self.host:
            raise GameError("Only the host can start another game.")
        if self.state != "over":
            raise GameError("This game is not over.")
        self.round, self.seed, self._done = None, seed, {}
        for other in self.members.values():
            other.action, other.spot, other.ack = {}, None, 0

    def start(self, member: Member) -> None:
        if member.id != self.host:
            raise GameError("Only the host can start the game.")
        if self.round is not None:
            raise GameError("The game has started.")
        if not any(m.slot for m in self.present):
            raise GameError("Nobody has picked a player.")
        self.round = LiveRound(
            self.setup["red"], self.setup["blue"], self._map, self.seed, shared=True
        )
        for other in self.present:
            if other.slot is not None:
                self.round.take_over(other.slot)
                self._count_from_now(other)
        self._dice = random.getstate()

    # --- play ---------------------------------------------------------------

    def act(self, member: Member, number: int, action: Mapping[str, Any]) -> None:
        """Adds to what *member* does in the coming tick."""
        if member.slot is None or self.round is None:
            return
        # Read all of it first: a message that makes no sense changes nothing.
        path = [(int(row), int(col)) for row, col in action.get("path") or []]
        shots = [_tag(shot) for shot in action.get("shots") or []]
        asked = {k: _tag(action[k]) for k in ("resupply", "lock") if k in action}
        waiting = member.action
        waiting["path"] = [*waiting.get("path", []), *path][:_LONGEST_LIST]
        waiting["shots"] = [*waiting.get("shots", []), *shots][:_LONGEST_LIST]
        waiting.update(asked)
        for key in ("base", "special", "call"):
            waiting[key] = bool(waiting.get(key) or action.get(key))
        member.ack = number

    def move(self, member: Member, x: float, y: float, heading: float) -> None:
        """Where *member* stands between two ticks, for the others to draw."""
        player = self._player(member)
        if player is None or not all(map(math.isfinite, (x, y, heading))):
            return
        off = math.dist((y, x), (player.cell_row + 0.5, player.cell_col + 0.5))
        if off * self._map.feet_per_square <= _STRAY_FEET:
            member.spot = (round(x, 2), round(y, 2), round(heading, 2))

    def tick(self) -> dict[int, Message]:
        """Half a second of play; what to send each member present."""
        if self.round is None or self.round.over:
            return {}
        with self._own_dice():
            self.round.play(
                {m.slot: m.action for m in self.present if m.slot is not None}
            )
        for member in self.present:
            # A lock is held until they let go; the rest is done.
            held = member.action.get("lock")
            member.action = {"lock": held} if held else {}
        return {m.id: self.frame(m) for m in self.present}

    def frame(self, member: Member) -> Message:
        """The last tick as *member* gets it. Without a slot: the score only."""
        assert self.round is not None
        if member.slot is None:
            return {
                "t": "watch",
                "tick": self.round.tick,
                "over": self.round.over,
                "score": self._score(),
            }
        return {"t": "frame", "ack": member.ack, "frame": self.round.frame(member.slot)}

    def moves(self) -> dict[int, Message]:
        """Between two ticks: where the people each member can see stand now."""
        here = [(m, self._player(m)) for m in self.present]
        out: dict[int, Message] = {}
        for member, me in here:
            if me is None:
                continue
            seen = [
                [player.player_id, *other.spot]
                for other, player in here
                if other is not member
                and player is not None
                and other.spot is not None
                and player.final_lives > 0
                and self._map.can_see(
                    (me.cell_row, me.cell_col), (player.cell_row, player.cell_col)
                )
            ]
            if seen:
                out[member.id] = {"t": "moves", "players": seen}
        return out

    # --- what is kept -------------------------------------------------------

    def record(self) -> dict[str, Any]:
        """The game and what each person did in it, for ``save_shared_game``."""
        assert self.round is not None
        for member in self.present:
            self._count(member)
        names = ("team_red_name", "team_blue_name", "arena_map_name")
        score = self._score()
        return {
            "game": {
                **{key: self.setup[key] for key in names},
                "red_points": score["red"],
                "blue_points": score["blue"],
                "finished": self.round.over,
            },
            "results": list(self._done.values()),
        }

    def _count_from_now(self, member: Member) -> None:
        player = self._player(member)
        member.since = None
        if self.round is not None and player is not None:
            member.since = (self.round.tick, _counted(player))

    def _count(self, member: Member) -> None:
        """Adds what *member* did with their slot so far to what they did before."""
        player = self._player(member)
        if self.round is None or player is None or member.since is None:
            return
        tick, before = member.since
        member.since = (self.round.tick, _counted(player))
        if member.owner is None or self.round.tick == tick:
            return
        about = next(
            p for p in self.setup["players"] if p["id"] == self.slots[player.tag_id]
        )
        done = self._done.setdefault(
            (member.id, player.tag_id),
            {
                "owner": member.owner,
                "name": member.name,
                "player_name": about["name"],
                "side": about["team"],
                "role": about["role"],
                "seconds": 0,
                **dict.fromkeys(_COUNTED, 0),
            },
        )
        done["seconds"] += (self.round.tick - tick) // 2
        for key, now in member.since[1].items():
            done[key] += now - before[key]

    def _score(self) -> dict[str, int]:
        assert self.round is not None
        points = {"red": 0, "blue": 0}
        for player in self.round.players:
            points[player.team_color] += player.counters.points_scored
        return points

    # --- what members are told ----------------------------------------------

    def about(self) -> Message:
        """The setup, less what would let a member work out the round: no stats."""
        keep = ("players", "bases", "team_red_name", "team_blue_name", "arena_map_name")
        arena = {k: self.setup["map"][k] for k in ("zones", "feet_per_square")}
        return {
            **{k: self.setup[k] for k in keep},
            "seed": None,
            "red": [],
            "blue": [],
            "map": arena,
        }

    def lobby(self) -> Message:
        """Who is here and who plays whom."""
        return {
            "t": "lobby",
            "state": self.state,
            "public": self.public,
            "host": self.host,
            "members": [
                {"id": m.id, "name": m.name, "slot": m.slot} for m in self.present
            ],
            "slots": self.slots,
        }

    # ------------------------------------------------------------------------

    def _player(self, member: Member) -> Any:
        if self.round is None or member.slot is None:
            return None
        return next(p for p in self.round.players if p.tag_id == member.slot)

    def _free_name(self, name: str) -> str:
        """*name*, tidied, with a number when someone here has it."""
        plain = " ".join(str(name).split())[:_NAME_LENGTH] or "Guest"
        taken = {m.name for m in self.present}
        tries = (plain, *(f"{plain} {n}" for n in range(2, MAX_MEMBERS + 2)))
        return next(n for n in tries if n not in taken)

    @contextmanager
    def _own_dice(self) -> Iterator[None]:
        """The engine rolls on the module-level ``random``; each game keeps its own."""
        random.setstate(self._dice)
        try:
            yield
        finally:
            self._dice = random.getstate()


def _counted(player: Any) -> dict[str, int]:
    return {key: getattr(player.counters, name) for key, name in _COUNTED.items()}


def _tag(value: Any) -> str | None:
    return None if value is None else str(value)


def _tags(setup: Mapping[str, Any]) -> list[str]:
    """The ``tag_id`` of each of ``setup["players"]``, as the engine names them."""
    tags, scouts = [], {"red": 0, "blue": 0}
    for player in setup["players"]:
        side, role = player["team"], player["role"]
        if role == "scout":
            scouts[side] += 1
            role = f"scout_{scouts[side]}"
        tags.append(f"{side}_{role}")
    return tags
