"""IMPORT-01: a ``TdfGame`` becomes Event log rows and totals (spec #630 D4 - D9)."""

from __future__ import annotations

import pytest

from laserforce_simulator.testing import run_project_python
from matches import playback, tdf_events
from matches.models import PlayerRoundState
from matches.simulation import BatchSimulator
from matches.tdf_events import PlayerRef, RoundRecord, build_round_record
from matches.tdf_parser import parse_tdf

from .tdf_fixtures import TdfBuilder, fps_game

#: Entity -> the Player id the tests give it.
IDS = {
    f"#{side}{n}": base + n for side, base in (("R", 100), ("B", 200)) for n in range(6)
}


def build(b: TdfBuilder) -> RoundRecord:
    game = parse_tdf(b.data())
    players = {e.id: PlayerRef(IDS[e.id], e.name) for e in game.players}
    return build_round_record(game, players, BatchSimulator.ROLE_STARTING_RESOURCES)


def types(record: RoundRecord) -> list[str]:
    return [row["event_type"] for row in record.rows]


def only(record: RoundRecord, event_type: str) -> dict:
    (row,) = [r for r in record.rows if r["event_type"] == event_type]
    return row


class TestNoDjangoImportsLeaked:
    def test_the_pure_modules_do_not_pull_in_django(self) -> None:
        result = run_project_python(
            "import sys, matches.tdf_events, matches.tdf_parser\n"
            "print([m for m in sys.modules if m.split('.')[0] == 'django'"
            " or m == 'matches.models'])"
        )
        assert result.returncode == 0, result.stderr
        assert result.stdout.strip() == "[]"


class TestSharedValues:
    """What a pure module repeats because its owner imports Django."""

    @pytest.mark.parametrize(
        ("role", "name"),
        [
            ("commander", "commander"),
            ("heavy", "heavy"),
            ("scout", "scout_1"),
            ("ammo", "ammo"),
            ("medic", "medic"),
        ],
    )
    def test_tag_ids(self, role: str, name: str) -> None:
        red = tdf_events._TAG_IDS[role]
        assert red == getattr(PlayerRoundState.tag_id, f"red_{name}")
        blue = red + tdf_events._BLUE_TAG_IDS
        assert blue == getattr(PlayerRoundState.tag_id, f"blue_{name}")

    def test_base_ids_and_nuke_points(self) -> None:
        ids = PlayerRoundState.tag_id
        assert tdf_events._BASE_IDS == {
            "red": ids.red_base,
            "blue": ids.blue_base,
            None: ids.neutral_base,
        }
        assert tdf_events._NUKE_POINTS == playback.NUKE_POINTS


