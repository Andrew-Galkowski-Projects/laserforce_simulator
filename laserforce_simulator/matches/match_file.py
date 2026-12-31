"""IMPORT-13: read ``fps_sm5``'s match file, the ``.json.gz`` its host saves.

Pure: no Django, no file access. ``read_match_file`` checks the file's outline;
``round_game`` gives one of its rounds as the ``TdfGame`` its ``.tdf`` would parse
to, so ``matches.tdf_events`` and every screen of an Imported round read it
unchanged; ``round_cards`` gives what a ``.tdf`` leaves out: each player's whole
scorecard, their MVP and whether they were a bot. Special points are in
``round_game``'s changes. The format is ``fps_sm5``'s ``docs/match_file.md``, and
the records match its ``tools/match/tdf_writer.gd``.
"""

from __future__ import annotations

import json
import zlib
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Literal, NamedTuple

from .tdf_parser import (
    BIGGEST,
    FPS_SM5_CENTRE,
    MAX_MEMBER_ID,
    MAX_RECORDS,
    ROLE_BY_CODE,
    SM5_MISSION,
    Counter,
    Side,
    TdfArena,
    TdfChange,
    TdfEnd,
    TdfEntity,
    TdfError,
    TdfEvent,
    TdfGame,
    TdfPosition,
    TdfState,
    TdfStats,
    TdfTeam,
    check_game,
)

Winner = Literal["red", "blue", "draw"]

#: The newest ``match_file_version`` this reader knows.
NEWEST_VERSION = 9
#: A full two-round 6v6 match is about 27 MB of JSON. The game itself stops at 128.
MAX_JSON_BYTES = 64 * 1024 * 1024
#: The one game mode there are Round screens for. No match file names its mode
#: yet, and one that does not is SM5.
SM5 = "sm5"

_GZIP_MAGIC = b"\x1f\x8b"
_DAMAGED = "This match file is damaged."
_NOT_ONE = "This is not an fps_sm5 match file."

_ROLE_CODES = {role: code for code, role in ROLE_BY_CODE.items()}
_TEAM_INDEX: dict[Side, str] = {"red": "0", "blue": "1"}
_NEUTRAL_INDEX = "2"
_OTHER: dict[Side, Side] = {"red": "blue", "blue": "red"}
_STATES = {"active": "0", "invulnerable": "3", "resettable": "2"}
_COUNTERS: dict[str, Counter] = {
    "score_change": "score",
    "lives_change": "lives",
    "shots_change": "shots",
    "missiles_change": "missiles",
    "special_points_change": "sp",
}
_SPECIAL_CODES = {
    "rapid_fire": "0400",
    "nuke": "0404",
    "ammo_boost": "0510",
    "medic_boost": "0512",
}
#: Event types with one ``.tdf`` code and a target, a player or a base.
_TARGET_CODES = {
    "tag": "0206",
    "shield_hit": "0205",
    "resupply_shots": "0500",
    "resupply_lives": "0502",
    "missile_lock_start": "0300",
    "base_hit": "0203",
    "base_award": "0B03",
}
#: MVP term -> the ``mvp_components`` name of the same part; the rest share theirs.
_MVP_NAMES = {
    "missile_hits": "missiles_landed",
    "opponent_nukes_cancelled": "enemy_nukes_cancelled",
    "team_nukes_cancelled": "ally_nukes_cancelled",
    "survived": "survival_bonus",
}
_BOOST_NAMES = {"ammo": "ammo_boosts", "medic": "life_boosts"}
#: Card keys that say who the player was, not what they did.
_NOT_COUNTS = frozenset({"player_id", "team", "role", "mvp_terms", "shots_unlimited"})


class MatchFileError(TdfError):
    """The bytes are not a match file this app can read; the message says why."""


class RoundCard(NamedTuple):
    """One player's scorecard for a round, as the game counted it."""

    entity: str
    is_bot: bool
    #: ``easy``, ``medium`` or ``hard``; blank for a person.
    bot_difficulty: str
    #: Every whole number on the card, by the game's own name.
    counts: dict[str, int]
    #: The parts of the player's MVP score, by ``mvp_components`` name, in points.
    mvp: dict[str, float]


