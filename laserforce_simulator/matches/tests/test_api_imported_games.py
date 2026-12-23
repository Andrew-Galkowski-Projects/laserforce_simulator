"""IMPORT-07: ``GET /api/imported-games/`` and ``?imported=`` on rounds (spec #641 D4, D5)."""

from __future__ import annotations

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from accounts.models import User
from matches.models import GameRound
from matches.tdf_import import import_tdf
from matches.tests.conftest import make_team_with_slots

from .tdf_fixtures import TdfBuilder

pytestmark = pytest.mark.django_db

URL = "/api/imported-games/"


@pytest.fixture
def user() -> User:
    return get_user_model().objects.create_user(email="me@example.com")


@pytest.fixture
def api(user: User) -> APIClient:
    client = APIClient()
    client.force_authenticate(user)
    return client


def fps_round(n: int, start: str, map_name: str = "Greybox") -> bytes:
    return TdfBuilder(
        centre="0-0",
        mission=f"Space Marines 5 (fps_sm5, {map_name}, round {n})",
        start=start,
        end_ms=60_000,
    ).data()


def real_log(start: str) -> bytes:
    return TdfBuilder(start=start, end_ms=60_000).data()


def test_a_match_is_one_game_with_its_rounds_in_order(
    api: APIClient, user: User
) -> None:
    second = import_tdf(fps_round(2, "20260405193200"), user=user)
    first = import_tdf(fps_round(1, "20260405193000"), user=user)

    body = api.get(URL).json()

    assert body["meta"]["count"] == 1
    [game] = body["data"]
    assert game["key"] == first.actual_game_log.game_key
    assert game["map_name"] == "Greybox"
    assert game["started_at"].startswith("2026-04-05T19:30:00")
    assert [r["id"] for r in game["rounds"]] == [first.pk, second.pk]
    assert [r["round_in_game"] for r in game["rounds"]] == [1, 2]
    round_keys = set(game["rounds"][0])
    assert {"red_points", "blue_points", "winner_name", "team_red_name"} <= round_keys


def test_games_are_newest_first(api: APIClient, user: User) -> None:
    older = import_tdf(real_log("20260405193000"), user=user)
    newer = import_tdf(real_log("20260406193000"), user=user)

    games = api.get(URL).json()["data"]

    assert [g["rounds"][0]["id"] for g in games] == [newer.pk, older.pk]


def test_games_starting_together_come_in_key_order(api: APIClient, user: User) -> None:
    for end_ms in (60_000, 61_000, 62_000):  # three files, one start
        data = TdfBuilder(start="20260405193000", end_ms=end_ms).data()
        import_tdf(data, user=user)

    keys = [g["key"] for g in api.get(URL).json()["data"]]

    assert keys == sorted(keys)


def test_a_real_log_has_a_blank_map_and_no_round(api: APIClient, user: User) -> None:
    import_tdf(real_log("20260405193000"), user=user)

    [game] = api.get(URL).json()["data"]

    assert game["map_name"] == ""
    assert game["rounds"][0]["round_in_game"] is None


def test_pages_count_games_not_rounds(api: APIClient, user: User) -> None:
    for day in range(1, 22):
        import_tdf(real_log(f"202604{day:02d}193000"), user=user)
    import_tdf(fps_round(1, "20260501193000"), user=user)
    import_tdf(fps_round(2, "20260501193200"), user=user)

    first = api.get(URL).json()
    second = api.get(URL, {"page": 2}).json()

    assert first["meta"]["count"] == 22
    assert first["meta"]["total_pages"] == 2
    assert len(first["data"][0]["rounds"]) == 2
    assert len(second["data"]) == 2


def test_another_accounts_games_are_not_listed(api: APIClient, user: User) -> None:
    other = get_user_model().objects.create_user(email="other@example.com")
    import_tdf(real_log("20260405193000"), user=other)
    mine = import_tdf(real_log("20260406193000"), user=user)

    games = api.get(URL).json()["data"]

    assert [g["rounds"][0]["id"] for g in games] == [mine.pk]


def test_simulated_rounds_are_not_games(api: APIClient, user: User) -> None:
    red, _ = make_team_with_slots("Sim Red")
    blue, _ = make_team_with_slots("Sim Blue")
    GameRound.objects.create(round_number=1, team_red=red, team_blue=blue, manager=user)

    assert api.get(URL).json()["meta"]["count"] == 0


def test_anonymous_is_401() -> None:
    response = APIClient().get(URL)
    assert response.status_code == 401


def test_writes_are_not_allowed(api: APIClient) -> None:
    assert api.post(URL, {}).status_code == 405


# -- ?imported= on /api/rounds/ (D5) ---------------------------------------------


@pytest.fixture
def both(user: User) -> tuple[GameRound, GameRound]:
    red, _ = make_team_with_slots("Filter Red")
    blue, _ = make_team_with_slots("Filter Blue")
    simulated = GameRound.objects.create(
        round_number=1, team_red=red, team_blue=blue, manager=user
    )
    return simulated, import_tdf(real_log("20260405193000"), user=user)


@pytest.mark.parametrize("value, which", [("false", 0), ("true", 1)])
def test_rounds_filter_on_imported(
    api: APIClient, both: tuple[GameRound, GameRound], value: str, which: int
) -> None:
    body = api.get("/api/rounds/", {"imported": value, "single_round": "true"}).json()
    assert [r["id"] for r in body["data"]] == [both[which].pk]


def test_a_bad_imported_value_is_ignored_like_single_round(
    api: APIClient, both: tuple[GameRound, GameRound]
) -> None:
    # django-filter's BooleanFilter reads an unknown value as "not given".
    response = api.get("/api/rounds/", {"imported": "maybe"})
    assert response.status_code == 200
    assert response.json()["meta"]["count"] == 2
