"""IMPORT-13: a match file stored as Imported rounds, its endpoint and command."""

from __future__ import annotations

import gzip
from io import StringIO
from pathlib import Path
from typing import Any

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import CommandError, call_command
from django.http import HttpResponse
from rest_framework.test import APIClient

from accounts.host_keys import create_host_key
from accounts.models import HostKey, User
from laserforce_simulator.testing import assert_owner_only
from matches.forms import MatchFileUploadForm
from matches.match_file_import import import_match_file
from matches.models import ActualGameLog, GameEvent, GameRound, PlayerRoundState
from matches.services import round_scoreboard
from matches.tdf_import import DuplicateLogError, TdfImportError, import_tdf
from teams.models import Player, Team
from teams.services import _round_dict_from_state

from .match_file_fixtures import S9_TDF, V4_FILE, as_bytes, s9, two_rounds

pytestmark = pytest.mark.django_db

URL = "/api/match-files/"


@pytest.fixture
def user() -> User:
    return User.objects.create_user(email="me@example.com")


@pytest.fixture
def other() -> User:
    return User.objects.create_user(email="other@example.com")


def assert_nothing_saved() -> None:
    for model in (GameRound, ActualGameLog, Player, Team):
        assert not model.objects.exists(), model


def with_bot() -> dict[str, Any]:
    data = s9()
    data["roster"][2] |= {"bot": True, "bot_difficulty": "hard"}
    return data


