"""IMPORT-01: read a ``.tdf`` game log (spec #630 D1 - D3).

Pure: no Django, no file access. ``parse_tdf`` turns the file's bytes into a
``TdfGame``; ``matches.tdf_events`` turns that into Event log rows and
``matches.tdf_import`` stores them.

A log is UTF-16 text, one tab-separated record per line, its type in the first
column; a line starting with ``;`` names the columns of a type. Real Laserforce
systems write types 0 to 13, and ``fps_sm5`` adds 100 (a player's position) and
101 (the arena). A type this reader does not know is skipped.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import datetime
from itertools import chain
from typing import Literal, NamedTuple

from .sim_helpers.time_constants import TICK_SECONDS

Side = Literal["red", "blue"]
#: No ``.tdf`` records special points (``sp``); a match file does (IMPORT-13).
Counter = Literal["score", "lives", "shots", "missiles", "sp"]

MS_PER_TICK = int(TICK_SECONDS * 1000)

ROLE_BY_CODE = {"1": "commander", "2": "heavy", "3": "scout", "4": "ammo", "5": "medic"}

SM5_MISSION = "5"
_MISSION_END = "0101"
#: The centre ``fps_sm5`` writes; no real site uses it.
FPS_SM5_CENTRE = "0-0"
_RED_COLOURS = frozenset({"red", "fire"})

#: What one log may hold (spec #634 D4), so that a crafted file cannot tie up a
#: request: parts of the import grow with the square of one player's records. A
#: real 15-minute game has about 3,900 records and 20 entities.
MAX_RECORDS = 15_000
MAX_PLAYERS = 50
MAX_MS = 60 * 60 * 1000
#: An ``fps_sm5`` member id fits ``Player.laserforce_id`` (50) after its
#: ``fps_sm5:`` prefix (IMPORT-08).
MAX_MEMBER_ID = 42
#: The largest number a database integer column holds, either side of zero.
BIGGEST = 2**31 - 1
#: Read, but not turned into rows, so it does not count toward ``MAX_RECORDS``.
_POSITION = "100"


class TdfError(ValueError):
    """The bytes are not a readable SM5 log; the message says why."""


class TdfTeam(NamedTuple):
    id: str
    name: str
    colour: str


class TdfEntity(NamedTuple):
    """Anything the log gives an id: a player, a base, a referee."""

    id: str
    kind: str
    name: str
    team: str
    role_code: str
    #: The ``3`` row's memberId, ``""`` when it has none (IMPORT-08).
    member_id: str = ""


class TdfEvent(NamedTuple):
    ms: int
    code: str
    actor: str
    target: str | None


class TdfChange(NamedTuple):
    """One counter of one entity took a new value."""

    ms: int
    entity: str
    counter: Counter
    delta: int
    new: int


class TdfState(NamedTuple):
    """``state`` is 0 active, 3 Down and not targetable, 2 Down and targetable."""

    ms: int
    entity: str
    state: str


class TdfEnd(NamedTuple):
    ms: int
    code: str
    score: int


class TdfStats(NamedTuple):
    """The end-of-game counters (record 7) the import reads."""

    medic_hits: int
    medic_lives_nuked: int
    lives_left: int
    shots_left: int


class TdfPosition(NamedTuple):
    """Where a player stood: world metres (y is up) and heading in degrees."""

    ms: int
    entity: str
    x: float
    y: float
    z: float
    yaw: float


class TdfArena(NamedTuple):
    """The map played on and its floor rectangle in world metres."""

    map_key: str
    name: str
    x: float
    z: float
    width: float
    depth: float


@dataclass
class TdfGame:
    """One parsed game. Record lists keep the file's order."""

    centre: str = ""
    mission_type: str = ""
    mission_name: str = ""
    started_at: datetime = datetime.min
    duration_ms: int = 0
    teams: dict[str, TdfTeam] = field(default_factory=dict)
    entities: dict[str, TdfEntity] = field(default_factory=dict)
    events: list[TdfEvent] = field(default_factory=list)
    changes: list[TdfChange] = field(default_factory=list)
    states: list[TdfState] = field(default_factory=list)
    ends: dict[str, TdfEnd] = field(default_factory=dict)
    stats: dict[str, TdfStats] = field(default_factory=dict)
    positions: list[TdfPosition] = field(default_factory=list)
    arena: TdfArena | None = None
    #: Team index -> Side, for the two teams that have players.
    sides: dict[str, Side] = field(default_factory=dict)

    @property
    def players(self) -> list[TdfEntity]:
        return [e for e in self.entities.values() if e.kind == "player"]

    @property
    def has_counters(self) -> bool:
        """Whether lives and shots were recorded as they changed (newer logs)."""
        return any(c.counter in ("lives", "shots") for c in self.changes)

    @property
    def ids_are_stable(self) -> bool:
        """Whether an entity id names the same person in every log."""
        return self.centre != FPS_SM5_CENTRE

    @property
    def end_ms(self) -> int:
        """When play stopped: the mission end event, else the planned length."""
        ends = [e.ms for e in self.events if e.code == _MISSION_END]
        return ends[-1] if ends else self.duration_ms

    def side_of(self, entity_id: str) -> Side | None:
        """The entity's Side; ``None`` for a neutral or unknown one."""
        entity = self.entities.get(entity_id)
        return self.sides.get(entity.team) if entity is not None else None