class TestCodes:
    """D4: each code's row."""

    @pytest.mark.parametrize(
        ("code", "actor", "target", "event_type", "target_id"),
        [
            ("0205", "#R1", "#B2", "tag", 202),
            ("0206", "#R1", "#B2", "tag", 202),
            ("0205", "#R1", "#R2", "team_hit", 102),
            ("0206", "#R1", "#R2", "team_hit", 102),
            ("0201", "#R1", "", "miss", None),
            ("0202", "#R1", "@B", "miss", None),
            ("0203", "#R1", "@B", "base_hit", None),
            ("0204", "#R1", "@B", "base_capture", None),
            ("0303", "#R1", "@B", "base_capture", None),
            ("0B03", "#R1", "@B", "base_capture", None),
            ("0300", "#R1", "#B2", "locking", 202),
            ("0306", "#R1", "#B2", "missiled", 202),
            ("0304", "#R1", "#B2", "missile_miss", 202),
            ("0301", "#R1", "@B", "missile_miss", None),
            ("0400", "#R3", "", "special", None),
            ("0510", "#R4", "", "special", None),
            ("0512", "#R5", "", "special", None),
            ("0500", "#R4", "#R2", "resupply_ammo", 102),
            ("0502", "#R5", "#R2", "resupply_lives", 102),
            ("0600", "#R1", "", "penalty", None),
        ],
    )
    def test_code_gives_its_row(
        self,
        code: str,
        actor: str,
        target: str,
        event_type: str,
        target_id: int | None,
    ) -> None:
        record = build(TdfBuilder().event(10_700, code, actor, target))
        (row,) = record.rows
        assert row["event_type"] == event_type
        assert (row["actor_id"], row["target_id"]) == (IDS[actor], target_id)
        assert row["timestamp"] == 21

    @pytest.mark.parametrize("code", ["0900", "0902", "0777"])
    def test_other_codes_give_no_row(self, code: str) -> None:
        assert build(TdfBuilder().event(1000, code, "#R1")).rows == []

    def test_a_lock_on_a_base_gives_no_row(self) -> None:
        assert build(TdfBuilder().event(1000, "0300", "#R1", "@B")).rows == []

    def test_an_actor_who_is_no_player_gives_no_row(self) -> None:
        assert build(TdfBuilder().event(1000, "0205", "@B", "#R1")).rows == []

    @pytest.mark.parametrize(("base", "base_id"), [("@R", 13), ("@B", 14), ("@N", 15)])
    def test_base_ids(self, base: str, base_id: int) -> None:
        actor = "#B1" if base == "@R" else "#R1"
        record = build(
            TdfBuilder()
            .event(1000, "0203", actor, base)
            .event(2000, "0204", actor, base)
        )
        assert [r["metadata"]["base_id"] for r in record.rows] == [base_id, base_id]

    def test_an_awarded_base_is_not_a_capture_by_shooting(self) -> None:
        record = build(
            TdfBuilder()
            .event(1000, "0204", "#R1", "@N")
            .event(2000, "0B03", "#R1", "@B")
        )
        taken, awarded = record.rows
        assert "shots_remaining" in taken["metadata"]
        assert taken["description"] == "Commander R captures base neutral"
        assert "shots_remaining" not in awarded["metadata"]
        assert awarded["description"] == "Commander R awarded opposing base"

    def test_only_an_awarded_base_is_marked_awarded(self) -> None:
        # IMPORT-09: the Scoring burst label reads this mark.
        record = build(
            TdfBuilder()
            .event(1000, "0204", "#R1", "@N")
            .event(2000, "0B03", "#R1", "@B")
        )
        taken, awarded = record.rows
        assert "awarded" not in taken["metadata"]
        assert awarded["metadata"]["awarded"] is True

    def test_a_missile_names_friendly_fire(self) -> None:
        record = build(
            TdfBuilder()
            .event(1000, "0306", "#R1", "#B2")
            .event(5000, "0306", "#R1", "#R2")
        )
        metas = [r["metadata"] for r in record.rows]
        assert [m["friendly_fire"] for m in metas] == [False, True]
        assert [m["result"] for m in metas] == ["hit", "hit"]
        assert (metas[0]["actor_role"], metas[0]["target_role"]) == (
            "commander",
            "heavy",
        )

    def test_a_lock_lasts_to_its_launch(self) -> None:
        record = build(
            TdfBuilder()
            .event(10_000, "0300", "#R1", "#B2")
            .event(12_000, "0306", "#R1", "#B2")
            .event(20_000, "0300", "#R1", "#B3")
            .event(30_000, "0300", "#R1", "#B4")
            .event(31_500, "0304", "#R1", "#B4")
        )
        locks = [r for r in record.rows if r["event_type"] == "locking"]
        assert [r["metadata"]["lock_ticks"] for r in locks] == [4, 2, 3]