@dataclass(frozen=True)
class MatchFile:
    """A match file whose outline has been checked; ``data`` is its JSON."""

    data: dict[str, Any]

    @property
    def round_numbers(self) -> list[int]:
        return sorted(r["number"] for r in self.data["rounds"])

    @property
    def is_test(self) -> bool:
        """Whether a debug command changed any round, so it was not a real game."""
        return any(
            e["type"] == "debug_command"
            for r in self.data["rounds"]
            for e in r["events"]
        )

    def round(self, number: int) -> dict[str, Any]:
        return next(r for r in self.data["rounds"] if r["number"] == number)

    def winner_of(self, number: int) -> Winner:
        """Who won the round, elimination bonus included, by its own colours."""
        teams = self.round(number)["scorecards"]["teams"]
        with _reading():
            red, blue = (
                _whole(teams[side]["points"]) + _whole(teams[side]["bonus"])
                for side in ("red", "blue")
            )
        return "draw" if red == blue else "red" if red > blue else "blue"

    def round_only(self, number: int) -> bytes:
        """The file cut down to one round, without the two parts only ``fps_sm5``
        reads (its replay's poses and command log), as JSON.

        Its values are the file's own, not parsed ones, so a fixed reader can
        read it again (ADR-0051).
        """
        kept = {k: v for k, v in self.round(number).items() if k not in _GAME_ONLY}
        # The later rounds say when this one started, so that is kept too.
        started = f"{_started_at(self, number):%Y-%m-%dT%H:%M:%SZ}"
        slim = self.data | {"rounds": [kept], "started_at": started}
        slim.pop("match_scorecards", None)
        return json.dumps(slim, separators=(",", ":")).encode()


#: A round's two large parts that only the game's own replay reads.
_GAME_ONLY = frozenset({"poses", "command_log"})


@contextmanager
def _reading() -> Iterator[None]:
    """Turn what reading a value of the wrong shape raises into ``MatchFileError``."""
    try:
        yield
    except MatchFileError:
        raise
    except TdfError as exc:
        raise MatchFileError(str(exc)) from exc
    except (LookupError, TypeError, ValueError, AttributeError) as exc:
        raise MatchFileError(_DAMAGED) from exc


def _whole(value: Any) -> int:
    """``value`` as a whole number a database column holds, or ``ValueError``."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("not a number")
    if abs(value) > BIGGEST or value != int(value):
        raise ValueError("out of range")
    return int(value)


def _decimal(value: Any) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("not a number")
    if not abs(value) <= BIGGEST:
        raise ValueError("out of range")
    return float(value)


def _text(value: Any) -> str:
    if not isinstance(value, str):
        raise ValueError("not text")
    # A NUL is never real text, and PostgreSQL cannot store one.
    return value.replace("\x00", "")


def unpack(data: bytes) -> bytes:
    """The file's JSON bytes, gzipped or not, never unpacking more than the limit.

    Raises:
        MatchFileError: the gzip is damaged, or the file is too large.
    """
    text = data
    if data[:2] == _GZIP_MAGIC:
        reader = zlib.decompressobj(wbits=31)
        try:
            text = reader.decompress(data, MAX_JSON_BYTES + 1)
        except zlib.error as exc:
            raise MatchFileError(_DAMAGED) from exc
        if len(text) <= MAX_JSON_BYTES and not reader.eof:
            raise MatchFileError(_DAMAGED)
    if len(text) > MAX_JSON_BYTES:
        raise MatchFileError("This match file is too large.")
    return text


def _refuse_constant(name: str) -> float:
    raise ValueError(f"{name} is not a number")


def read_match_file(data: bytes) -> MatchFile:
    """Read a match file's bytes, gzipped or plain, and check its outline.

    Raises:
        MatchFileError: the bytes are not a match file, it is from a newer build
            of the game, it is not an SM5 match, or it has no rounds or two
            rounds of one number.
    """
    try:
        found = json.loads(unpack(data), parse_constant=_refuse_constant)
    except (ValueError, RecursionError) as exc:
        if isinstance(exc, MatchFileError):
            raise
        raise MatchFileError(_NOT_ONE) from exc
    version = found.get("match_file_version") if isinstance(found, dict) else None
    if not isinstance(version, (int, float)) or version < 1:
        raise MatchFileError(_NOT_ONE)
    if version > NEWEST_VERSION:
        raise MatchFileError(
            "This match file is from a newer version of the game than this app reads."
        )
    if found.get("mode", SM5) != SM5:
        raise MatchFileError("This is not a Space Marines 5 match.")
    with _reading():
        numbers = [_whole(r["number"]) for r in found["rounds"]]
        if not numbers or len(set(numbers)) != len(numbers) or min(numbers) < 1:
            raise ValueError("bad round numbers")
        if max(numbers) > 9:
            raise ValueError("a round number no match has")
        for played in found["rounds"]:
            if not all(isinstance(e["type"], str) for e in played["events"]):
                raise ValueError("an event with no type")
    return MatchFile(found)


# -- one round as a TdfGame --------------------------------------------------


def round_game(file: MatchFile, number: int) -> TdfGame:
    """Round ``number`` of ``file`` as the game its ``.tdf`` would parse to.

    Raises:
        MatchFileError: a value is missing or not one the game writes, or the
            round is not one ``parse_tdf`` would take (its size, length, teams).
    """
    with _reading():
        return _RoundReader(file, number).read()


def _end_ms(played: dict[str, Any]) -> int:
    """When the round ended: its mission end, else when a practice was left."""
    last = played["events"][-1]
    if last["type"] == "mission_end":
        return _whole(last["time_ms"])
    return _whole(played["scorecards"]["end_ms"])


def _started_at(file: MatchFile, number: int) -> datetime:
    """The round's start (UTC): the file is written as its last round ends."""
    if "started_at" in file.data:
        return datetime.strptime(file.data["started_at"], "%Y-%m-%dT%H:%M:%SZ")
    written = datetime.strptime(file.data["written_at"], "%Y-%m-%dT%H:%M:%SZ")
    back_ms = 0
    for later in file.data["rounds"]:
        if later["number"] >= number:
            back_ms += _end_ms(later)
        if later["number"] > number:
            values = file.data["rules_values"]
            countdown = later.get("countdown_ms", values.get("countdown_ms", 0))
            back_ms += _whole(values["intermission_ms"]) + _whole(countdown)
    started = written - timedelta(milliseconds=back_ms)
    return started.replace(microsecond=0)


