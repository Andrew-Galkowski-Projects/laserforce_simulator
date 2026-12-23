"""IMPORT-07: the Imported game a log belongs to (spec #641 D2, D3)."""

from __future__ import annotations

import gzip
from importlib import import_module

import pytest
from django.apps import apps
from django.contrib.auth import get_user_model

from accounts.models import User
from matches.imported_games import LogIdentity, log_identity
from matches.models import ActualGameLog, GameRound
from matches.tdf_import import import_tdf
from matches.tdf_parser import parse_tdf

from .tdf_fixtures import TdfBuilder, fps_game

pytestmark = pytest.mark.django_db

#: Round 1 starts here and, at ``end_ms=60_000``, ends a minute later, 19:31:00.
START = "20260405193000"


@pytest.fixture
def user() -> User:
    return get_user_model().objects.create_user(email="me@example.com")


@pytest.fixture
def other() -> User:
    return get_user_model().objects.create_user(email="other@example.com")


def fps_round(n: int, start: str, *, map_name: str = "Greybox") -> TdfBuilder:
    return TdfBuilder(
        centre="0-0",
        mission=f"Space Marines 5 (fps_sm5, {map_name}, round {n})",
        start=start,
        end_ms=60_000,
    )


def imported(builder: TdfBuilder, user: User) -> GameRound:
    return import_tdf(builder.data(), user=user)


def key(game_round: GameRound) -> str:
    game_round.actual_game_log.refresh_from_db()
    return game_round.actual_game_log.game_key


# -- log_identity (D2) --------------------------------------------------------


def test_the_arena_record_names_the_map() -> None:
    assert log_identity(parse_tdf(fps_game().data())) == LogIdentity("Greybox", None)


def test_an_fps_mission_line_gives_the_map_and_round() -> None:
    game = parse_tdf(fps_round(2, START, map_name="San Marcos").data())
    assert log_identity(game) == LogIdentity("San Marcos", 2)


def test_a_debug_round_still_gives_its_number() -> None:
    builder = fps_round(1, START)
    builder.mission += " [debug]"
    assert log_identity(parse_tdf(builder.data())) == LogIdentity("Greybox", 1)


def test_an_arena_record_wins_over_the_mission_line() -> None:
    builder = fps_round(1, START, map_name="Old Name")
    builder.tail = [(101, "greybox", "Greybox", -20.0, -15.0, 40.0, 30.0)]
    assert log_identity(parse_tdf(builder.data())) == LogIdentity("Greybox", 1)


def test_a_real_log_has_no_map_and_no_round() -> None:
    game = parse_tdf(TdfBuilder(mission="Space Marines 5 (SM5-15)").data())
    assert log_identity(game) == LogIdentity("", None)


def test_a_real_log_never_reads_an_fps_mission_line() -> None:
    builder = TdfBuilder(mission="Space Marines 5 (fps_sm5, Greybox, round 1)")
    assert log_identity(parse_tdf(builder.data())) == LogIdentity("", None)


def test_an_fps_mission_line_without_a_round_gives_neither() -> None:
    builder = TdfBuilder(centre="0-0", mission="Space Marines 5 (fps_sm5, Greybox)")
    assert log_identity(parse_tdf(builder.data())) == LogIdentity("", None)


# -- import_tdf stores them ---------------------------------------------------


def test_the_import_stores_the_map_and_round(user: User) -> None:
    log = imported(fps_round(2, START), user).actual_game_log
    assert (log.map_name, log.round_in_game) == ("Greybox", 2)
    assert len(log.game_key) == 32


# -- join_game (D3) -----------------------------------------------------------


def test_two_rounds_of_one_match_share_a_game(user: User) -> None:
    first = imported(fps_round(1, START), user)
    second = imported(fps_round(2, "20260405193200"), user)
    assert key(first) == key(second)


def test_round_two_uploaded_first_still_groups(user: User) -> None:
    second = imported(fps_round(2, "20260405193200"), user)
    first = imported(fps_round(1, START), user)
    assert key(first) == key(second)