class TestRecordedValues:
    """D5: the log's own counters land on the right row."""

    def hit(self, ms: int, *, before: bool) -> TdfBuilder:
        b = TdfBuilder()
        changes = [
            (11, 0, "#B3", 0, 15),
            (5, ms, "#R1", 0, 100, 100),
            (11, ms, "#B3", -1, 14),
        ]
        if before:
            return b.add(*changes).event(ms, "0206", "#R1", "#B3")
        return b.event(ms, "0206", "#R1", "#B3").add(*changes)

    @pytest.mark.parametrize("before", [True, False])
    def test_a_change_before_or_after_its_event(self, before: bool) -> None:
        row = only(build(self.hit(1000, before=before)), "tag")
        assert row["points_awarded"] == 100
        assert row["metadata"]["actor_points"] == 100
        assert row["metadata"]["target_lives"] == 14

    def test_a_down_is_marked_on_the_row_that_caused_it(self) -> None:
        b = TdfBuilder().event(999, "0206", "#R1", "#B3").down(1001, "#B3")
        assert only(build(b), "tag")["metadata"]["downs"] == [203]

    def test_a_hit_with_no_down_marks_none(self) -> None:
        b = TdfBuilder().event(1000, "0205", "#R1", "#B2")
        assert "downs" not in only(build(b), "tag")["metadata"]

    def test_another_players_change_goes_in_targets(self) -> None:
        b = TdfBuilder().event(1000, "0512", "#R5")
        b.add((11, 0, "#R3", 0, 10), (11, 1001, "#R3", 5, 15))
        (target,) = only(build(b), "special")["metadata"]["targets"]
        assert (target["pid"], target["lives"]) == (103, 15)

    def test_a_change_prefers_a_row_of_its_own_player(self) -> None:
        b = TdfBuilder().event(1000, "0206", "#R1", "#B3")
        b.event(1010, "0201", "#B1").add((5, 1010, "#R1", 0, 100, 100))
        record = build(b)
        assert only(record, "tag")["points_awarded"] == 100
        assert only(record, "miss")["points_awarded"] == 0

    def test_a_row_that_hit_the_player_is_their_own_too(self) -> None:
        b = TdfBuilder().event(1000, "0206", "#R1", "#B3")
        b.event(1040, "0201", "#R2").add((5, 1040, "#B3", 0, -20, -20))
        record = build(b)
        assert only(record, "tag")["metadata"]["target_points"] == -20
        assert "targets" not in only(record, "miss")["metadata"]

    def test_two_awards_at_one_moment_get_one_change_each(self) -> None:
        b = TdfBuilder().event(1000, "0B03", "#R1", "@B")
        b.add((5, 1000, "#R1", 0, 1001, 1001)).event(1000, "0B03", "#R1", "@N")
        b.add((5, 1000, "#R1", 1001, 1001, 2002))
        assert [r["points_awarded"] for r in build(b).rows] == [1001, 1001]

    def test_one_players_changes_never_go_back_in_time(self) -> None:
        """The second change is nearest an earlier row; it stays on the later one."""
        b = TdfBuilder().event(1000, "0206", "#R1", "#B3").event(1040, "0201", "#R1")
        b.add((12, 0, "#R1", 0, 30), (12, 1040, "#R1", -1, 29))
        b.add((12, 1001, "#R1", -1, 28))
        assert [r["metadata"]["actor_shots"] for r in build(b).rows] == [30, 28]

    def test_a_change_far_from_every_event_is_kept(self) -> None:
        b = TdfBuilder().event(1000, "0201", "#B1").event(9000, "0201", "#B1")
        b.add((5, 8000, "#R1", 0, -500, -500))
        (target,) = build(b).rows[1]["metadata"]["targets"]
        assert (target["pid"], target["points"]) == (101, -500)

    def test_an_old_log_leaves_lives_and_shots_out(self) -> None:
        row = only(build(TdfBuilder().event(1000, "0206", "#R1", "#B3")), "tag")
        assert row["metadata"]["actor_lives"] is None
        assert row["metadata"]["target_shots"] is None