def _player(player_id: Any) -> str:
    return f"#P{_whole(player_id)}"


def _base(base_id: Any) -> str:
    return f"@{_whole(base_id)}"


class _RoundReader:
    """Fills one ``TdfGame``, record by record in the ``.tdf``'s order."""

    def __init__(self, file: MatchFile, number: int) -> None:
        self.file, self.number = file, number
        self.played = file.round(number)
        self.cards: list[dict[str, Any]] = self.played["scorecards"]["cards"]
        self.slots = {_player(s["player_id"]): s for s in file.data["roster"]}
        self.sides: dict[str, Side] = {
            _player(c["player_id"]): _side(c["team"]) for c in self.cards
        }
        self.scores: dict[str, int] = {}
        self.game = TdfGame()

    def read(self) -> TdfGame:
        if set(self.slots) != set(self.sides) or not self.cards:
            raise ValueError("the scorecards and the roster name other players")
        if len(self.played["events"]) > MAX_RECORDS:
            raise MatchFileError("This match file has too many events.")
        self._header()
        self._entities()
        self._opening()
        for event in self.played["events"]:
            self._event(event)
        self._closing()
        self._positions()
        check_game(self.game)
        return self.game

    # -- opening ------------------------------------------------------------

    def _header(self) -> None:
        game, data = self.game, self.file.data
        map_name = _text(data["map_name"])
        game.centre, game.mission_type = FPS_SM5_CENTRE, SM5_MISSION
        game.mission_name = (
            f"Space Marines 5 (fps_sm5, {map_name}, round {self.number})"
        )
        game.started_at = _started_at(self.file, self.number)
        game.duration_ms = _whole(data["rules_values"]["round_length_ms"])
        if self.played["events"][-1]["type"] != "mission_end":
            game.duration_ms = _end_ms(self.played)
        game.teams = {
            "0": TdfTeam("0", "Red Team", "Red"),
            "1": TdfTeam("1", "Blue Team", "Blue"),
            _NEUTRAL_INDEX: TdfTeam(_NEUTRAL_INDEX, "Neutral", "None"),
        }
        floor = data["floor_rect"]
        game.arena = TdfArena(
            _text(data["map_key"]),
            map_name,
            *(_decimal(floor[key]) for key in ("x", "z", "width", "depth")),
        )

    def _entities(self) -> None:
        members = self._bot_members()
        for card in self.cards:
            entity = _player(card["player_id"])
            self.game.entities[entity] = TdfEntity(
                id=entity,
                kind="player",
                name=self._name(entity, card),
                team=_TEAM_INDEX[self.sides[entity]],
                role_code=_ROLE_CODES[card["role"]],
                member_id=members.get(entity, ""),
            )
        for base in self.played["bases"]:
            entity, neutral = _base(base["base_id"]), base["neutral"]
            desc = "Neutral Base" if neutral else "Team Base"
            team = _NEUTRAL_INDEX if neutral else _TEAM_INDEX[_side(base["owner"])]
            self.game.entities[entity] = TdfEntity(
                entity, "standard-target", desc, team, "0"
            )

    def _name(self, entity: str, card: dict[str, Any]) -> str:
        """The callsign; an empty slot is named by role and id, which are the
        same in both rounds, and never by its colour, which is not (IMPORT-08)."""
        callsign = _text(self.slots[entity]["callsign"]).strip()
        return callsign or f"{card['role'].capitalize()} {entity[2:]}"

    def _bot_members(self) -> dict[str, str]:
        """Each bot's fixed id, so it is never matched to a person of its name.

        Bots that share a name get none: an id names one player of a game.
        """
        names = {
            entity: f"bot:{_text(slot['callsign']).strip()}"
            for entity, slot in self.slots.items()
            if slot.get("bot") is True and _text(slot["callsign"]).strip()
        }
        every = list(names.values())
        return {
            entity: name
            for entity, name in names.items()
            if every.count(name) == 1 and len(name) <= MAX_MEMBER_ID
        }

    def _opening(self) -> None:
        """Each player's opening counts, as ``.tdf`` changes of 0, and state."""
        game = self.game
        first: dict[tuple[str, str], int] = {}
        for event in self.played["events"]:
            if event["type"] in _COUNTERS:
                key = (_player(event["actor_id"]), event["type"])
                opening = _whole(event["data"]["new"]) - _whole(event["data"]["delta"])
                first.setdefault(key, opening)
        for card in self.cards:
            entity = _player(card["player_id"])
            for counter in ("lives", "shots", "missiles"):
                usual = _whole(card[f"{counter}_left"])
                opening = first.get((entity, f"{counter}_change"), usual)
                game.changes.append(
                    TdfChange(0, entity, _COUNTERS[f"{counter}_change"], 0, opening)
                )
            game.states.append(TdfState(0, entity, _STATES["active"]))

    # -- the events ---------------------------------------------------------

    def _event(self, event: dict[str, Any]) -> None:
        kind, data = event["type"], event["data"]
        ms = _whole(event["time_ms"])
        if kind in ("mission_start", "mission_end"):
            code, text = (
                ("0100", "Start") if kind == "mission_start" else ("0101", "End")
            )
            self.game.events.append(TdfEvent(ms, code, f"* Mission {text} *", None))
            return
        reader = _EVENT_READERS.get(kind)
        if reader is not None:
            reader(self, ms, _player(event["actor_id"]), event, data)

    def _log(self, ms: int, code: str, actor: str, target: str | None = None) -> None:
        self.game.events.append(TdfEvent(ms, code, actor, target))

    def _at_target(self, ms: int, actor: str, event: dict, data: dict) -> None:
        self._log(ms, _TARGET_CODES[event["type"]], actor, _target(event))

    def _miss(self, ms: int, actor: str, event: dict, data: dict) -> None:
        self._log(ms, "0201", actor)

    def _missile(self, ms: int, actor: str, event: dict, data: dict) -> None:
        code = "0301"
        if "base_id" not in data:
            friendly = self.sides[actor] == self.sides[_target(event)]
            code = "0304"
            if data["result"] == "hit":
                code = "0308" if friendly else "0306"
        self._log(ms, code, actor, _target(event))

    def _capture(self, ms: int, actor: str, event: dict, data: dict) -> None:
        code = "0303" if data["weapon"] == "missile" else "0204"
        self._log(ms, code, actor, _target(event))

    def _special(self, ms: int, actor: str, event: dict, data: dict) -> None:
        self._log(ms, _SPECIAL_CODES[data["special"]], actor)

    def _detonation(self, ms: int, actor: str, event: dict, data: dict) -> None:
        self._log(ms, "0405", actor)

    def _follow(self, ms: int, actor: str, event: dict, data: dict) -> None:
        if data["outcome"] == "penalty":
            self._log(ms, "0600", actor)

    def _status(self, ms: int, actor: str, event: dict, data: dict) -> None:
        self.game.states.append(TdfState(ms, actor, _STATES[data["status"]]))

    def _change(self, ms: int, actor: str, event: dict, data: dict) -> None:
        counter, new = _COUNTERS[event["type"]], _whole(data["new"])
        if counter == "score":
            self.scores[actor] = new
        self.game.changes.append(
            TdfChange(ms, actor, counter, _whole(data["delta"]), new)
        )

    def _elimination(self, ms: int, actor: str, event: dict, data: dict) -> None:
        self.game.ends[actor] = TdfEnd(ms, "04", self.scores.get(actor, 0))

    # -- closing ------------------------------------------------------------

    def _closing(self) -> None:
        game, end_ms = self.game, _end_ms(self.played)
        for card in self.cards:
            entity = _player(card["player_id"])
            game.ends.setdefault(entity, TdfEnd(end_ms, "02", _whole(card["score"])))
            game.stats[entity] = TdfStats(
                medic_hits=_whole(card["medic_hits"]),
                medic_lives_nuked=0,
                lives_left=_whole(card["lives_left"]),
                shots_left=_whole(card["shots_left"]),
            )
        for base in self.played["bases"]:
            game.ends[_base(base["base_id"])] = TdfEnd(end_ms, "02", 0)

    def _positions(self) -> None:
        for player_id, samples in self.played["positions"].items():
            entity = _player(int(player_id))
            if entity not in self.slots:
                raise ValueError("a position of nobody in the match")
            for ms, *numbers in samples:
                x, y, z, yaw = (_decimal(n) for n in numbers)
                self.game.positions.append(
                    TdfPosition(_whole(ms), entity, x, y, z, yaw)
                )
        # The .tdf's order: by time, players in roster order.
        order = {entity: place for place, entity in enumerate(self.slots)}
        self.game.positions.sort(key=lambda p: (p.ms, order[p.entity]))


