"""IMPORT-04: ``POST /api/rounds/import/`` (spec #634)."""

from __future__ import annotations

import pytest
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.http import HttpResponse
from rest_framework.test import APIClient

from accounts.models import User
from laserforce_simulator.testing import assert_owner_only
from matches.forms import TdfUploadForm
from matches.models import ActualGameLog, GameRound
from teams.models import Player, Team

from .tdf_fixtures import TdfBuilder, fps_game

pytestmark = pytest.mark.django_db

URL = "/api/rounds/import/"


@pytest.fixture
def user() -> User:
    return get_user_model().objects.create_user(email="me@example.com")


@pytest.fixture
def other() -> User:
    return get_user_model().objects.create_user(email="other@example.com")


def upload(data: bytes, user: User | None, name: str = "game.tdf") -> HttpResponse:
    # A server error must reach the test as a 500, not as the exception.
    client = APIClient(raise_request_exception=False)
    if user is not None:
        client.force_authenticate(user)
    return client.post(
        URL, {"tdf_file": SimpleUploadedFile(name, data)}, format="multipart"
    )


def assert_nothing_saved() -> None:
    for model in (GameRound, ActualGameLog, Player, Team):
        assert not model.objects.exists(), model


class TestUpload:
    def test_a_new_game_is_a_round_of_the_account(
        self, user: User, other: User
    ) -> None:
        response = upload(fps_game().data(), user, name="round1.tdf")
        assert response.status_code == 201
        game_round = GameRound.objects.get()
        assert response.json()["data"] == {
            "round_id": game_round.pk,
            "playback_url": f"http://testserver/rounds/{game_round.pk}/playback",
        }
        assert game_round.actual_game_log.filename == "round1.tdf"
        for path in ("", "playback/"):
            assert_owner_only(
                f"/api/rounds/{game_round.pk}/{path}", owner=user, other=other
            )

    def test_the_same_game_again_is_the_round_it_already_is(self, user: User) -> None:
        first = upload(fps_game().data(), user)
        again = upload(fps_game().data(), user)
        assert again.status_code == 200
        assert again.json()["data"] == first.json()["data"]
        assert GameRound.objects.count() == 1

    def test_another_account_gets_its_own_round(self, user: User, other: User) -> None:
        first = upload(fps_game().data(), user)
        second = upload(fps_game().data(), other)
        assert second.status_code == 201
        assert second.json()["data"] != first.json()["data"]


class TestRefusals:
    @pytest.mark.parametrize(
        ("data", "code", "message"),
        [
            (b"", "empty", "The submitted file is empty."),
            ("0\t2.7\t4-43".encode(), "invalid", "not UTF-16"),
            (b"\xff\xfe", "invalid", "not a Space Marines 5 game"),
            (fps_game().data()[:-1], "invalid", "text is damaged"),
            (TdfBuilder().add((5, 1000)).data(), "invalid", "is cut short"),
            (TdfBuilder().add((9, "x", "#R1", 3)).data(), "invalid", "not valid"),
            (TdfBuilder(mission_type="3").data(), "invalid", "Space Marines 5 game"),
            (
                TdfBuilder().add(*([(4, 5, "0201", "#R1")] * 15_001)).data(),
                "invalid",
                "too many records",
            ),
        ],
        ids="empty utf8 bom-only damaged short-row bad-number other-game rows".split(),
    )
    def test_a_bad_file_is_a_400_that_says_why(
        self, user: User, data: bytes, code: str, message: str
    ) -> None:
        response = upload(data, user)
        assert response.status_code == 400
        [error] = response.json()["errors"]
        assert (error["code"], error["field"]) == (code, "tdf_file")
        assert message in error["message"]
        assert_nothing_saved()

    def test_scores_too_long_to_print(self, user: User) -> None:
        # Python reads up to 4,300 digits; the sum of these two is one longer.
        nines = "9" * 4_300
        b = TdfBuilder()
        for ms in (1_000, 2_000):
            b.event(ms, "0206", "#R1", "#B1").add((5, ms, "#R1", 0, nines, 0))
        response = upload(b.data(), user)
        assert response.status_code == 400
        assert "not valid" in response.json()["errors"][0]["message"]
        assert_nothing_saved()

    def test_the_size_limit(self, user: User, monkeypatch: pytest.MonkeyPatch) -> None:
        assert TdfUploadForm.MAX_UPLOAD_BYTES == 10 * 1024 * 1024
        data = fps_game().data()
        monkeypatch.setattr(TdfUploadForm, "MAX_UPLOAD_BYTES", len(data) - 1)
        response = upload(data, user)
        assert response.status_code == 400
        [error] = response.json()["errors"]
        assert (error["code"], error["field"]) == ("too_large", "tdf_file")
        assert "too large" in error["message"]
        assert_nothing_saved()
        monkeypatch.setattr(TdfUploadForm, "MAX_UPLOAD_BYTES", len(data))
        assert upload(data, user).status_code == 201

    def test_no_file(self, user: User) -> None:
        client = APIClient()
        client.force_authenticate(user)
        response = client.post(URL, {}, format="multipart")
        assert response.status_code == 400
        [error] = response.json()["errors"]
        assert (error["code"], error["field"]) == ("required", "tdf_file")
        assert_nothing_saved()

    def test_an_anonymous_request(self) -> None:
        assert upload(fps_game().data(), None).status_code == 401
        assert_nothing_saved()