class TestSp:
    """D6."""

    def sp(self, b: TdfBuilder) -> list[int]:
        return [r["metadata"]["sp"] for r in build(b).rows]

    def test_what_earns_sp(self) -> None:
        b = TdfBuilder().event(1000, "0205", "#R1", "#B2")
        b.event(2000, "0306", "#R1", "#B2").event(3000, "0204", "#R1", "@B")
        assert self.sp(b) == [1, 3, 8]

    def test_what_earns_none(self) -> None:
        b = TdfBuilder().event(1000, "0205", "#R1", "#R2")
        b.event(2000, "0306", "#R1", "#R2").event(3000, "0B03", "#R1", "@B")
        b.event(4000, "0203", "#R1", "@N").event(5000, "0205", "#R2", "#B1")
        assert self.sp(b) == [0, 0, 0, 0, 0]

    def test_a_special_spends_its_cost(self) -> None:
        b = TdfBuilder()
        for i in range(12):
            b.event(1000 * i, "0205", "#R3", "#B2")
        b.event(20_000, "0400", "#R3")
        assert self.sp(b)[-2:] == [12, 2]

    def test_the_bank_stops_at_99(self) -> None:
        b = TdfBuilder()
        for i in range(20):
            b.event(1000 * i, "0204", "#R1", "@B")
        assert self.sp(b)[-2:] == [95, 99]


class TestNukes:
    """D7."""

    def test_a_detonation(self) -> None:
        b = TdfBuilder().event(10_000, "0404", "#R1").event(14_000, "0405", "#R1")
        b.add((5, 14_000, "#R1", 0, 500, 500))
        armed, fired = build(b).rows
        assert armed["description"] == "Commander R activates nuke"
        assert armed["metadata"]["fires_at"] == 28
        assert fired["points_awarded"] == 500
        assert "targets" in fired["metadata"]

    @pytest.mark.parametrize(
        ("code", "actor"), [("0206", "#B3"), ("0405", "#B1"), ("0500", "#R4")]
    )
    def test_a_down_cancels_it(self, code: str, actor: str) -> None:
        b = TdfBuilder().event(10_000, "0404", "#R1")
        b.event(12_000, code, actor, "" if code == "0405" else "#R1")
        b.down(12_002, "#R1")
        record = build(b)
        cancel = only(record, "nuke_cancelled")
        assert (cancel["actor_id"], cancel["timestamp"]) == (101, 24)
        assert record.rows[0]["metadata"]["fires_at"] == 24
        assert record.totals["#R1"].counters.own_specials_cancelled == 1

    def test_nukes_cancelled_at_one_moment_keep_their_order(self) -> None:
        b = TdfBuilder().event(10_000, "0404", "#B1").event(11_000, "0404", "#R1")
        rows = build(b.down(12_000, "#R1", "#B1")).rows
        cancels = [r["actor_id"] for r in rows if r["event_type"] == "nuke_cancelled"]
        assert cancels == [r["actor_id"] for r in rows[:2]]

    def test_an_unfinished_nuke_arms_to_the_end(self) -> None:
        record = build(TdfBuilder().event(899_000, "0404", "#R1"))
        assert types(record) == ["special"]
        assert record.rows[0]["metadata"]["fires_at"] > record.duration_ticks

    def test_each_activation_ends_on_its_own(self) -> None:
        b = TdfBuilder().event(10_000, "0404", "#R1").down(11_000, "#R1")
        b.event(50_000, "0404", "#R1").event(54_000, "0405", "#R1")
        record = build(b)
        assert types(record) == ["special", "nuke_cancelled", "special", "special"]
        assert record.totals["#R1"].counters.specials_used == 2
        assert record.totals["#R1"].counters.own_specials_cancelled == 1

    def test_a_later_activations_down_does_not_cancel_the_first(self) -> None:
        b = TdfBuilder().event(10_000, "0404", "#R1")
        b.event(50_000, "0404", "#R1").down(51_000, "#R1")
        record = build(b)
        assert types(record) == ["special", "special", "nuke_cancelled"]
        assert record.rows[0]["metadata"]["fires_at"] > record.duration_ticks

    def test_only_a_detonation_is_worth_points(self) -> None:
        """Playback and Highlights know a detonation by its 500 points."""
        b = TdfBuilder().event(1000, "0405", "#R1").event(9000, "0512", "#R5")
        b.add((5, 9000, "#R5", 0, 500, 500))
        assert [r["points_awarded"] for r in build(b).rows] == [500, 0]


