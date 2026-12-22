"""IMPORT-01: ``parse_tdf`` reads a ``.tdf`` log (spec #630 D1 - D3)."""

from datetime import datetime

import pytest

from matches import tdf_parser
from matches.tdf_parser import TdfError, parse_tdf

from .tdf_fixtures import TdfBuilder, fps_game


class TestReads:
    def test_reads_the_mission_and_the_players(self) -> None:
        game = parse_tdf(TdfBuilder().data())
        assert game.centre == "4-43"
        assert game.started_at == datetime(2026, 4, 5, 19, 30)
        assert game.end_ms == 900_000
        assert len(game.players) == 10
        assert game.entities["#R1"].name == "Commander R"
        assert game.teams["1"].name == "Ice Team"

    def test_keeps_positions_the_arena_and_the_counters(self) -> None:
        game = parse_tdf(fps_game().data())
        assert game.has_counters
        assert game.arena is not None and game.arena.map_key == "greybox"
        assert (game.arena.x, game.arena.depth) == (-20.0, 30.0)
        first = game.positions[0]
        assert (first.ms, first.entity, first.x, first.z, first.yaw) == (
            0,
            "#R1",
            1.5,
            -2.25,
            90.0,
        )
        assert game.stats["#B5"].lives_left == 17
        assert game.stats["#R1"].shots_left == 29

    def test_score_changes_alone_are_not_counters(self) -> None:
        # An old log records every score change, but never lives or shots.
        old = TdfBuilder().add((5, 1000, "#R1", 0, 100, 100))
        assert not parse_tdf(old.data()).has_counters

    @pytest.mark.parametrize("odd", ["\x0b", "\x1c", "\x85", "\u2028"])
    def test_an_odd_character_in_a_callsign_does_not_cut_the_line(
        self, odd: str
    ) -> None:
        data = TdfBuilder().data().decode("utf-16").replace("Commander R", f"A{odd}B")
        assert parse_tdf(data.encode("utf-16")).entities["#R1"].name == f"A{odd}B"

    def test_a_nul_in_a_callsign_is_dropped(self) -> None:
        data = TdfBuilder().data().decode("utf-16").replace("Commander R", "A\x00B")
        assert parse_tdf(data.encode("utf-16")).entities["#R1"].name == "AB"

    def test_an_old_log_has_no_counters_and_no_arena(self) -> None:
        game = parse_tdf(TdfBuilder().event(1000, "0201", "#R1").data())
        assert not game.has_counters
        assert game.arena is None and game.positions == []

    def test_skips_a_record_type_it_does_not_know(self) -> None:
        game = parse_tdf(TdfBuilder().add((777, "what", "is", "this"), ("",)).data())
        assert len(game.players) == 10

    def test_only_a_real_site_has_stable_ids(self) -> None:
        assert parse_tdf(TdfBuilder().data()).ids_are_stable
        assert not parse_tdf(fps_game().data()).ids_are_stable

    def test_reads_a_member_id_when_the_row_has_one(self) -> None:
        # IMPORT-08: the 3 row's tenth column; an older row ends before it.
        b = TdfBuilder(centre="0-0", members={"#R1": " acct-7 ", "#R2": ""})
        entities = parse_tdf(b.data()).entities
        assert entities["#R1"].member_id == "acct-7"
        assert entities["#R2"].member_id == entities["#R3"].member_id == ""

    def test_a_cut_off_game_ends_at_its_mission_end(self) -> None:
        assert parse_tdf(TdfBuilder(end_ms=615_745).data()).end_ms == 615_745


class TestSides:
    @pytest.mark.parametrize(
        ("colours", "red"),
        [
            (("Fire", "Ice"), "0"),
            (("Blue", "Red"), "1"),
            (("Ice", "Fire"), "1"),
            (("Earth", "Ice"), "0"),
            (("Red", "Fire"), "0"),
        ],
    )
    def test_colour_decides_then_the_lower_index(
        self, colours: tuple[str, str], red: str
    ) -> None:
        game = parse_tdf(TdfBuilder(colours=colours).data())
        assert game.sides[red] == "red"
        assert sorted(game.sides.values()) == ["blue", "red"]

    def test_a_neutral_base_has_no_side(self) -> None:
        game = parse_tdf(TdfBuilder().data())
        assert game.side_of("@B") == "blue"
        assert game.side_of("@N") is None
        assert game.side_of("#nobody") is None


