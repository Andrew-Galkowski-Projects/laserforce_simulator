"""The lobby list in memory: limits, expiry and introducing a joiner to a host."""

from __future__ import annotations

from typing import Any

import pytest

from lobbies.board import Board
from lobbies.fields import Endpoint, Refused

HOST = Endpoint("8.8.8.8", 24500)
HOST_LAN = Endpoint("192.168.1.20", 24500)
JOINER = Endpoint("1.1.1.1", 30000)
LISTING: dict[str, Any] = {"name": "Zed's lobby", "hosted_by": "Zed", "protocol": 7}


def key(number: int) -> str:
    return f"{number:032x}"


def report(
    board: Board,
    now: float,
    number: int = 1,
    sender: str = "8.8.8.8",
    udp: Endpoint = HOST,
    lan: Endpoint | None = None,
    **changes: Any,
) -> str:
    return board.report(now, sender, key(number), {**LISTING, **changes}, udp, lan)


def refusal(call: Any, *args: Any, **kwargs: Any) -> tuple[str, int]:
    with pytest.raises(Refused) as caught:
        call(*args, **kwargs)
    return caught.value.key, caught.value.status


def test_a_reported_lobby_is_listed_without_any_address() -> None:
    board = Board()
    lobby_id = report(board, 0, lan=HOST_LAN)
    assert board.listed(1) == [{"id": lobby_id, **LISTING}]
    assert len(lobby_id) >= 22
    for secret in ("8.8.8.8", "192.168.1.20", "24500", key(1)):
        assert secret not in repr(board.listed(1))


def test_the_same_key_updates_its_lobby_and_keeps_its_id() -> None:
    board = Board()
    first = report(board, 0)
    assert report(board, 10, name="Renamed") == first
    assert [entry["name"] for entry in board.listed(10)] == ["Renamed"]


def test_lobbies_are_listed_oldest_first() -> None:
    board = Board()
    first, second = report(board, 0, 1), report(board, 1, 2)
    report(board, 5, 1)
    assert [entry["id"] for entry in board.listed(6)] == [first, second]


def test_a_lobby_not_reported_again_is_gone_after_30_seconds() -> None:
    board = Board()
    report(board, 0)
    assert len(board.listed(29.9)) == 1
    assert board.listed(30) == []


def test_a_report_too_soon_is_refused_and_changes_nothing() -> None:
    board = Board()
    report(board, 0)
    assert refusal(report, board, 1, name="Renamed") == ("too_fast", 429)
    assert board.listed(2)[0]["name"] == "Zed's lobby"
    assert board.listed(30) == []


def test_removing_a_lobby_is_no_way_round_the_report_gap() -> None:
    board = Board()
    report(board, 0)
    board.remove(0.5, key(1))
    assert refusal(report, board, 1) == ("too_fast", 429)
    report(board, 2)


def test_one_address_holds_four_lobbies() -> None:
    board = Board()
    for number in range(4):
        report(board, 0, number)
    assert refusal(report, board, 0, 4) == ("too_many_from_address", 429)
    report(board, 0, 5, sender="9.9.9.9")
    report(board, 10, 0)  # One it holds already can still report.


def test_a_lobby_moving_to_a_full_address_is_refused() -> None:
    board = Board()
    for number in range(4):
        report(board, 0, number)
    report(board, 0, 9, sender="9.9.9.9")
    assert refusal(report, board, 5, 9) == ("too_many_from_address", 429)


def test_an_address_cannot_churn_through_new_lobbies() -> None:
    board = Board()
    for number in range(8):
        report(board, 0, number)
        board.remove(0, key(number))
    assert refusal(report, board, 0, 8) == ("too_fast", 429)
    report(board, 2, 8)


def test_the_list_holds_200_lobbies() -> None:
    board = Board()
    for number in range(200):
        report(board, 0, number, sender=f"host {number}")
    assert refusal(report, board, 0, 200, sender="one more") == ("full", 429)


def test_only_the_key_removes_a_lobby() -> None:
    board = Board()
    report(board, 0)
    assert refusal(board.remove, 1, key(2)) == ("not_listed", 404)
    board.remove(1, key(1))
    assert board.listed(1) == []


def test_a_joiner_and_a_host_are_given_each_others_address() -> None:
    board = Board()
    lobby_id = report(board, 0)
    answer = board.join(1, "1.1.1.1", lobby_id, 7, JOINER)
    assert answer == {
        "join": answer["join"],
        "via": "direct",
        "address": "8.8.8.8",
        "port": 24500,
    }
    assert board.joins(2, key(1)) == [
        {"join": answer["join"], "address": "1.1.1.1", "port": 30000}
    ]
    assert board.joins(3, key(1)) == []


