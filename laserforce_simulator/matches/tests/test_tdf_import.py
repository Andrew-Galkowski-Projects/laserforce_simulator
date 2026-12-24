"""IMPORT-01: ``import_tdf``, its command and what reads the Round (spec #630)."""

from __future__ import annotations

from datetime import datetime, timezone
from io import StringIO
from pathlib import Path
from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model
from django.core.management import CommandError, call_command
from django.db import connection
from rest_framework.test import APIClient

from accounts.models import User
from laserforce_simulator.testing import assert_owner_only
from matches import tdf_import
from matches.models import ActualGameLog, GameEvent, GameRound, PlayerRoundState
from matches.playback import round_playback
from matches.services import (
    build_round_comparison,
    build_round_report_data,
    round_scoreboard,
    round_timeline,
)
from matches.sim_helpers.pdf_report import build_round_report
from matches.tdf_import import TdfImportError, import_tdf
from matches.tdf_parser import parse_tdf
from teams.models import Player, Team
from teams.role_benchmarks_orm import compute_benchmarks_uncached
from teams.services import resolve_import_teams

from .conftest import pdf_image_count
from .tdf_fixtures import TdfBuilder, fps_game

pytestmark = pytest.mark.django_db

SAMPLES = sorted(
    (
        Path(__file__).resolve().parents[3]
        / "Screenshots_and_video_examples"
        / "sample_games"
    ).glob("*.tdf")
)


@pytest.fixture
def user() -> User:
    return get_user_model().objects.create_user(email="me@example.com")


@pytest.fixture
def other() -> User:
    return get_user_model().objects.create_user(email="other@example.com")


def last_snapshots(game_round: GameRound) -> dict[int, dict]:
    players = round_playback(game_round)["players"]
    return {p["id"]: p["snapshots"][-1] for p in players}