class TestImport:
    def test_both_rounds_are_one_imported_game(self, user: User) -> None:
        rounds = import_match_file(as_bytes(two_rounds()), user=user, filename="m.json")
        logs = [r.actual_game_log for r in rounds]
        assert [log.round_in_game for log in logs] == [1, 2]
        assert logs[0].game_key and logs[0].game_key == logs[1].game_key
        assert all(log.is_match_file and log.filename == "m.json" for log in logs)
        assert all(r.manager == user and not r.is_simulated for r in rounds)
        assert rounds[0].date_played < rounds[1].date_played

    def test_two_matches_are_two_games(self, user: User) -> None:
        first = import_match_file(as_bytes(s9()), user=user)
        second = import_match_file(as_bytes(s9() | {"match_number": 2}), user=user)
        keys = {r.actual_game_log.game_key for r in first + second}
        assert len(keys) == 2

    def test_the_log_and_scores_are_the_tdfs(self, user: User, other: User) -> None:
        (ours,) = import_match_file(as_bytes(s9()), user=user)
        theirs = import_tdf(S9_TDF.read_bytes(), user=other)
        assert (ours.red_points, ours.blue_points) == (
            theirs.red_points,
            theirs.blue_points,
        )
        # Not the descriptions: an empty slot's name is the .tdf's "Red Heavy 2".
        fields = ("event_type", "timestamp", "points_awarded")
        assert list(ours.events.order_by("id").values_list(*fields)) == list(
            theirs.events.order_by("id").values_list(*fields)
        )

    def test_special_points_are_the_recorded_ones(self, user: User) -> None:
        data = s9()
        (game_round,) = import_match_file(as_bytes(data), user=user)
        cards = data["rounds"][0]["scorecards"]["cards"]
        want = sorted(
            (c["team"], c["role"], c["score"], c["special_points_left"]) for c in cards
        )
        states = game_round.player_states.values_list(
            "team_color", "role", "points_scored", "final_special"
        )
        assert sorted(states) == want

    def test_mvp_is_the_games_everywhere(self, user: User) -> None:
        data = s9()
        cards = data["rounds"][0]["scorecards"]["cards"]
        # Terms LF Sim's own formula could not reach.
        cards[0]["mvp_terms"] = {"accuracy": 1234, "own_medic_hits": -5000}
        (game_round,) = import_match_file(as_bytes(data), user=user)
        state = game_round.player_states.get(team_color="red", role="commander")
        assert state.get_mvp == -3.77
        assert _round_dict_from_state(state)["mvp"] == -3.77
        (row,) = [
            p
            for p in round_scoreboard(game_round)["red"]["players"]
            if p["player_id"] == state.player_id
        ]
        assert row["mvp_components"] == {"accuracy": 1.23, "own_medic_hits": -5}

    def test_nuke_cancels_come_from_the_card(self, user: User) -> None:
        (game_round,) = import_match_file(as_bytes(s9()), user=user)
        heavy = game_round.player_states.get(team_color="red", role="heavy")
        assert (heavy.enemy_nuke_cancels, heavy.ally_nuke_cancels) == (1, 0)

    def test_a_bot_is_marked_and_is_its_own_player(self, user: User) -> None:
        import_match_file(as_bytes(s9()), user=user)
        (game_round,) = import_match_file(as_bytes(with_bot()), user=user)
        (bot,) = [
            s for s in game_round.player_states.all() if s.recorded_card["is_bot"]
        ]
        assert bot.recorded_card["bot_difficulty"] == "hard"
        person = Player.objects.exclude(pk=bot.player_id).get(name="Tracer")
        assert person.laserforce_id != bot.player.laserforce_id

    @pytest.mark.parametrize(
        ("red", "blue", "winner"),
        [(0, 10_000, "blue"), (0, 0, "red"), (0, 5801, "draw")],
    )
    def test_the_winner_counts_the_elimination_bonus(
        self, user: User, red: int, blue: int, winner: str
    ) -> None:
        data = s9()
        teams = data["rounds"][0]["scorecards"]["teams"]
        teams["red"]["bonus"], teams["blue"]["bonus"] = red, blue
        (game_round,) = import_match_file(as_bytes(data), user=user)
        game_round = GameRound.objects.get(pk=game_round.pk)
        game_round.save()  # which works the winner out again
        want = {"red": game_round.team_red, "blue": game_round.team_blue}
        assert game_round.winner == want.get(winner)

    def test_a_test_match_is_marked(self, user: User) -> None:
        data = s9()
        events = data["rounds"][0]["events"]
        events.insert(1, events[1] | {"type": "debug_command", "data": {}})
        (marked,) = import_match_file(as_bytes(data), user=user)
        (real,) = import_match_file(as_bytes(s9()), user=user)
        assert marked.actual_game_log.is_test
        assert not real.actual_game_log.is_test

    def test_the_kept_file_reads_again(self, user: User) -> None:
        for game_round in import_match_file(as_bytes(two_rounds()), user=user):
            log = ActualGameLog.objects.get(game_round=game_round)
            game = log.read_game()
            assert f"round {log.round_in_game})" in game.mission_name
            assert game.positions

    def test_the_oldest_kept_version(self, user: User) -> None:
        rounds = import_match_file(V4_FILE.read_bytes(), user=user)
        assert rounds and all(r.events.exists() for r in rounds)

    def test_the_same_match_again_saves_nothing(self, user: User, other: User) -> None:
        data = as_bytes(two_rounds())
        first = import_match_file(data, user=user)
        # Packed another way, it is still the same match.
        with pytest.raises(DuplicateLogError) as caught:
            import_match_file(gzip.compress(data), user=user)
        assert caught.value.game_rounds == first
        assert GameRound.objects.count() == 2
        assert len(import_match_file(data, user=other)) == 2

    def test_a_bad_second_round_saves_nothing(self, user: User) -> None:
        data = two_rounds()
        data["rounds"][1]["scorecards"]["cards"][0]["role"] = "wizard"
        with pytest.raises(TdfImportError, match="damaged"):
            import_match_file(as_bytes(data), user=user)
        assert_nothing_saved()

    def test_a_tdf_round_has_no_recorded_card(self, user: User) -> None:
        game_round = import_tdf(S9_TDF.read_bytes(), user=user)
        assert game_round.recorded_winner == ""
        states = PlayerRoundState.objects.filter(game_round=game_round)
        assert {s.recorded_card for s in states} == {None}


def send(
    data: bytes | None, *, user: User | None = None, key: str = ""
) -> HttpResponse:
    client = APIClient(raise_request_exception=False)
    if user is not None:
        client.force_authenticate(user)
    if key:
        client.credentials(HTTP_AUTHORIZATION=f"HostKey {key}")
    files = {} if data is None else {"match_file": SimpleUploadedFile("m.gz", data)}
    return client.post(URL, files, format="multipart")