class TestEliminations:
    """D8."""

    @pytest.mark.parametrize(
        ("code", "actor", "action"),
        [
            ("0206", "#R1", "tag"),
            ("0306", "#R1", "missile"),
            ("0405", "#R1", "nuke"),
            ("0206", "#B1", "tag"),
        ],
    )
    def test_the_last_hit_gets_the_credit(
        self, code: str, actor: str, action: str
    ) -> None:
        b = TdfBuilder().event(5000, "0206", "#R2", "#B3")
        b.event(10_000, code, actor, "" if code == "0405" else "#B3")
        b.event(11_900, "0201", "#R1").end("#B3", code="04", ms=12_010)
        record = build(b)
        row = only(record, "elimination")
        assert (row["actor_id"], row["target_id"]) == (IDS[actor], 203)
        assert row["timestamp"] == 20
        assert row["metadata"]["elimination_action"] == action
        assert types(record)[-2:] == ["elimination", "miss"]
        assert record.totals["#B3"].eliminated_at == 20

    def test_a_nuke_after_the_last_life_is_not_the_cause(self) -> None:
        """The end record comes 2 s late; the nuke fell in between."""
        b = TdfBuilder().event(10_000, "0206", "#R2", "#B3")
        b.event(11_000, "0405", "#R1").end("#B3", code="04", ms=12_010)
        assert only(build(b), "elimination")["actor_id"] == 102

    def test_recorded_lives_say_when(self) -> None:
        """``fps_sm5`` writes every end record at the end of the game."""
        record = build(fps_game())
        row = only(record, "elimination")
        assert (row["actor_id"], row["target_id"]) == (102, 203)
        assert row["timestamp"] == 80

    def test_a_nuke_after_the_recorded_last_life_is_not_the_cause(self) -> None:
        b = fps_game().event(50_000, "0405", "#R1")
        assert only(build(b), "elimination")["actor_id"] == 102

    def test_a_hit_on_someone_else_is_not_the_cause(self) -> None:
        b = TdfBuilder().event(10_000, "0206", "#R2", "#B3")
        b.event(11_000, "0206", "#R1", "#B4").end("#B3", code="04", ms=13_100)
        assert only(build(b), "elimination")["actor_id"] == 102

    def test_a_nuke_by_a_teammate_is_not_a_hit(self) -> None:
        b = TdfBuilder().event(10_000, "0206", "#R2", "#B3")
        b.event(11_000, "0405", "#B1").end("#B3", code="04", ms=13_100)
        assert only(build(b), "elimination")["actor_id"] == 102

    def test_with_no_hit_the_player_is_the_actor(self) -> None:
        b = TdfBuilder().event(1000, "0201", "#R1").end("#B3", code="04", ms=30_000)
        row = only(build(b), "elimination")
        assert (row["actor_id"], row["target_id"], row["timestamp"]) == (203, 203, 60)

    @pytest.mark.parametrize("code", ["01", "02"])
    def test_leaving_or_surviving_is_not_elimination(self, code: str) -> None:
        b = TdfBuilder().event(10_000, "0206", "#R2", "#B3").end("#B3", code=code)
        record = build(b)
        assert types(record) == ["tag"]
        assert record.totals["#B3"].eliminated_at is None

    def test_a_side_is_out_when_all_its_players_are(self) -> None:
        b = TdfBuilder()
        for n in range(1, 6):
            b.event(n * 1000, "0206", "#R1", f"#B{n}")
            b.end(f"#B{n}", code="04", ms=n * 1000 + 2005)
        record = build(b)
        assert record.eliminated_at("blue") == 10
        assert record.eliminated_at("red") is None

    def test_one_player_who_left_keeps_the_side_in(self) -> None:
        b = TdfBuilder()
        for n in range(1, 6):
            b.event(n * 1000, "0206", "#R1", f"#B{n}")
            b.end(f"#B{n}", code="04" if n < 5 else "01", ms=n * 1000 + 2005)
        assert build(b).eliminated_at("blue") is None