class TestImport:
    def test_stores_a_standalone_finished_round(self, user: User) -> None:
        game_round = import_tdf(fps_game().data(), user=user, filename="g.tdf")
        game_round.refresh_from_db()
        assert game_round.match is None and game_round.manager == user
        assert game_round.is_completed and not game_round.is_simulated
        assert (game_round.fidelity, game_round.rng_seed) == ("full", None)
        assert game_round.date_played == datetime(
            2026, 4, 5, 19, 30, tzinfo=timezone.utc
        )
        assert (game_round.red_points, game_round.blue_points) == (1601, 460)
        assert game_round.winner == game_round.team_red
        assert game_round.team_red.name == "Fire Team"
        kinds = [h["kind"] for h in game_round.highlights_json]
        assert "nuke_detonation" in kinds and "first_elimination" in kinds

    def test_a_burst_with_base_awards_says_so(self, user: User) -> None:
        # IMPORT-09: the wipe's Base awards (0B03) are named in the burst label.
        b = fps_game()
        b.event(45_000, "0B03", "#R2", "@B").add((5, 45_000, "#R2", 0, 1001, 1101))
        b.event(45_000, "0B03", "#R2", "@N").add((5, 45_000, "#R2", 0, 1001, 2102))
        game_round = import_tdf(b.data(), user=user)
        (burst,) = [
            h for h in game_round.highlights_json if h["kind"] == "scoring_burst"
        ]
        assert burst["team"] == "red"
        assert burst["label"].endswith("(2,002 from base awards)")

    def test_the_last_snapshots_are_the_logs_own_end_values(self, user: User) -> None:
        game_round = import_tdf(fps_game().data(), user=user)
        log = game_round.actual_game_log
        game, last = log.read_game(), last_snapshots(game_round)
        assert len(last) == 10
        for entity, player_id in log.entity_players.items():
            snap = last[player_id]
            assert (snap["score"], snap["lives"], snap["shots"]) == (
                game.ends[entity].score,
                game.stats[entity].lives_left,
                game.stats[entity].shots_left,
            ), entity

    def test_the_last_snapshots_agree_with_the_scoreboard(self, user: User) -> None:
        game_round = import_tdf(fps_game().data(), user=user)
        last = last_snapshots(game_round)
        board = round_scoreboard(game_round)
        for row in board["red"]["players"] + board["blue"]["players"]:
            snap = last[row["player_id"]]
            assert snap["score"] == row["points_scored"]
            assert snap["lives"] == row["final_lives"]
            assert snap["tags"] == row["tags_made"]
            assert snap["misses"] == row["shots_used"] - row["tags_made"]
            assert snap["sp"] == row["final_special"]
            assert snap["eliminated"] == row["is_eliminated"]
            state = PlayerRoundState.objects.get(
                game_round=game_round, player_id=row["player_id"]
            )
            assert snap["missiles"] == state.final_missiles

    def test_keeps_the_file_the_positions_and_who_is_who(self, user: User) -> None:
        data = fps_game().data()
        import_tdf(data, user=user, filename="g.tdf")
        log = ActualGameLog.objects.get()
        game = log.read_game()
        assert (log.filename, log.map_key, log.duration_ticks) == (
            "g.tdf",
            "greybox",
            120,
        )
        assert log.has_counters
        assert [p.x for p in game.positions] == [1.5, 2.0]
        assert game.arena is not None and game.arena.width == 40.0
        commander = Player.objects.get(pk=log.entity_players["#R1"])
        assert commander.name == "Commander R"

    def test_deleting_the_round_deletes_the_log(self, user: User) -> None:
        import_tdf(fps_game().data(), user=user).delete()
        assert not ActualGameLog.objects.exists()

    def test_uneven_teams_import(self, user: User) -> None:
        b = TdfBuilder().event(1000, "0206", "#R1", "#B1")
        b.players = b.players[:6]
        game_round = import_tdf(b.data(), user=user)
        assert game_round.player_states.filter(team_color="blue").count() == 1

    def test_a_wiped_side_is_eliminated(self, user: User) -> None:
        b = TdfBuilder().event(1000, "0206", "#R1", "#B1")
        b.players = b.players[:6]
        b.end("#B1", code="04", ms=3005)
        game_round = import_tdf(b.data(), user=user)
        assert game_round.blue_team_eliminated and not game_round.red_team_eliminated
        assert game_round.eliminated_at == 2

    def test_teams_of_one_name_stay_two(self, user: User) -> None:
        b = TdfBuilder(team_names=("Guests", "Guests"))
        game_round = import_tdf(b.data(), user=user)
        assert game_round.team_red.name == "Guests (red)"
        assert game_round.team_blue.name == "Guests (blue)"


class TestRefusals:
    def test_a_bad_file_says_why(self, user: User) -> None:
        with pytest.raises(TdfImportError, match="not UTF-16"):
            import_tdf(b"hello", user=user)

    def test_the_same_file_twice_names_the_round(self, user: User, other: User) -> None:
        data = fps_game().data()
        first = import_tdf(data, user=user)
        with pytest.raises(
            TdfImportError, match=f"already imported as Round {first.pk}"
        ):
            import_tdf(data, user=user)
        assert GameRound.objects.count() == 1
        assert import_tdf(data, user=other).pk != first.pk

    def test_a_failure_half_way_saves_nothing(self, user: User) -> None:
        with patch.object(
            tdf_import.ActualGameLog.objects, "create", side_effect=RuntimeError
        ):
            with pytest.raises(RuntimeError):
                import_tdf(fps_game().data(), user=user)
        for model in (GameRound, GameEvent, PlayerRoundState, Player, Team):
            assert not model.objects.exists(), model

    def test_a_number_too_big_to_store(self, user: User) -> None:
        b = TdfBuilder().add((5, 1000, "#R1", 0, 10**30, 10**30))
        b.event(1000, "0201", "#R1").end("#R1", score=10**30)
        with pytest.raises(TdfImportError, match="not valid"):
            import_tdf(b.data(), user=user)
        assert not Team.objects.exists()

    @pytest.mark.skipif(
        connection.vendor == "sqlite", reason="SQLite stores text of any length"
    )
    def test_text_too_long_to_store(self, user: User) -> None:
        b = TdfBuilder().add((101, "m" * 5_000, "Map", 0.0, 0.0, 40.0, 40.0))
        b.event(1000, "0201", "#R1")
        with pytest.raises(TdfImportError, match="cannot be stored"):
            import_tdf(b.data(), user=user)
        assert not Team.objects.exists()