class TestRefuses:
    def test_bytes_that_are_not_utf16(self) -> None:
        with pytest.raises(TdfError, match="not UTF-16"):
            parse_tdf(b"0\t2.7\t9.9.99\t4-43\r\n")

    def test_an_empty_file(self) -> None:
        with pytest.raises(TdfError, match="not UTF-16"):
            parse_tdf(b"")

    def test_damaged_text(self) -> None:
        with pytest.raises(TdfError, match="damaged"):
            parse_tdf(TdfBuilder().data()[:-1])

    def test_a_short_record_names_its_line(self) -> None:
        text = TdfBuilder().text() + "5\t1000\r\n"
        line = text.count("\n")
        with pytest.raises(TdfError, match=f"Line {line} is cut short"):
            parse_tdf(text.encode("utf-16"))

    def test_a_bad_number_names_its_line(self) -> None:
        text = TdfBuilder().text() + "5\tsoon\t#R1\t0\t1\t1\r\n"
        line = text.count("\n")
        with pytest.raises(TdfError, match=f"Line {line} has a value"):
            parse_tdf(text.encode("utf-16"))

    @pytest.mark.parametrize(
        "row",
        [
            (5, 1000, "#R1", 0, 2**31, 0),
            (5, 1000, "#R1", 0, -(2**31), 0),
            (100, 1000, "#R1", "nan", 0.0, 0.0, 0.0),
            (100, 1000, "#R1", "-inf", 0.0, 0.0, 0.0),
        ],
        ids=["large", "small", "nan", "infinite"],
    )
    def test_a_number_no_game_writes(self, row: tuple[object, ...]) -> None:
        with pytest.raises(TdfError, match="has a value that is not valid"):
            parse_tdf(TdfBuilder().add(row).data())

    def test_the_largest_number(self) -> None:
        b = TdfBuilder().add((5, 1000, "#R1", 0, 2**31 - 1, -(2**31) + 1))
        [change] = parse_tdf(b.data()).changes
        assert (change.delta, change.new) == (2**31 - 1, -(2**31) + 1)

    def test_another_game_type(self) -> None:
        with pytest.raises(TdfError, match="Space Marines 5 game"):
            parse_tdf(TdfBuilder(mission_type="3").data())

    def test_a_player_with_no_role(self) -> None:
        b = TdfBuilder()
        b.players[2] = ("#R3", "Guest", 0, 0)
        with pytest.raises(TdfError, match="Guest has no Space Marines 5 role"):
            parse_tdf(b.data())

    def test_one_team(self) -> None:
        b = TdfBuilder()
        b.players = b.players[:5]
        with pytest.raises(TdfError, match="this one has 1"):
            parse_tdf(b.data())

    def test_three_teams(self) -> None:
        b = TdfBuilder()
        b.players.append(("#G1", "Green", 2, 1))
        with pytest.raises(TdfError, match="this one has 3"):
            parse_tdf(b.data())

    def test_too_many_records(self, monkeypatch: pytest.MonkeyPatch) -> None:
        b = TdfBuilder()
        records = sum(1 for row in b.text().split("\r\n") if row[:1].isdigit())
        monkeypatch.setattr(tdf_parser, "MAX_RECORDS", records)
        b.add(*((100, ms, "#R1", 0.0, 0.0, 0.0, 0.0) for ms in range(records)))
        assert len(parse_tdf(b.data()).positions) == records
        with pytest.raises(TdfError, match=f"too many records.*{records:,}"):
            parse_tdf(b.event(5, "0201", "#R1").data())

    def test_too_many_players(self) -> None:
        b = TdfBuilder()
        b.players += [(f"#X{i}", f"Extra {i}", i % 2, 3) for i in range(40)]
        assert len(parse_tdf(b.data()).players) == 50
        b.players.append(("#X40", "Extra 40", 0, 3))
        with pytest.raises(TdfError, match="51 players.*50"):
            parse_tdf(b.data())

    def test_the_longest_game(self) -> None:
        hour = 3_600_000
        assert parse_tdf(TdfBuilder(end_ms=hour).data()).end_ms == hour
        with pytest.raises(TdfError, match="longer than an hour"):
            parse_tdf(TdfBuilder(end_ms=hour + 1).data())

    @pytest.mark.parametrize("ms", [-1, 3_600_001])
    @pytest.mark.parametrize(
        "rest",
        [
            (4, "0201", "#R1"),
            (5, "#R1", 0, 100, 100),
            (6, "#R1", "02", 0),
            (9, "#R1", 3),
            (100, "#R1", 0.0, 0.0, 0.0, 0.0),
        ],
        ids="event change end state position".split(),
    )
    def test_a_time_outside_the_game(self, rest: tuple[object, ...], ms: int) -> None:
        kind, *values = rest
        b = TdfBuilder()
        b.tail = [(kind, ms, *values)]
        if kind == 6:  # the builder writes every player's own end record after it
            b.ends["#R1"] = (ms, "02", 0)
        message = "longer than an hour" if ms > 0 else "before the game"
        with pytest.raises(TdfError, match=message):
            parse_tdf(b.data())

    def test_a_planned_length_past_the_limit(self) -> None:
        text = TdfBuilder().text().replace("\t900000\t0\r\n", "\t3600001\t0\r\n", 1)
        lines = [line for line in text.split("\r\n") if "\t0101\t" not in line]
        with pytest.raises(TdfError, match="longer than an hour"):
            parse_tdf("\r\n".join(lines).encode("utf-16"))

    def test_no_events(self) -> None:
        lines = [
            line for line in TdfBuilder().text().split("\r\n") if line[:2] != "4\t"
        ]
        with pytest.raises(TdfError, match="no events"):
            parse_tdf("\r\n".join(lines).encode("utf-16"))


class TestMemberIds:
    """IMPORT-08 (spec #640): an fps_sm5 log's member ids must be fit to match by."""

    def test_two_players_sharing_one(self) -> None:
        b = TdfBuilder(centre="0-0", members={"#R1": "acct-7", "#B2": " acct-7"})
        with pytest.raises(TdfError, match="Two players in this log share a member id"):
            parse_tdf(b.data())

    def test_players_without_one_do_not_share_it(self) -> None:
        b = TdfBuilder(centre="0-0", members={"#R1": "", "#B2": "", "#R3": "a"})
        assert parse_tdf(b.data()).entities["#R3"].member_id == "a"

    def test_one_longer_than_42_characters(self) -> None:
        with pytest.raises(TdfError, match="longer than 42 characters"):
            parse_tdf(TdfBuilder(centre="0-0", members={"#R1": "m" * 43}).data())

    def test_42_characters_is_fine(self) -> None:
        game = parse_tdf(TdfBuilder(centre="0-0", members={"#R1": "m" * 42}).data())
        assert game.entities["#R1"].member_id == "m" * 42

    def test_a_real_log_is_not_checked(self) -> None:
        # Its memberId is never read, so it cannot refuse the file.
        members = {"#R1": "4-43-1", "#B2": "4-43-1", "#R3": "m" * 43}
        assert len(parse_tdf(TdfBuilder(members=members).data()).players) == 10