class TestTotals:
    """D9."""

    def test_end_values_come_from_the_end_records(self) -> None:
        totals = build(fps_game()).totals
        assert totals["#R1"].counters.points_scored == 600
        assert (totals["#B5"].final_lives, totals["#R3"].final_shots) == (17, 39)
        assert (totals["#B2"].starting_missiles, totals["#B2"].final_missiles) == (5, 4)
        assert totals["#B3"].starting_lives == 5
        assert totals["#B5"].counters.lives_lost_to_nukes == 3

    def test_the_end_record_has_the_last_word_on_score(self) -> None:
        b = TdfBuilder().event(1000, "0201", "#R1").end("#R1", score=700)
        assert build(b).totals["#R1"].counters.points_scored == 700

    def test_medic_hits_come_from_the_end_records(self) -> None:
        b = TdfBuilder().stat("#R1", medic_hits=4, medic_nuked=6)
        totals = build(b).totals["#R1"]
        assert totals.medic_hits == 4
        assert totals.counters.medic_lives_removed_from_nuke == 6

    def test_an_old_logs_missiles_are_counted(self) -> None:
        b = TdfBuilder().event(1000, "0306", "#R1", "#B2")
        b.event(2000, "0304", "#R1", "#B2").event(3000, "0301", "#R1", "@B")
        b.event(4000, "0303", "#R1", "@B")
        record = build(b)
        assert record.totals["#R1"].final_missiles == 1
        assert [r["metadata"]["actor_missiles"] for r in record.rows] == [4, 3, 2, 1]
        assert record.totals["#R1"].counters.missiles_landed == 1

    def test_counts(self) -> None:
        b = TdfBuilder().event(1000, "0205", "#R3", "#B1")
        b.event(2000, "0206", "#R3", "#B1").event(3000, "0205", "#R3", "#R2")
        b.event(4000, "0201", "#R3").event(5000, "0500", "#R4", "#R3")
        totals = build(b).totals
        scout = totals["#R3"]
        assert (scout.counters.tags_made, scout.counters.shots_missed) == (2, 1)
        assert scout.specific_tags == {"7": {"tags": 2}, "2": {"tags": 1}}
        assert totals["#B1"].counters.times_tagged == 2
        assert totals["#R4"].counters.resupplies_given == 1

    def test_time_in_each_state(self) -> None:
        b = TdfBuilder(end_ms=20_000).event(5000, "0206", "#R1", "#B3")
        b.add((9, 5000, "#B3", 3), (9, 9000, "#B3", 2), (9, 13_000, "#B3", 0))
        scout = build(b).totals["#B3"]
        assert (
            scout.ticks_active,
            scout.ticks_not_targetable,
            scout.ticks_reset_window,
        ) == (24, 8, 8)

    def test_no_time_counts_after_elimination(self) -> None:
        b = TdfBuilder(end_ms=20_000).event(5000, "0206", "#R1", "#B3")
        b.down(5000, "#B3").end("#B3", code="04", ms=7005)
        scout = build(b).totals["#B3"]
        assert (scout.ticks_active, scout.ticks_not_targetable) == (10, 0)

    def test_a_team_hit_is_not_a_time_tagged(self) -> None:
        b = TdfBuilder().event(5000, "0206", "#R1", "#R3")
        b.add((9, 5000, "#R3", 3), (9, 9000, "#R3", 2))
        b.event(10_000, "0206", "#R1", "#R3")
        counters = build(b).totals["#R3"].counters
        assert (counters.times_tagged, counters.times_tagged_in_reset_window) == (0, 0)

    def test_a_tag_in_the_reset_window_is_counted(self) -> None:
        b = TdfBuilder().event(5000, "0206", "#R1", "#B3")
        b.add((9, 5000, "#B3", 3), (9, 9000, "#B3", 2))
        b.event(10_000, "0206", "#R1", "#B3")
        counters = build(b).totals["#B3"].counters
        assert counters.times_tagged_in_reset_window == 1

    def test_the_duration_is_the_games(self) -> None:
        assert build(TdfBuilder(end_ms=615_745)).duration_ticks == 1231
