"""/api/lobbies/ over HTTP: what it takes, what it refuses and what it never shows."""

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any

import pytest
from django.contrib.admin.sites import site
from django.test import Client
from rest_framework.test import APIClient

from accounts.models import User
from lobbies import views
from lobbies.blocks import BlockList
from lobbies.board import Board
from lobbies.models import LobbyBlock

URL = "/api/lobbies/"
HOME = "8.8.8.8"
AWAY = "1.1.1.1"
KEY = "0123456789abcdef" * 2
LISTING: dict[str, Any] = {
    "name": "Zed's lobby",
    "kind": "listen",
    "hosted_by": "Zed",
    "map": "sacramento",
    "players": 3,
    "max_players": 12,
    "lobby_mode": "pick",
    "phase": "waiting",
    "build": "v0.4.0",
    "protocol": 7,
}
REPORT: dict[str, Any] = {
    **LISTING,
    "key": KEY,
    "udp": {"address": HOME, "port": 24500},
    "lan": {"address": "192.168.1.20", "port": 24500},
}


@pytest.fixture(autouse=True)
def _fresh(monkeypatch: pytest.MonkeyPatch, settings: Any) -> Iterator[None]:
    settings.LOBBIES_HERE = True
    settings.LOBBIES_BEHIND_TAILSCALE = True
    monkeypatch.setattr(views, "board", Board())
    monkeypatch.setattr(views, "block_list", BlockList())
    yield


def through_funnel(address: str) -> dict[str, str]:
    return {"X-Forwarded-For": address, "Tailscale-Funnel-Request": "?1"}


def post(path: str, body: Any, address: str = HOME, **headers: str) -> Any:
    return Client().post(
        URL + path,
        body if isinstance(body, (str, bytes)) else json.dumps(body),
        content_type="application/json",
        headers={**through_funnel(address), **headers},
    )


def refused(response: Any) -> tuple[int, str]:
    assert list(response.json()) == ["error"]
    return response.status_code, response.json()["error"]


@pytest.mark.django_db
def test_a_lobby_from_report_to_join_to_removal() -> None:
    made = post("", REPORT)
    assert made.status_code == 200
    lobby_id = made.json()["id"]
    assert made.json() == {"ok": True, "id": lobby_id, "poll_ms": 2000}

    listed = Client().get(URL, headers=through_funnel(AWAY))
    assert listed.json() == {"lobbies": [{"id": lobby_id, **LISTING}]}
    assert "no-store" in listed["Cache-Control"]

    udp = {"address": AWAY, "port": 30000}
    joined = post(f"{lobby_id}/join/", {"protocol": 7, "udp": udp}, AWAY).json()
    assert joined == {
        "join": joined["join"],
        "via": "direct",
        "address": HOME,
        "port": 24500,
    }
    asked = post("joins/", {"key": KEY})
    assert asked.json() == {"joins": [{"join": joined["join"], **udp}], "poll_ms": 2000}

    assert post("remove/", {"key": KEY}).json() == {"ok": True}
    assert refused(post("remove/", {"key": KEY})) == (404, "not_listed")
    assert refused(post("joins/", {"key": KEY})) == (404, "not_listed")


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("name", ""),
        ("name", "x" * 65),
        ("name", "caf\u00e9"),
        ("name", 5),
        ("kind", "other"),
        ("hosted_by", ""),
        ("hosted_by", " Zed"),
        ("hosted_by", "x" * 17),
        ("hosted_by", "PLAYER 12"),
        ("map", "x" * 33),
        ("players", 13),
        ("players", -1),
        ("players", True),
        ("players", 2.5),
        ("max_players", 0),
        ("max_players", 100),
        ("lobby_mode", ""),
        ("phase", None),
        ("build", "x" * 33),
        ("protocol", 0),
        ("protocol", 65536),
        ("key", "A" * 32),
        ("key", "a" * 31),
        ("udp", None),
        ("udp", {"address": HOME}),
        ("udp", {"address": HOME, "port": 0}),
        ("udp", {"address": HOME, "port": 24500, "more": 1}),
        ("udp", {"address": "example.com", "port": 24500}),
        ("udp", {"address": "2001:4860:4860::8888", "port": 24500}),
        ("udp", {"address": "192.168.1.20", "port": 24500}),
        ("udp", {"address": "127.0.0.1", "port": 24500}),
        ("udp", {"address": "100.64.0.1", "port": 24500}),
        ("udp", {"address": "224.0.0.1", "port": 24500}),
        ("lan", None),
        ("lan", {"address": HOME, "port": 24500}),
        ("lan", {"address": "127.0.0.1", "port": 24500}),
    ],
)
def test_a_bad_field_is_named(field: str, value: Any) -> None:
    assert refused(post("", {**REPORT, field: value})) == (400, field)