class TestMatching:
    """D12."""

    def player_of(self, game_round: GameRound, entity: str) -> Player:
        ids = game_round.actual_game_log.entity_players
        return Player.objects.get(pk=ids[entity])

    def test_a_real_id_finds_a_renamed_player(self, user: User) -> None:
        first = import_tdf(TdfBuilder().data(), user=user)
        b = TdfBuilder(start="20260406193000", team_names=("Others", "Ice Team"))
        b.players[0] = ("#R1", "New Name", 0, 1)
        second = import_tdf(b.data(), user=user)
        player = self.player_of(second, "#R1")
        assert player == self.player_of(first, "#R1")
        assert (player.name, player.team.name) == ("Commander R", "Fire Team")
        assert Player.objects.count() == 10
        assert Team.objects.filter(name="Ice Team").count() == 1

    def test_a_real_callsign_with_another_id_is_another_player(
        self, user: User
    ) -> None:
        import_tdf(TdfBuilder().data(), user=user)
        b = TdfBuilder(start="20260406193000")
        b.players[0] = ("#Z9", "Commander R", 0, 1)
        player = self.player_of(import_tdf(b.data(), user=user), "#Z9")
        assert (player.name, player.laserforce_id) == ("Commander R (2)", "#Z9")

    def test_fps_sm5_matches_on_callsign(self, user: User) -> None:
        first = import_tdf(fps_game().data(), user=user)
        b = TdfBuilder(centre="0-0")
        b.players[0] = ("#P77", "Commander R", 0, 1)
        second = import_tdf(b.data(), user=user)
        assert self.player_of(second, "#P77") == self.player_of(first, "#R1")

    def test_fps_sm5_does_not_match_a_real_player(self, user: User) -> None:
        real = import_tdf(TdfBuilder().data(), user=user)
        fps = import_tdf(fps_game().data(), user=user)
        assert self.player_of(fps, "#R1") != self.player_of(real, "#R1")

    def test_twins_in_one_game_are_two_players_every_time(self, user: User) -> None:
        def game(start: str) -> bytes:
            b = TdfBuilder(centre="0-0", start=start)
            b.players[0] = ("#P1", "Bot", 0, 1)
            b.players[5] = ("#P2", "Bot", 1, 1)
            return b.data()

        first = import_tdf(game("20260405193000"), user=user)
        second = import_tdf(game("20260406193000"), user=user)
        ids = [r.actual_game_log.entity_players for r in (first, second)]
        assert ids[0]["#P1"] != ids[0]["#P2"]
        assert ids[0] == ids[1]

    def test_fps_sm5_matches_a_colour_named_slot_on_its_member_id(
        self, user: User
    ) -> None:
        # IMPORT-08: round 2 of an fps_sm5 match swaps the sides, and an unnamed
        # slot's name carries its colour, so only its member id stays the same.
        first = TdfBuilder(centre="0-0", members={"#B4": "bot-kilo"})
        first.players[8] = ("#B4", "Blue Ammo 11", 1, 4)
        first.event(1000, "0206", "#B4", "#R1")
        second = TdfBuilder(centre="0-0", start="20260405200000")
        second.players = [
            (pid, name, 1 - team, code) for pid, name, team, code in second.players
        ]
        second.players[8] = ("#B4", "Red Ammo 11", 0, 4)
        second.members = {"#B4": "bot-kilo"}
        second.event(1000, "0206", "#B4", "#R1")
        rounds = [import_tdf(b.data(), user=user) for b in (first, second)]
        player = self.player_of(rounds[0], "#B4")
        assert self.player_of(rounds[1], "#B4") == player
        assert (player.name, player.laserforce_id) == (
            "Blue Ammo 11",
            "fps_sm5:bot-kilo",
        )
        deltas = build_round_comparison(rounds[0], rounds[1], user)["deltas"]
        row = next(d for d in deltas if d["player_id"] == player.pk)
        assert row["role_a"] is not None and row["role_b"] is not None
        assert all(d["role_a"] and d["role_b"] for d in deltas), deltas

    def test_fps_sm5_member_id_finds_a_renamed_player(self, user: User) -> None:
        first = import_tdf(
            TdfBuilder(centre="0-0", members={"#R1": "acct-7"}).data(), user=user
        )
        b = TdfBuilder(centre="0-0", start="20260406193000", members={"#P9": "acct-7"})
        b.players[0] = ("#P9", "New Name", 0, 1)
        player = self.player_of(import_tdf(b.data(), user=user), "#P9")
        assert player == self.player_of(first, "#R1")
        assert player.name == "Commander R"

    def test_fps_sm5_member_id_is_not_matched_by_callsign(self, user: User) -> None:
        # A callsign-only log never takes a Player that has a member id, and a
        # member id never takes a callsign-only Player.
        with_id = import_tdf(
            TdfBuilder(centre="0-0", members={"#R1": "acct-7"}).data(), user=user
        )
        plain = import_tdf(
            TdfBuilder(centre="0-0", start="20260406193000").data(), user=user
        )
        assert self.player_of(plain, "#R1") != self.player_of(with_id, "#R1")
        assert self.player_of(plain, "#R1").name == "Commander R (2)"
        again = import_tdf(
            TdfBuilder(
                centre="0-0", start="20260407193000", members={"#R1": "acct-8"}
            ).data(),
            user=user,
        )
        assert self.player_of(again, "#R1") not in {
            self.player_of(plain, "#R1"),
            self.player_of(with_id, "#R1"),
        }

    def test_fps_sm5_member_id_is_not_a_real_entity_id(self, user: User) -> None:
        real = import_tdf(TdfBuilder().data(), user=user)
        fps = import_tdf(
            TdfBuilder(
                centre="0-0", start="20260406193000", members={"#R1": "#R1"}
            ).data(),
            user=user,
        )
        assert self.player_of(fps, "#R1") != self.player_of(real, "#R1")

    def test_a_real_logs_member_id_is_ignored(self, user: User) -> None:
        first = import_tdf(TdfBuilder(members={"#R1": "4-43-1"}).data(), user=user)
        b = TdfBuilder(start="20260406193000", members={"#Z9": "4-43-1"})
        b.players[0] = ("#Z9", "Commander R", 0, 1)
        second = import_tdf(b.data(), user=user)
        assert self.player_of(second, "#Z9") != self.player_of(first, "#R1")
        assert self.player_of(first, "#R1").laserforce_id == "#R1"

    def test_a_shared_member_id_saves_nothing(self, user: User) -> None:
        b = TdfBuilder(centre="0-0", members={"#R1": "acct-7", "#B1": "acct-7"})
        with pytest.raises(TdfImportError, match="share a member id"):
            import_tdf(b.data(), user=user)
        assert not Player.objects.exists()

    @pytest.mark.parametrize(
        "centre, member", [("0-0", ""), ("4-43", ""), ("0-0", "m")]
    )
    def test_matching_costs_no_query_per_player(
        self, user: User, centre: str, member: str, django_assert_max_num_queries
    ) -> None:
        # With a member, every player has one (IMPORT-08).
        members = {p[0]: f"{member}{p[0]}" for p in TdfBuilder().players if member}
        import_tdf(TdfBuilder(centre=centre, members=members).data(), user=user)
        game = parse_tdf(TdfBuilder(centre=centre, members=members).data())
        teams = tdf_import._teams(game, user)
        with django_assert_max_num_queries(1):
            found = tdf_import._players(game, teams, user)
        assert len(found) == 10

    @pytest.mark.parametrize("centre", ["0-0", "4-43"])
    def test_a_player_the_account_made_is_left_alone(
        self, user: User, centre: str
    ) -> None:
        team = Team.objects.create(name="Fire Team", manager=user)
        made = Player.objects.create(team=team, name="Commander R", laserforce_id="#R1")
        game_round = import_tdf(TdfBuilder(centre=centre).data(), user=user)
        assert self.player_of(game_round, "#R1") != made
        assert game_round.team_red != team

    @pytest.mark.parametrize("centre", ["0-0", "4-43"])
    def test_another_accounts_player_is_left_alone(
        self, user: User, other: User, centre: str
    ) -> None:
        data = TdfBuilder(centre=centre).data()
        theirs, mine = import_tdf(data, user=other), import_tdf(data, user=user)
        assert self.player_of(theirs, "#R1") != self.player_of(mine, "#R1")
        assert theirs.team_red != mine.team_red