def test_a_joiner_in_the_hosts_own_home_is_given_its_lan_address() -> None:
    board = Board()
    lobby_id = report(board, 0, lan=HOST_LAN)
    answer = board.join(1, "8.8.8.8", lobby_id, 7, Endpoint("8.8.8.8", 31000))
    assert (answer["address"], answer["port"]) == ("192.168.1.20", 24500)


def test_a_host_without_a_lan_address_gives_its_public_one() -> None:
    board = Board()
    lobby_id = report(board, 0)
    answer = board.join(1, "8.8.8.8", lobby_id, 7, Endpoint("8.8.8.8", 31000))
    assert answer["address"] == "8.8.8.8"


def test_a_waiting_joiner_is_forgotten_after_15_seconds() -> None:
    board = Board()
    lobby_id = report(board, 0)
    board.join(1, "1.1.1.1", lobby_id, 7, JOINER)
    assert board.joins(16, key(1)) == []


def test_asking_again_while_waiting_queues_once() -> None:
    board = Board()
    lobby_id = report(board, 0)
    first = board.join(1, "1.1.1.1", lobby_id, 7, JOINER)
    again = board.join(10, "1.1.1.1", lobby_id, 7, JOINER)
    assert again["join"] == first["join"]
    assert len(board.joins(20, key(1))) == 1


def test_another_version_of_the_game_is_not_given_the_address() -> None:
    board = Board()
    lobby_id = report(board, 0)
    assert refusal(board.join, 1, "1.1.1.1", lobby_id, 8, JOINER) == ("protocol", 400)
    assert board.joins(2, key(1)) == []


def test_joining_a_lobby_that_is_gone() -> None:
    assert refusal(Board().join, 1, "1.1.1.1", "gone", 7, JOINER) == ("not_listed", 404)


def test_an_address_joins_ten_times_a_minute() -> None:
    board = Board()
    lobby_id = report(board, 0)
    for _ in range(10):
        board.join(1, "1.1.1.1", lobby_id, 7, JOINER)
    args = ("1.1.1.1", lobby_id, 7, JOINER)
    assert refusal(board.join, 2, *args) == ("too_fast", 429)
    for now in (20, 40, 60):
        report(board, now)
    board.join(61, *args)


def test_a_lobby_queues_a_limited_number_of_joiners() -> None:
    board = Board()
    lobby_id = report(board, 0)
    for number in range(24):
        board.join(1, f"joiner {number}", lobby_id, 7, Endpoint("1.1.1.1", 1 + number))
    assert refusal(board.join, 1, "late", lobby_id, 7, JOINER) == ("full", 429)


def test_a_host_the_list_lost_is_told_so_every_time() -> None:
    # A restart empties the list. Asking about it must not use up the host's limits.
    board = Board()
    for _ in range(500):
        assert refusal(board.joins, 0, key(1)) == ("not_listed", 404)
    report(board, 0)
    assert board.joins(0, key(1)) == []


def test_a_host_asks_who_is_coming_at_most_twice_a_second() -> None:
    board = Board()
    report(board, 0)
    for _ in range(120):
        board.joins(1, key(1))
    assert refusal(board.joins, 1, key(1)) == ("too_fast", 429)


def test_an_address_reads_the_list_60_times_a_minute() -> None:
    board = Board()
    for _ in range(60):
        board.read(0, "1.1.1.1")
    assert refusal(board.read, 1, "1.1.1.1") == ("too_fast", 429)
    assert board.read(1, "9.9.9.9") == []
    assert board.read(60, "1.1.1.1") == []


def test_counters_are_forgotten() -> None:
    board = Board()
    for number in range(50):
        board.read(0, f"reader {number}")
    report(board, 0)
    board.read(1000, "late reader")
    assert board.remembered() == 1


def test_taking_a_lobby_down_says_whose_it_was() -> None:
    board = Board()
    lobby_id = report(board, 0)
    lobby = board.take_down(1, lobby_id)
    assert (lobby.listing["hosted_by"], lobby.udp) == ("Zed", HOST)
    assert board.listed(1) == []
    assert refusal(board.take_down, 1, lobby_id) == ("not_listed", 404)


def test_a_lobby_taken_down_does_not_come_back_with_its_next_report() -> None:
    board = Board()
    board.take_down(1, report(board, 0))
    for now in (10, 20, 24 * 3600 - 1):
        assert refusal(report, board, now) == ("blocked", 403)
    assert refusal(board.joins, 20, key(1)) == ("not_listed", 404)
    report(board, 10, 2)  # The host's next lobby has a key of its own.
    report(board, 24 * 3600 + 31)