@pytest.mark.django_db
def test_a_report_needs_every_field_but_lan() -> None:
    for field in REPORT:
        body = {name: value for name, value in REPORT.items() if name != field}
        if field == "lan":
            assert post("", body).status_code == 200
        else:
            assert refused(post("", body)) == (400, field)


@pytest.mark.django_db
def test_a_later_games_map_and_team_size_are_taken() -> None:
    later = {"map": "a_new_map", "lobby_mode": "draft", "phase": "x", "max_players": 20}
    assert post("", {**REPORT, **later}).status_code == 200


@pytest.mark.django_db
def test_whole_numbers_may_come_as_floats_and_leave_as_ints() -> None:
    body = {**REPORT, "players": 3.0, "udp": {"address": HOME, "port": 24500.0}}
    assert post("", body).status_code == 200
    answer = Client().get(URL, headers=through_funnel(AWAY)).content
    assert b'"players":3,' in answer


@pytest.mark.django_db
def test_a_dedicated_server_names_no_host() -> None:
    dedicated = {**REPORT, "kind": "dedicated"}
    assert refused(post("", dedicated)) == (400, "hosted_by")
    assert post("", {**dedicated, "hosted_by": ""}).status_code == 200


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("body", "status", "error"),
    [
        (b"", 400, "not_json"),
        (b"{", 400, "not_json"),
        (b"\xff", 400, "not_json"),
        (b"[" * 1000, 400, "not_json"),
        (b'{"protocol": NaN}', 400, "not_json"),
        (b"[]", 400, "not_an_object"),
        (b'{"port": 1}', 400, "unknown_field"),
        (b" " * 1025, 413, "too_large"),
    ],
)
def test_a_body_that_is_no_report(body: bytes, status: int, error: str) -> None:
    assert refused(post("", body)) == (status, error)


def test_a_web_page_elsewhere_cannot_post_a_plain_form() -> None:
    answer = Client().post(
        URL, json.dumps(REPORT), content_type="text/plain", headers=through_funnel(HOME)
    )
    assert refused(answer) == (400, "not_json")


def test_another_method_is_refused_as_an_object() -> None:
    assert refused(Client().put(URL)) == (405, "not_allowed")


@pytest.mark.django_db
def test_nobody_can_list_or_aim_a_game_at_someone_elses_address() -> None:
    assert refused(post("", REPORT, AWAY)) == (403, "address_mismatch")
    lobby_id = post("", REPORT).json()["id"]
    body = {"protocol": 7, "udp": {"address": "9.9.9.9", "port": 1}}
    assert refused(post(f"{lobby_id}/join/", body, AWAY)) == (403, "address_mismatch")
    assert views.board.mismatches == 2


@pytest.mark.django_db
def test_an_ipv6_request_does_not_match() -> None:
    answer = post("", REPORT, "2001:4860:4860::8888")
    assert refused(answer) == (403, "address_mismatch")


@pytest.mark.django_db
def test_only_the_private_network_skips_the_match() -> None:
    def status(headers: dict[str, str]) -> int:
        views.board = Board()
        return (
            Client()
            .post(URL, REPORT, content_type="application/json", headers=headers)
            .status_code
        )

    assert status({"X-Forwarded-For": "100.88.1.2"}) == 200
    assert status(through_funnel("100.88.1.2")) == 403
    assert status({"X-Forwarded-For": AWAY}) == 403
    # X-Real-IP is the sender's own word.
    assert status({**through_funnel(AWAY), "X-Real-IP": HOME}) == 403
    assert status({}) == 403


@pytest.mark.django_db
def test_without_tailscale_in_front_the_header_is_not_read(settings: Any) -> None:
    settings.LOBBIES_BEHIND_TAILSCALE = False
    for _ in range(60):
        answer = Client().get(URL, headers={"X-Forwarded-For": AWAY})
        assert answer.status_code == 200
    again = Client().get(URL, headers={"X-Forwarded-For": "9.9.9.9"})
    assert refused(again) == (429, "too_fast")


