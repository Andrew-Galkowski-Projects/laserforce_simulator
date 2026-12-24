"""IMPORT-01: store a ``.tdf`` game log as an Imported round (spec #630 D10 - D13).

``import_tdf`` is the one way in: the management command and the upload endpoint
(IMPORT-04) call it. It saves everything or nothing.
"""

from __future__ import annotations

import gzip
import hashlib
from collections.abc import Iterator
from dataclasses import asdict
from datetime import timezone

from django.db import DataError, transaction

from accounts.models import User
from teams.models import Player, Team

from .imported_games import join_game, log_identity
from .models import ActualGameLog, GameEvent, GameRound, PlayerRoundState
from .sim_helpers.highlights import build_highlights
from .sim_helpers.role_constants import ROLE_STATS
from .sim_helpers.time_constants import SURVIVED_SENTINEL
from .simulation import BatchSimulator
from .tdf_events import PlayerRef, RoundRecord, build_round_record
from .tdf_parser import Side, TdfEntity, TdfError, TdfGame, parse_tdf

_NAME_LENGTH = 100
_BATCH = 500
#: Prefixes an ``fps_sm5`` member id in ``Player.laserforce_id``, so it never
#: equals a real log's entity id (IMPORT-08).
_FPS_SM5_MEMBER = "fps_sm5:"


class TdfImportError(Exception):
    """The log was not imported; the message says why, for a user."""


class DuplicateLogError(TdfImportError):
    """The Account already imported this log, as ``game_round``."""

    def __init__(self, game_round: GameRound) -> None:
        super().__init__(f"This game is already imported as Round {game_round.pk}.")
        self.game_round = game_round


def import_tdf(data: bytes, *, user: User, filename: str = "") -> GameRound:
    """Store the game in ``data`` as a standalone Imported round of ``user``.

    Raises:
        DuplicateLogError: ``user`` has already imported this log.
        TdfImportError: the log is not a readable SM5 game. In both cases
            nothing is saved.
    """
    try:
        game = parse_tdf(data)
    except TdfError as exc:
        raise TdfImportError(str(exc)) from exc
    try:
        with transaction.atomic():
            return _store(game, data, user, filename)
    except (DataError, OverflowError) as exc:
        raise TdfImportError("This log has a value that cannot be stored.") from exc


def _store(game: TdfGame, data: bytes, user: User, filename: str) -> GameRound:
    # One import at a time per Account, so two uploads of one file cannot both
    # pass the duplicate check.
    User.objects.select_for_update().get(pk=user.pk)
    digest = hashlib.sha256(data).hexdigest()
    twin = GameRound.objects.filter(
        actual_game_log__sha256=digest, manager=user
    ).first()
    if twin is not None:
        raise DuplicateLogError(twin)

    teams = _teams(game, user)
    players = _players(game, teams, user)
    refs = {entity: PlayerRef(p.pk, p.name) for entity, p in players.items()}
    record = build_round_record(game, refs, BatchSimulator.ROLE_STARTING_RESOURCES)
    game_round = _create_round(game, record, teams, refs, user)
    _create_states(game_round, record, refs)
    GameEvent.objects.bulk_create(
        (GameEvent(game_round=game_round, **row) for row in record.rows),
        batch_size=_BATCH,
    )
    identity = log_identity(game)
    log = ActualGameLog.objects.create(
        game_round=game_round,
        map_name=identity.map_name,
        round_in_game=identity.round_in_game,
        content=gzip.compress(data),
        sha256=digest,
        filename=filename[-255:],
        map_key=game.arena.map_key if game.arena else "",
        duration_ticks=record.duration_ticks,
        has_counters=game.has_counters,
        entity_players={entity: ref.id for entity, ref in refs.items()},
    )
    join_game(log)
    return game_round


def _teams(game: TdfGame, user: User) -> dict[Side, Team]:
    """Each Side's Team: the Account's imported Team of that name, or a new one."""
    names: dict[Side, str] = {}
    for index, side in game.sides.items():
        name = game.teams[index].name.strip() if index in game.teams else ""
        names[side] = (name or f"{side.capitalize()} Team")[:_NAME_LENGTH]
    if names["red"] == names["blue"]:
        names = {s: f"{n[:_NAME_LENGTH - 7]} ({s})" for s, n in names.items()}
    mine = Team.objects.filter(manager=user, is_imported=True).order_by("id")
    return {
        side: mine.filter(name=name).first()
        or Team.objects.create(name=name, manager=user, is_imported=True)
        for side, name in names.items()
    }