_Reader = Callable[[_RoundReader, int, str, dict, dict], None]
#: A type not here has no ``.tdf`` record, and is skipped.
_EVENT_READERS: dict[str, _Reader] = {
    **dict.fromkeys(_TARGET_CODES, _RoundReader._at_target),
    **dict.fromkeys(_COUNTERS, _RoundReader._change),
    "miss": _RoundReader._miss,
    "missile": _RoundReader._missile,
    "base_capture": _RoundReader._capture,
    "special_activated": _RoundReader._special,
    "nuke_finish": _RoundReader._detonation,
    "follow": _RoundReader._follow,
    "status_change": _RoundReader._status,
    "elimination": _RoundReader._elimination,
}


def _side(team: Any) -> Side:
    if team not in _OTHER:
        raise ValueError("not a team")
    return team


def _target(event: dict[str, Any]) -> str:
    data = event["data"]
    return _base(data["base_id"]) if "base_id" in data else _player(event["target_id"])


# -- the scorecards ----------------------------------------------------------


def round_cards(file: MatchFile, number: int) -> list[RoundCard]:
    """Every player's scorecard for round ``number``, in the file's order.

    Raises:
        MatchFileError: a value is missing or not one the game writes.
    """
    with _reading():
        slots = {_player(s["player_id"]): s for s in file.data["roster"]}
        return [
            _card(card, slots[_player(card["player_id"])])
            for card in file.round(number)["scorecards"]["cards"]
        ]


def _card(card: dict[str, Any], slot: dict[str, Any]) -> RoundCard:
    is_bot = slot.get("bot") is True
    difficulty = slot.get("bot_difficulty", "") if is_bot else ""
    if difficulty not in ("", "easy", "medium", "hard"):
        raise ValueError("not a difficulty")
    return RoundCard(
        entity=_player(card["player_id"]),
        is_bot=is_bot,
        bot_difficulty=difficulty,
        counts={
            _text(key): _whole(value)
            for key, value in card.items()
            if key not in _NOT_COUNTS
            and isinstance(value, (int, float))
            and not isinstance(value, bool)
        },
        mvp={
            _mvp_name(_text(term), card["role"]): _whole(milli) / 1000
            for term, milli in card["mvp_terms"].items()
        },
    )


def _mvp_name(term: str, role: str) -> str:
    if term == "boosts":
        return _BOOST_NAMES.get(role, term)
    return _MVP_NAMES.get(term, term)