class TestEndpoint:
    def test_a_match_is_201_then_200(self, user: User, other: User) -> None:
        data = gzip.compress(as_bytes(two_rounds()))
        response = send(data, user=user)
        assert response.status_code == 201
        ids = list(GameRound.objects.order_by("id").values_list("id", flat=True))
        body = response.json()["data"]
        assert body == {
            "rounds": [
                {
                    "round_id": pk,
                    "playback_url": f"http://testserver/rounds/{pk}/playback",
                }
                for pk in ids
            ]
        }
        assert len(ids) == 2
        for path in ("", "events/", "playback/"):
            assert_owner_only(f"/api/rounds/{ids[0]}/{path}", owner=user, other=other)
        again = send(data, user=user)
        assert (again.status_code, again.json()["data"]) == (200, body)

    def test_a_bad_file_says_why(self, user: User) -> None:
        response = send(as_bytes(s9() | {"mode": "laserball"}), user=user)
        assert response.status_code == 400
        [error] = response.json()["errors"]
        assert (error["code"], error["field"]) == ("invalid", "match_file")
        assert "Space Marines 5" in error["message"]
        assert_nothing_saved()

    def test_no_file_and_too_large(
        self, user: User, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        assert send(None, user=user).json()["errors"][0]["code"] == "required"
        monkeypatch.setattr(MatchFileUploadForm, "MAX_UPLOAD_BYTES", 10)
        response = send(as_bytes(s9()), user=user)
        assert response.status_code == 400
        assert response.json()["errors"][0]["code"] == "too_large"

    def test_nobody(self) -> None:
        response = send(as_bytes(s9()))
        assert response.status_code == 401
        assert response["WWW-Authenticate"].startswith("Bearer")
        assert_nothing_saved()


class TestHostKey:
    def test_a_host_sends_a_match_to_its_account(self, user: User) -> None:
        key = create_host_key(user, "arena pc")
        assert send(as_bytes(s9()), key=key).status_code == 201
        assert GameRound.objects.get().manager == user

    def test_the_key_itself_is_not_stored(self, user: User) -> None:
        key = create_host_key(user, "arena pc")
        assert key not in str(HostKey.objects.values().get())

    def test_a_key_that_does_not_work(self, user: User) -> None:
        key = create_host_key(user, "arena pc")
        assert send(as_bytes(s9()), key="wrong").status_code == 401
        user.is_active = False
        user.save()
        assert send(as_bytes(s9()), key=key).status_code == 401
        user.is_active = True
        user.save()
        HostKey.objects.all().delete()
        assert send(as_bytes(s9()), key=key).status_code == 401
        assert_nothing_saved()

    def test_a_key_opens_nothing_else(self, user: User) -> None:
        client = APIClient()
        key = create_host_key(user, "arena pc")
        client.credentials(HTTP_AUTHORIZATION=f"HostKey {key}")
        for path in ("/api/rounds/", "/api/accounts/me/", "/api/teams/"):
            assert client.get(path).status_code == 401
        assert client.get(URL).status_code == 405


def run(command: str, *args: str) -> str:
    out = StringIO()
    call_command(command, *args, stdout=out)
    return out.getvalue()


class TestCommands:
    def test_import_match_file(self, user: User, tmp_path: Path) -> None:
        path = tmp_path / "m.json"
        path.write_bytes(as_bytes(two_rounds()))
        out = run("import_match_file", str(path), "--user", user.email)
        for game_round in GameRound.objects.all():
            assert str(game_round.pk) in out
        assert GameEvent.objects.exists()
        with pytest.raises(CommandError, match="already imported"):
            run("import_match_file", str(path), "--user", user.email)
        with pytest.raises(CommandError, match="No account"):
            run("import_match_file", str(path), "--user", "no@example.com")
        with pytest.raises(CommandError, match="Cannot read"):
            run("import_match_file", str(tmp_path / "none"), "--user", user.email)

    def test_host_key(self, user: User) -> None:
        args = ("host_key", "--user", user.email, "--name", "arena pc")
        key = run(*args).split()[-1]
        assert send(as_bytes(s9()), key=key).status_code == 201
        with pytest.raises(CommandError, match="already has"):
            run(*args)
        run(*args, "--revoke")
        assert send(as_bytes(s9()), key=key).status_code == 401
        with pytest.raises(CommandError, match="no key"):
            run(*args, "--revoke")