class TestReaders:
    def test_playback_ends_when_the_game_did(self, user: User) -> None:
        b = TdfBuilder(end_ms=615_745).event(615_000, "0404", "#R1")
        payload = round_playback(import_tdf(b.data(), user=user))
        assert payload["duration_ticks"] == 1231
        commander = payload["players"][0]["snapshots"][-1]
        assert commander["nuking"]

    def test_a_nuke_lasts_until_its_down(self, user: User) -> None:
        b = TdfBuilder().event(10_000, "0404", "#R1")
        b.event(12_000, "0206", "#B3", "#R1").down(12_000, "#R1")
        snapshots = round_playback(import_tdf(b.data(), user=user))["players"][0][
            "snapshots"
        ]
        assert [(s["tick"], s["nuking"], s["downed_at"]) for s in snapshots] == [
            (0, False, None),
            (20, True, None),
            (24, False, 24),
        ]

    def test_an_old_logs_lives_and_shots_are_null(self, user: User) -> None:
        b = TdfBuilder().event(1000, "0206", "#R1", "#B3").down(1002, "#B3")
        payload = round_playback(import_tdf(b.data(), user=user))
        snapshots = [s for p in payload["players"] for s in p["snapshots"]]
        assert {(s["lives"], s["shots"]) for s in snapshots} == {(None, None)}
        assert [s["downed_at"] for s in snapshots if s["downed_at"]] == [2]

    def test_a_missed_missile_is_spent(self, user: User) -> None:
        b = TdfBuilder().event(1000, "0304", "#R1", "#B3")
        b.event(2000, "0306", "#R1", "#B3")
        payload = round_playback(import_tdf(b.data(), user=user))
        snapshots = payload["players"][0]["snapshots"]
        assert [s["missiles"] for s in snapshots] == [5, 4, 3]

    def test_a_targets_recorded_missiles_reach_its_snapshot(self, user: User) -> None:
        b = TdfBuilder().event(1000, "0206", "#R1", "#B2")
        b.add((13, 1000, "#B2", -1, 4))
        game_round = import_tdf(b.data(), user=user)
        heavy = game_round.actual_game_log.entity_players["#B2"]
        assert last_snapshots(game_round)[heavy]["missiles"] == 4

    def test_the_timeline_names_the_new_types(self, user: User) -> None:
        b = TdfBuilder().event(1000, "0206", "#R1", "#R3")
        b.event(2000, "0203", "#R1", "@B").event(3000, "0301", "#R1", "@B")
        b.event(4000, "0600", "#R1")
        events = round_timeline(import_tdf(b.data(), user=user))["events"]
        types = ["team_hit", "base_hit", "missile_miss", "penalty"]
        assert [e["event_type"] for e in events] == types
        assert set(types) <= {value for value, _ in GameEvent.EVENT_TYPES}

    @pytest.mark.parametrize(("known", "charts"), [(True, 4), (False, 2)])
    def test_the_pdf(self, user: User, known: bool, charts: int) -> None:
        b = fps_game() if known else TdfBuilder().event(1000, "0201", "#R1")
        game_round = import_tdf(b.data(), user=user)
        report = build_round_report_data(game_round)
        assert ("lives" in report["chart_series"]) is known
        assert pdf_image_count(build_round_report(report, watermark=False)) == charts

    def test_the_exported_pdf_is_not_marked_simulated(self, user: User) -> None:
        game_round = import_tdf(fps_game().data(), user=user)
        client = APIClient()
        client.force_authenticate(user)
        with patch(
            "matches.api_views.build_round_report", return_value=b"%PDF"
        ) as build:
            response = client.get(f"/api/rounds/{game_round.pk}/report/")
        assert response.status_code == 200, response.content
        assert build.call_args.kwargs["watermark"] is False

    def test_comparing_two_rounds_follows_the_side_not_the_players_team(
        self, user: User
    ) -> None:
        # fps_sm5 swaps the teams between a match's rounds, and a Player keeps
        # the Team they first appeared on.
        first = TdfBuilder(centre="0-0").event(1000, "0206", "#R1", "#B3")
        first.add((5, 1000, "#R1", 0, 100, 100))
        second = TdfBuilder(centre="0-0", start="20260405200000")
        second.players = [
            (pid, name, 1 - team, code) for pid, name, team, code in second.players
        ]
        second.event(1000, "0206", "#B3", "#R1").add((5, 1000, "#B3", 0, 100, 100))
        rounds = [import_tdf(b.data(), user=user) for b in (first, second)]
        comparison = build_round_comparison(rounds[0], rounds[1], user)
        by_name = {s["team_name"]: s for s in comparison["points_series"]}
        assert by_name["Fire Team"]["a"][-1][1] == 100
        assert by_name["Fire Team"]["b"][-1][1] == 100
        assert not by_name["Ice Team"]["b"]

    def test_a_roster_csv_leaves_an_imported_team_alone(self, user: User) -> None:
        mine = Team.objects.create(name="Fire Team", manager=user)
        import_tdf(TdfBuilder().data(), user=user)
        found = resolve_import_teams(["Fire Team", "Ice Team"], manager=user)
        assert found == {"Fire Team": mine}

    def test_role_benchmarks_ignore_it(self, user: User) -> None:
        before = compute_benchmarks_uncached(user=user)
        import_tdf(fps_game().data(), user=user)
        assert compute_benchmarks_uncached(user=user) == before

    @pytest.mark.parametrize("path", ["", "playback/", "timeline/"])
    def test_another_account_gets_404(self, user: User, other: User, path: str) -> None:
        game_round = import_tdf(fps_game().data(), user=user)
        assert_owner_only(
            f"/api/rounds/{game_round.pk}/{path}", owner=user, other=other
        )