def test_a_process_that_does_not_hold_the_list_has_no_lobbies(settings: Any) -> None:
    settings.LOBBIES_HERE = False
    assert refused(Client().get(URL)) == (404, "not_here")


def staff_client(staff: bool = True) -> APIClient:
    client = APIClient()
    user = User.objects.create_user("staff@example.com", "pw", is_staff=staff)
    client.force_authenticate(user)
    return client


@pytest.mark.django_db
def test_staff_see_lobbies_by_name_without_an_address() -> None:
    lobby_id = post("", REPORT).json()["id"]
    answer = staff_client().get(URL + "manage/")
    data = answer.json()["data"]
    assert data == {
        "lobbies": [{"id": lobby_id, **LISTING}],
        "address_mismatches": 0,
    }
    for secret in (HOME, "192.168.1.20", "24500", KEY):
        assert secret not in answer.content.decode()


@pytest.mark.django_db
def test_only_staff_manage_lobbies() -> None:
    lobby_id = post("", REPORT).json()["id"]
    paths = [URL + "manage/", f"{URL}{lobby_id}/take-down/"]
    assert Client().get(paths[0]).status_code == 401
    assert Client().post(paths[1]).status_code == 401
    player = staff_client(staff=False)
    assert player.get(paths[0]).status_code == 403
    assert player.post(paths[1]).status_code == 403
    assert len(views.board.listed(0)) == 1


@pytest.mark.django_db
def test_removing_a_lobby_lets_its_host_open_another() -> None:
    lobby_id = post("", REPORT).json()["id"]
    client = staff_client()
    answer = client.post(f"{URL}{lobby_id}/take-down/", {"block": False}, format="json")
    assert answer.status_code == 200
    assert client.get(URL + "manage/").json()["data"]["lobbies"] == []
    assert not LobbyBlock.objects.exists()
    gone = client.post(f"{URL}{lobby_id}/take-down/", {}, format="json")
    assert gone.status_code == 404
    assert refused(post("", REPORT)) == (403, "blocked")
    assert post("", {**REPORT, "key": "c" * 32}).status_code == 200


@pytest.mark.django_db
def test_remove_and_block_keeps_the_address_out_and_unnamed() -> None:
    lobby_id = post("", REPORT).json()["id"]
    second = post("", {**REPORT, "key": "b" * 32}).json()["id"]
    other = post(
        "", {**REPORT, "key": "a" * 32, "udp": {"address": AWAY, "port": 1}}, AWAY
    )
    assert other.status_code == 200
    answer = staff_client().post(
        f"{URL}{lobby_id}/take-down/", {"block": True}, format="json"
    )
    assert answer.status_code == 200
    # Every lobby of that address goes.
    left = [entry["id"] for entry in views.board.listed(0)]
    assert second not in left and left == [other.json()["id"]]

    assert refused(post("", {**REPORT, "key": "c" * 32})) == (403, "blocked")
    body = {"protocol": 7, "udp": {"address": HOME, "port": 9}}
    assert refused(post(f"{left[0]}/join/", body)) == (403, "blocked")

    block = LobbyBlock.objects.get()
    assert (block.name, block.hosted_by) == ("Zed's lobby", "Zed")
    assert HOME not in repr(vars(block)) + str(block)
    assert LobbyBlock in site._registry


@pytest.mark.django_db
def test_deleting_a_block_lets_the_address_back_in() -> None:
    blocks = BlockList()
    blocks.add(HOME, "Zed's lobby", "Zed")
    assert blocks.holds(0, HOME) and not blocks.holds(0, AWAY)
    LobbyBlock.objects.all().delete()
    assert blocks.holds(5, HOME)
    assert not blocks.holds(10, HOME)


@pytest.mark.django_db
def test_blocking_twice_keeps_one_block() -> None:
    blocks = BlockList()
    blocks.add(HOME, "One", "Zed")
    blocks.add(HOME, "Two", "Zed")
    assert LobbyBlock.objects.count() == 1


def test_a_database_that_is_down_keeps_the_last_blocks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from django.db import OperationalError

    def down() -> None:
        raise OperationalError

    blocks = BlockList()
    monkeypatch.setattr("lobbies.blocks._stored", down)
    assert blocks.holds(0, HOME) is False
