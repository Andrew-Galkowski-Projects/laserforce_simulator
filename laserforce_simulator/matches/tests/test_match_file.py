"""IMPORT-13: ``read_match_file``, ``round_game`` and ``round_cards`` (no database).

``s9_match.json`` and ``s9_round1.tdf`` are ``fps_sm5``'s own golden match and the
``.tdf`` it writes for it, so the two readers must agree on it.
"""

from __future__ import annotations

import gzip
from typing import Any

import pytest

from matches import match_file
from matches.match_file import MatchFileError, read_match_file, round_cards, round_game
from matches.tdf_parser import parse_tdf

from .match_file_fixtures import S9_TDF, V4_FILE, as_bytes, s9, two_rounds


class TestAgreesWithTheTdf:
    def test_one_round_reads_as_its_tdf_does(self) -> None:
        ours = round_game(read_match_file(as_bytes(s9())), 1)
        tdf = parse_tdf(S9_TDF.read_bytes())
        for name in (
            "centre",
            "mission_type",
            "mission_name",
            "started_at",
            "duration_ms",
            "end_ms",
            "events",
            "states",
            "positions",
            "ends",
            "stats",
            "arena",
            "sides",
        ):
            assert getattr(ours, name) == getattr(tdf, name), name
        # A .tdf records no special points; every other change is the same.
        assert [c for c in ours.changes if c.counter != "sp"] == tdf.changes

    def test_special_points_are_read(self) -> None:
        file = read_match_file(as_bytes(s9()))
        cards = {c.entity: c for c in round_cards(file, 1)}
        changes = round_game(file, 1).changes
        last = {c.entity: c.new for c in changes if c.counter == "sp"}
        assert last
        for entity, value in last.items():
            assert cards[entity].counts["special_points_left"] == value


class TestPlayers:
    def test_a_slot_with_no_callsign_is_named_without_its_colour(self) -> None:
        game = round_game(read_match_file(as_bytes(s9())), 1)
        assert game.entities["#P1"].name == "Commander 1"

    def test_a_bot_has_one_member_id_in_every_match(self) -> None:
        data = s9()
        data["roster"][0] |= {"callsign": "Hawk", "bot": True, "bot_difficulty": "hard"}
        data["roster"][1] |= {"callsign": "Hawk"}
        file = read_match_file(as_bytes(data))
        game = round_game(file, 1)
        assert game.entities["#P1"].member_id == "bot:Hawk"
        assert game.entities["#P2"].member_id == ""
        card = round_cards(file, 1)[0]
        assert (card.is_bot, card.bot_difficulty) == (True, "hard")

    def test_two_bots_of_one_name_have_no_member_id(self) -> None:
        data = s9()
        for slot in data["roster"][:2]:
            slot |= {"callsign": "Hawk", "bot": True, "bot_difficulty": "easy"}
        game = round_game(read_match_file(as_bytes(data)), 1)
        assert game.entities["#P1"].member_id == game.entities["#P2"].member_id == ""

    def test_round_two_uses_the_teams_of_that_round(self) -> None:
        game = round_game(read_match_file(as_bytes(two_rounds())), 2)
        assert game.side_of("#P1") == "blue" and game.side_of("#P7") == "red"
        assert game.mission_name.endswith("round 2)")


class TestRounds:
    def test_round_one_starts_before_round_two(self) -> None:
        data = two_rounds()
        data["rules_values"]["intermission_ms"] = 60_000
        data["rounds"][1]["countdown_ms"] = 5_000
        file = read_match_file(as_bytes(data))
        gap = round_game(file, 2).started_at - round_game(file, 1).started_at
        assert gap.total_seconds() == 900 + 60 + 5

    def test_a_practice_left_early_ends_when_it_was_left(self) -> None:
        data = s9()
        played = data["rounds"][0]
        assert played["events"].pop()["type"] == "mission_end"
        played["events"] = [e for e in played["events"] if e["time_ms"] <= 400_000]
        played["scorecards"]["end_ms"] = 400_000
        assert round_game(read_match_file(as_bytes(data)), 1).end_ms == 400_000

    def test_the_winner_counts_the_elimination_bonus(self) -> None:
        data = s9()
        teams = data["rounds"][0]["scorecards"]["teams"]
        teams["blue"] = {"points": 100, "bonus": 10_000}
        assert read_match_file(as_bytes(data)).winner_of(1) == "blue"

    def test_level_totals_are_a_draw(self) -> None:
        data = s9()
        same = {"points": 5, "bonus": 0}
        data["rounds"][0]["scorecards"]["teams"] = {"red": same, "blue": same}
        assert read_match_file(as_bytes(data)).winner_of(1) == "draw"

    def test_an_older_version_is_read(self) -> None:
        file = read_match_file(V4_FILE.read_bytes())
        assert file.round_numbers == [1, 2]
        assert not any(c.is_bot for c in round_cards(file, 1))
        assert round_game(file, 2).players

    def test_a_debug_command_marks_the_match_a_test(self) -> None:
        data = s9()
        assert not read_match_file(as_bytes(data)).is_test
        event = {"seq": 9999, "time_ms": 5, "type": "debug_command"}
        event |= {"actor_id": -1, "target_id": 1, "data": {"command": "debug_down"}}
        data["rounds"][0]["events"].insert(1, event)
        assert read_match_file(as_bytes(data)).is_test

    def test_round_only_keeps_what_the_round_needs(self) -> None:
        file = read_match_file(as_bytes(two_rounds()))
        slim = file.round_only(2)
        assert b"command_log" not in slim and b"poses" not in slim
        again = read_match_file(slim)
        assert again.round_numbers == [2]
        assert round_game(again, 2) == round_game(file, 2)
        assert round_cards(again, 2) == round_cards(file, 2)