class TestSamples:
    """The two real logs kept in the repo."""

    def test_both_are_there(self) -> None:
        assert len(SAMPLES) == 2

    @pytest.mark.parametrize("path", SAMPLES, ids=lambda p: p.stem)
    def test_imports_with_its_end_scores(self, user: User, path: Path) -> None:
        game_round = import_tdf(path.read_bytes(), user=user, filename=path.name)
        log = game_round.actual_game_log
        game, last = log.read_game(), last_snapshots(game_round)
        assert not log.has_counters
        for entity, player_id in log.entity_players.items():
            assert last[player_id]["score"] == game.ends[entity].score
        total = game_round.red_points + game_round.blue_points
        assert total == sum(game.ends[e.id].score for e in game.players)


class TestCommand:
    def run(self, *args: str) -> str:
        out = StringIO()
        call_command("import_tdf", *args, stdout=out)
        return out.getvalue()

    def test_imports_a_file(self, user: User, tmp_path: Path) -> None:
        path = tmp_path / "game.tdf"
        path.write_bytes(fps_game().data())
        out = self.run(str(path), "--user", user.email)
        game_round = GameRound.objects.get()
        assert f"Round {game_round.pk}" in out
        assert game_round.actual_game_log.filename == "game.tdf"

    def test_says_what_is_wrong(self, user: User, tmp_path: Path) -> None:
        bad = tmp_path / "bad.tdf"
        bad.write_bytes(b"hello")
        with pytest.raises(CommandError, match="not UTF-16"):
            self.run(str(bad), "--user", user.email)
        with pytest.raises(CommandError, match="Cannot read"):
            self.run(str(tmp_path / "none.tdf"), "--user", user.email)
        with pytest.raises(CommandError, match="No account"):
            self.run(str(bad), "--user", "nobody@example.com")
        with pytest.raises(CommandError, match="--user"):
            self.run(str(bad))