def _whole(text: str) -> int:
    """``text`` as a whole number, or ``ValueError`` when no game writes it."""
    value = int(text)
    if abs(value) > BIGGEST:
        raise ValueError("out of range")
    return value


def _decimal(text: str) -> float:
    """``text`` as a number, or ``ValueError`` when no game writes it."""
    value = float(text)
    # Written this way round, NaN fails it too.
    if not abs(value) <= BIGGEST:
        raise ValueError("out of range")
    return value


def _info(game: TdfGame, p: list[str]) -> None:
    game.centre = p[3]


def _mission(game: TdfGame, p: list[str]) -> None:
    game.mission_type, game.mission_name = p[1], p[2]
    game.started_at = datetime.strptime(p[3], "%Y%m%d%H%M%S")
    game.duration_ms = _whole(p[4])


def _team(game: TdfGame, p: list[str]) -> None:
    game.teams[p[1]] = TdfTeam(id=p[1], name=p[2], colour=p[4])


def _entity(game: TdfGame, p: list[str]) -> None:
    member_id = p[9].strip() if len(p) > 9 else ""
    game.entities[p[2]] = TdfEntity(
        id=p[2], kind=p[3], name=p[4], team=p[5], role_code=p[7], member_id=member_id
    )


def _event(game: TdfGame, p: list[str]) -> None:
    target = p[5] if len(p) > 5 else None
    game.events.append(TdfEvent(ms=_whole(p[1]), code=p[2], actor=p[3], target=target))


def _score(game: TdfGame, p: list[str]) -> None:
    game.changes.append(
        TdfChange(_whole(p[1]), p[2], "score", _whole(p[4]), _whole(p[5]))
    )


def _counter(counter: Counter) -> Callable[[TdfGame, list[str]], None]:
    def read(game: TdfGame, p: list[str]) -> None:
        game.changes.append(
            TdfChange(_whole(p[1]), p[2], counter, _whole(p[3]), _whole(p[4]))
        )

    return read


def _state(game: TdfGame, p: list[str]) -> None:
    game.states.append(TdfState(ms=_whole(p[1]), entity=p[2], state=p[3]))


def _end(game: TdfGame, p: list[str]) -> None:
    game.ends[p[2]] = TdfEnd(ms=_whole(p[1]), code=p[3], score=_whole(p[4]))


def _stats(game: TdfGame, p: list[str]) -> None:
    game.stats[p[1]] = TdfStats(
        medic_hits=_whole(p[10]),
        medic_lives_nuked=_whole(p[12]),
        lives_left=_whole(p[16]),
        shots_left=_whole(p[17]),
    )


def _position(game: TdfGame, p: list[str]) -> None:
    x, y, z, yaw = (_decimal(v) for v in p[3:7])
    game.positions.append(TdfPosition(_whole(p[1]), p[2], x, y, z, yaw))


def _arena(game: TdfGame, p: list[str]) -> None:
    x, z, width, depth = (_decimal(v) for v in p[3:7])
    game.arena = TdfArena(p[1], p[2], x, z, width, depth)


#: Record type -> its reader and how many columns it needs.
_READERS: dict[str, tuple[Callable[[TdfGame, list[str]], None], int]] = {
    "0": (_info, 4),
    "1": (_mission, 5),
    "2": (_team, 5),
    "3": (_entity, 8),
    "4": (_event, 4),
    "5": (_score, 6),
    "6": (_end, 5),
    "7": (_stats, 18),
    "9": (_state, 4),
    "11": (_counter("lives"), 5),
    "12": (_counter("shots"), 5),
    "13": (_counter("missiles"), 5),
    _POSITION: (_position, 7),
    "101": (_arena, 7),
}