@pytest.mark.parametrize("start", ["20260405193050", "20260405193600"])
def test_the_window_edges_join(user: User, start: str) -> None:
    first = imported(fps_round(1, START), user)
    assert key(imported(fps_round(2, start), user)) == key(first)


@pytest.mark.parametrize(
    "start",
    [
        pytest.param("20260405193049", id="11 s before the end"),
        pytest.param("20260405193601", id="5 min 1 s after the end"),
    ],
)
def test_a_start_outside_the_window_starts_a_new_game(user: User, start: str) -> None:
    first = imported(fps_round(1, START), user)
    assert key(imported(fps_round(2, start), user)) != key(first)


def test_another_accounts_round_is_never_a_neighbour(user: User, other: User) -> None:
    first = imported(fps_round(1, START), other)
    assert key(imported(fps_round(2, "20260405193200"), user)) != key(first)


def test_a_different_map_is_never_a_neighbour(user: User) -> None:
    first = imported(fps_round(1, START, map_name="Greybox"), user)
    second = fps_round(2, "20260405193200", map_name="San Marcos")
    assert key(imported(second, user)) != key(first)


@pytest.mark.parametrize("third_first", [False, True], ids=["1 then 3", "3 then 1"])
def test_rounds_must_be_consecutive(user: User, third_first: bool) -> None:
    logs = [fps_round(1, START), fps_round(3, "20260405193200")]
    first, second = (imported(b, user) for b in (logs[::-1] if third_first else logs))
    assert key(first) != key(second)


def test_a_blank_map_never_joins(user: User) -> None:
    def mapless(n: int, start: str) -> TdfBuilder:
        builder = fps_round(n, start)
        builder.mission = f"Space Marines 5 (fps_sm5, , round {n})"
        return builder

    first = imported(mapless(1, START), user)
    assert first.actual_game_log.map_name == ""
    assert key(imported(mapless(2, "20260405193200"), user)) != key(first)


def test_a_real_log_is_a_game_of_its_own(user: User) -> None:
    first = imported(TdfBuilder(start=START, end_ms=60_000), user)
    second = imported(TdfBuilder(start="20260405193200", end_ms=60_000), user)
    assert key(first) != key(second)


def test_a_game_never_holds_two_rounds_with_one_number(user: User) -> None:
    first = imported(fps_round(1, START), user)
    second = imported(fps_round(2, "20260405193200"), user)
    # Another round 1 that would also fit before round 2.
    again = fps_round(1, "20260405193030")
    again.end_ms = 30_000
    third = imported(again, user)
    assert key(first) == key(second) != key(third)


def test_the_migration_fills_logs_imported_before(user: User) -> None:
    backfill = import_module("matches.migrations.0070_imported_games").backfill
    first = imported(fps_round(1, START), user)
    second = imported(fps_round(2, "20260405193200"), user)
    real = imported(TdfBuilder(start="20260405193200"), user)
    ActualGameLog.objects.update(game_key="", map_name="", round_in_game=None)

    backfill(apps, None)

    logs = {log.game_round_id: log for log in ActualGameLog.objects.all()}
    one, two, alone = logs[first.pk], logs[second.pk], logs[real.pk]
    assert (one.map_name, one.round_in_game) == ("Greybox", 1)
    assert (two.map_name, two.round_in_game) == ("Greybox", 2)
    assert (alone.map_name, alone.round_in_game) == ("", None)
    assert one.game_key == two.game_key != alone.game_key
    assert alone.game_key


def test_the_migration_skips_a_file_the_parser_now_refuses(user: User) -> None:
    backfill = import_module("matches.migrations.0070_imported_games").backfill
    game_round = imported(fps_round(1, START), user)
    ActualGameLog.objects.update(
        game_key="", map_name="", content=gzip.compress(b"not a log")
    )

    backfill(apps, None)

    log = ActualGameLog.objects.get(game_round=game_round)
    assert (log.map_name, len(log.game_key)) == ("", 32)


def test_a_round_between_two_games_merges_them(user: User) -> None:
    first = imported(fps_round(1, START), user)
    third = imported(fps_round(3, "20260405193400"), user)
    assert key(first) != key(third)
    second = imported(fps_round(2, "20260405193200"), user)
    assert key(first) == key(second) == key(third)