def changed(path: tuple[Any, ...], value: Any) -> bytes:
    """The golden match with the value at ``path`` replaced (or added)."""
    data = s9()
    at: Any = data
    for key in path[:-1]:
        at = at[key]
    at[path[-1]] = value
    return as_bytes(data)


ROUND = ("rounds", 0)
CARDS = (*ROUND, "scorecards", "cards")


class TestRefusals:
    @pytest.mark.parametrize(
        ("data", "message"),
        [
            (b"not json", "not an fps_sm5 match file"),
            (b"[1, 2]", "not an fps_sm5 match file"),
            (b"{}", "not an fps_sm5 match file"),
            (b"\x1f\x8bdamaged", "damaged"),
            (gzip.compress(b"{}")[:-6], "damaged"),
            (b"[" * 200_000, "not an fps_sm5 match file"),
            (changed(("match_file_version",), 10), "newer version of the game"),
            (changed(("match_file_version",), 0), "not an fps_sm5 match file"),
            (changed(("mode",), "laserball"), "Space Marines 5"),
            (changed(("rounds",), []), "damaged"),
            (changed(("rounds",), [s9()["rounds"][0]] * 2), "damaged"),
            (changed((*ROUND, "events", 1, "time_ms"), "soon"), "damaged"),
            (changed((*ROUND, "events", 1, "time_ms"), 10**12), "damaged"),
            (changed((*ROUND, "events", 1, "time_ms"), 1.5), "damaged"),
            (changed((*ROUND, "events", 1, "time_ms"), 4_000_000), "than an hour"),
            (changed((*ROUND, "events", 1, "data"), None), "damaged"),
            (changed((*ROUND, "events", 2, "data", "new"), 2**40), "damaged"),
            (changed(CARDS, []), "damaged"),
            (changed((*CARDS, 0, "role"), "wizard"), "damaged"),
            (changed((*CARDS, 0, "player_id"), 99), "damaged"),
            (changed((*CARDS, 0, "score"), float("nan")), "not an fps_sm5"),
            (changed(("written_at",), "yesterday"), "damaged"),
            (changed(("floor_rect", "x"), "left"), "damaged"),
        ],
        # The files are far too long to name a test by.
        ids=lambda value: value if isinstance(value, str) else "file",
    )
    def test_a_bad_file_says_why(self, data: bytes, message: str) -> None:
        with pytest.raises(MatchFileError, match=message):
            file = read_match_file(data)
            for number in file.round_numbers:
                round_game(file, number)
                round_cards(file, number)

    def test_a_file_that_unpacks_too_large(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(match_file, "MAX_JSON_BYTES", 1000)
        for data in (gzip.compress(b" " * 100_000), b" " * 1001):
            with pytest.raises(MatchFileError, match="too large"):
                read_match_file(data)

    def test_too_many_events(self) -> None:
        data = s9()
        data["rounds"][0]["events"][1:1] = [data["rounds"][0]["events"][1]] * 15_001
        with pytest.raises(MatchFileError, match="too many"):
            round_game(read_match_file(as_bytes(data)), 1)

    def test_a_nul_in_a_callsign_is_dropped(self) -> None:
        # PostgreSQL cannot store one, and JSON can spell it as an escape.
        data = changed(("roster", 0, "callsign"), "Ha\x00wk")
        assert b"\\u0000" in data
        assert round_game(read_match_file(data), 1).entities["#P1"].name == "Hawk"

    def test_a_card_keeps_whole_numbers_only(self) -> None:
        data = changed((*CARDS, 0, "note"), "a\x00b")
        assert "note" not in round_cards(read_match_file(data), 1)[0].counts