def _decode(data: bytes) -> str:
    if data[:2] not in (b"\xff\xfe", b"\xfe\xff"):
        raise TdfError("This is not a TDF log: it is not UTF-16 text.")
    try:
        # A NUL is never real text, and PostgreSQL cannot store one.
        return data.decode("utf-16").replace("\x00", "")
    except UnicodeDecodeError as exc:
        raise TdfError("This is not a TDF log: its text is damaged.") from exc


def _sides(game: TdfGame) -> dict[str, Side]:
    """Team index -> Side, by colour; the lower index is red when colours don't say."""
    first, second = sorted({p.team for p in game.players})
    red_first, red_second = (
        index in game.teams and game.teams[index].colour.strip().lower() in _RED_COLOURS
        for index in (first, second)
    )
    if red_second and not red_first:
        return {first: "blue", second: "red"}
    return {first: "red", second: "blue"}


def _check_sm5(game: TdfGame) -> None:
    """Raise unless this is an SM5 game between two teams (spec #630 D2)."""
    if game.mission_type != SM5_MISSION:
        raise TdfError("This is not a Space Marines 5 game.")
    if not game.events:
        raise TdfError("This log has no events.")
    for player in game.players:
        if player.role_code not in ROLE_BY_CODE:
            raise TdfError(f"{player.name} has no Space Marines 5 role.")
    teams = {p.team for p in game.players}
    if len(teams) != 2:
        raise TdfError(
            f"A game needs two teams with players; this one has {len(teams)}."
        )


def _check_size(game: TdfGame) -> None:
    """Raise if the game has too many players or a time outside ``0 .. MAX_MS``."""
    count = len(game.players)
    if count > MAX_PLAYERS:
        raise TdfError(f"This log has {count} players; the limit is {MAX_PLAYERS}.")
    timed: Iterable[TdfEvent | TdfChange | TdfState | TdfEnd | TdfPosition] = chain(
        game.events, game.changes, game.states, game.ends.values(), game.positions
    )
    times = [game.end_ms, *(record.ms for record in timed)]
    if min(times) < 0:
        raise TdfError("This log has a time before the game started.")
    if max(times) > MAX_MS:
        raise TdfError("This log is longer than an hour.")


def _check_members(game: TdfGame) -> None:
    """Raise unless an ``fps_sm5`` log's member ids can each name one Player.

    A real log's memberId is never read, so it is not checked (IMPORT-08).
    """
    if game.ids_are_stable:
        return
    members = [p.member_id for p in game.players if p.member_id]
    if len(set(members)) != len(members):
        raise TdfError("Two players in this log share a member id.")
    if any(len(member) > MAX_MEMBER_ID for member in members):
        raise TdfError(f"A member id is longer than {MAX_MEMBER_ID} characters.")


def check_game(game: TdfGame) -> None:
    """Raise ``TdfError`` unless ``game`` can be imported, then set its Sides."""
    _check_sm5(game)
    _check_size(game)
    _check_members(game)
    game.sides = _sides(game)


def parse_tdf(data: bytes) -> TdfGame:
    """Read one game from a ``.tdf`` file's bytes.

    Raises:
        TdfError: the bytes are not a TDF log, a record is damaged (the message
            names its line), the game is not SM5 between two teams, or it is
            larger or longer than any real one, or an ``fps_sm5`` member id
            is shared or too long.
    """
    game = TdfGame()
    records = 0
    # Not ``splitlines``: a callsign may hold a character it would split on.
    for number, line in enumerate(_decode(data).split("\n"), start=1):
        columns = line.rstrip("\r").split("\t")
        reader = _READERS.get(columns[0])
        if reader is None:
            continue
        records += columns[0] != _POSITION
        if records > MAX_RECORDS:
            raise TdfError(
                f"This log has too many records; the limit is {MAX_RECORDS:,}."
            )
        read, needed = reader
        if len(columns) < needed:
            raise TdfError(f"Line {number} is cut short.")
        try:
            read(game, columns)
        except ValueError as exc:
            raise TdfError(f"Line {number} has a value that is not valid.") from exc
    check_game(game)
    return game