def _players(game: TdfGame, teams: dict[Side, Team], user: User) -> dict[str, Player]:
    """Each player entity's Player, matched among the Account's imported ones.

    A real log matches by entity id; an ``fps_sm5`` one by member id when the
    player has one (IMPORT-08), else by callsign. A matched Player keeps their
    name and Team, and two entities of one game are never the same Player.
    """
    known = list(
        Player.objects.filter(team__manager=user, team__is_imported=True).order_by("id")
    )
    chosen: dict[str, Player] = {}
    for entity in game.players:
        team = teams[game.sides[entity.team]]
        if game.ids_are_stable:
            player = _player_by_id(known, entity.id, entity, team)
        elif entity.member_id:
            key = f"{_FPS_SM5_MEMBER}{entity.member_id}"
            player = _player_by_id(known, key, entity, team)
        else:
            used = {p.pk for p in chosen.values()}
            player = _player_by_callsign(known, entity, team, used)
        if player.pk is None:
            player.save()
            known.append(player)
        chosen[entity.id] = player
    return chosen


def _player_by_id(
    known: list[Player], key: str, entity: TdfEntity, team: Team
) -> Player:
    """The Player whose ``laserforce_id`` is ``key``, or an unsaved new one."""
    same = next((p for p in known if p.laserforce_id == key), None)
    if same is not None:
        return same
    taken = {p.name for p in known if p.team_id == team.pk}
    name = next(n for n in _names(entity) if n not in taken)
    return Player(team=team, name=name, laserforce_id=key)


def _player_by_callsign(
    known: list[Player], entity: TdfEntity, team: Team, used: set[int]
) -> Player:
    """The first unused Player of this callsign, or an unsaved new one; a second
    one in the same game is ``Name (2)``, in every game."""
    for name in _names(entity):
        named = [p for p in known if p.name == name and not p.laserforce_id]
        free = [p for p in named if p.pk not in used]
        if free:
            return next((p for p in free if p.team_id == team.pk), free[0])
        taken = any(p.name == name and p.team_id == team.pk for p in known)
        if not named and not taken:
            return Player(team=team, name=name)
    raise AssertionError("_names never ends")


def _names(entity: TdfEntity) -> Iterator[str]:
    """The callsign, then ``callsign (2)``, ``callsign (3)`` ..."""
    base = entity.name.strip() or "Player"
    yield base[:_NAME_LENGTH]
    number = 2
    while True:
        yield f"{base[:_NAME_LENGTH - 6]} ({number})"
        number += 1


def _create_round(
    game: TdfGame,
    record: RoundRecord,
    teams: dict[Side, Team],
    refs: dict[str, PlayerRef],
    user: User,
) -> GameRound:
    points = {"red": 0, "blue": 0}
    for totals in record.totals.values():
        points[totals.side] += totals.counters.points_scored
    red_out, blue_out = record.eliminated_at("red"), record.eliminated_at("blue")
    out = [tick for tick in (red_out, blue_out) if tick is not None]
    result = {
        "red_points": points["red"],
        "blue_points": points["blue"],
        "red_eliminated": red_out is not None,
        "blue_eliminated": blue_out is not None,
        "eliminated_at": min(out, default=SURVIVED_SENTINEL),
    }
    game_round = GameRound.objects.create(
        round_number=1,
        team_red=teams["red"],
        team_blue=teams["blue"],
        red_points=result["red_points"],
        blue_points=result["blue_points"],
        red_team_eliminated=result["red_eliminated"],
        blue_team_eliminated=result["blue_eliminated"],
        eliminated_at=result["eliminated_at"],
        is_completed=True,
        is_simulated=False,
        fidelity="full",
        manager=user,
        highlights_json=build_highlights(
            record.rows,
            result,
            round_ticks=record.duration_ticks,
            name_by_id={ref.id: ref.name for ref in refs.values()},
            team_by_id={refs[e].id: t.side for e, t in record.totals.items()},
        ),
    )
    # ``auto_now_add`` ignores a value given to ``create``.
    game_round.date_played = game.started_at.replace(tzinfo=timezone.utc)
    game_round.save(update_fields=["date_played"])
    return game_round


def _create_states(
    game_round: GameRound, record: RoundRecord, refs: dict[str, PlayerRef]
) -> None:
    PlayerRoundState.objects.bulk_create(
        PlayerRoundState(
            game_round=game_round,
            player_id=refs[entity].id,
            team_color=totals.side,
            role=totals.role,
            shields=ROLE_STATS[totals.role]["shield"],
            starting_lives=totals.starting_lives,
            starting_shots=totals.starting_shots,
            starting_special=0,
            starting_missiles=totals.starting_missiles,
            final_lives=totals.final_lives,
            final_shots=totals.final_shots,
            final_special=totals.final_special,
            final_missiles=totals.final_missiles,
            final_medic_hits=totals.medic_hits,
            neutral_base_destroyed=totals.neutral_base_destroyed,
            opposing_base_destroyed=totals.opposing_base_destroyed,
            was_eliminated_at=(
                SURVIVED_SENTINEL
                if totals.eliminated_at is None
                else totals.eliminated_at
            ),
            ticks_active=totals.ticks_active,
            ticks_not_targetable=totals.ticks_not_targetable,
            ticks_reset_window=totals.ticks_reset_window,
            specific_tags=totals.specific_tags,
            **asdict(totals.counters),
        )
        for entity, totals in record.totals.items()
    )
