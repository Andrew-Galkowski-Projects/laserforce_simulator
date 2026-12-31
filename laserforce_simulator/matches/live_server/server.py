"""LIVE-08: the game server's process. ``python manage.py live_server`` runs it beside
the web app: gunicorn's three sync workers cannot hold a game or an open connection
(ADR-0055).

Each connection is one person and speaks JSON, one object a message, with its kind in
``t``. ``docs/agents/matches/shared-games.md`` lists the messages.
"""

from __future__ import annotations

import asyncio
import json
import logging
import random
import secrets
import time
from collections.abc import Callable, Mapping
from typing import Any

from asgiref.sync import sync_to_async
from websockets.asyncio.server import Server, ServerConnection, serve
from websockets.exceptions import ConnectionClosed

from ..shared_results import read_pass
from .game import GameError, Member, Message, SharedGame
from .tickets import read_ticket

logger = logging.getLogger(__name__)

TICK_SECONDS = 0.5
#: Times a tick that people's spots go round.
MOVES_A_TICK = 5
#: No letters or digits that look or sound like another.
_CODE_LETTERS = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
_CODE_LENGTH = 6
MAX_GAMES = 20
#: A game with nobody in it, or one that is over, stays this long.
EMPTY_SECONDS = 60
OVER_SECONDS = 600
#: Of one connection: bytes a message, messages a second, messages it may fall behind.
_MAX_BYTES = 8192
_MAX_RATE = 60
_MAX_BEHIND = 60

Loader = Callable[[Mapping[str, Any]], Mapping[str, Any]]
Saver = Callable[[Mapping[str, Any]], None]


def load_setup(ticket: Mapping[str, Any]) -> Mapping[str, Any]:
    """The two Teams and the map of a ticket, from the database."""
    from core.models import ArenaMap
    from teams.models import Team

    from ..live_bundle import NotPlayableError, new_game_payload
    from ..services import MatchSetupError

    try:
        return new_game_payload(
            Team.objects.get(pk=ticket["red"]),
            Team.objects.get(pk=ticket["blue"]),
            ArenaMap.objects.get(pk=ticket["map"]),
        )
    except (Team.DoesNotExist, ArenaMap.DoesNotExist) as exc:
        raise GameError("A team or the map is gone. Set the game up again.") from exc
    except (MatchSetupError, NotPlayableError) as exc:
        raise GameError(str(exc)) from exc


def _load_setup_afresh(ticket: Mapping[str, Any]) -> Mapping[str, Any]:
    """``load_setup`` in a process where no request ends, so that nothing else drops a
    connection the database has closed since."""
    from django.db import close_old_connections

    close_old_connections()
    try:
        return load_setup(ticket)
    finally:
        close_old_connections()


def _save_afresh(record: Mapping[str, Any]) -> None:
    """``save_shared_game``, with a connection of its own as above."""
    from django.db import close_old_connections

    from ..shared_results import save_shared_game

    close_old_connections()
    try:
        save_shared_game(record)
    finally:
        close_old_connections()


class _Line:
    """One person's connection. Sending never waits: who falls too far behind is cut."""

    def __init__(self, socket: ServerConnection) -> None:
        self.socket = socket
        self.table: _Table | None = None
        self.member: Member | None = None
        self._queue: asyncio.Queue[str] = asyncio.Queue(_MAX_BEHIND)
        self._second = 0
        self._count = 0

    def send(self, message: Message) -> None:
        try:
            self._queue.put_nowait(json.dumps(message, separators=(",", ":")))
        except asyncio.QueueFull:
            self.socket.transport.abort()

    async def write(self) -> None:
        while True:
            await self.socket.send(await self._queue.get())

    def too_fast(self) -> bool:
        now = int(time.monotonic())
        if now != self._second:
            self._second, self._count = now, 0
        self._count += 1
        return self._count > _MAX_RATE


def _owner(message: Message) -> dict[str, Any] | None:
    return read_pass(message["pass"]) if message.get("pass") else None


class _Table:
    """A game, its code, the lines of its members and its clock."""

    def __init__(self, code: str, game: SharedGame) -> None:
        self.code = code
        self.game = game
        self.lines: dict[int, _Line] = {}
        self.clock: asyncio.Task[None] | None = None
        self.quiet_since = time.monotonic()

    def tell(self, messages: Mapping[int, Message]) -> None:
        for member_id, message in messages.items():
            if (line := self.lines.get(member_id)) is not None:
                line.send(message)

    def tell_all(self, message: Message) -> None:
        self.tell(dict.fromkeys(self.lines, message))

    @property
    def deserted(self) -> bool:
        return not self.lines and time.monotonic() - self.quiet_since > EMPTY_SECONDS

    async def run(self) -> None:
        """Plays the game out on the clock, whether the messages come or not. It stops
        early when everybody has been gone a while."""
        loop = asyncio.get_running_loop()
        due = loop.time()
        while self.game.state == "playing" and not self.deserted:
            for _ in range(MOVES_A_TICK):
                # A machine that fell behind plays on from now, not in a rush.
                due = max(due + TICK_SECONDS / MOVES_A_TICK, loop.time() - TICK_SECONDS)
                await asyncio.sleep(due - loop.time())
                self.tell(self.game.moves())
            self.tell(self.game.tick())
        self.quiet_since = time.monotonic()
        self.tell_all(self.game.lobby())


class LiveServer:
    """Every game this process holds. Nothing outlives the process."""

    def __init__(
        self, load: Loader = _load_setup_afresh, save: Saver = _save_afresh
    ) -> None:
        self.tables: dict[str, _Table] = {}
        self._load = load
        self._save = save

    # --- connections --------------------------------------------------------

    async def listen(self, host: str, port: int) -> Server:
        return await serve(self.handle, host, port, max_size=_MAX_BYTES)

    async def handle(self, socket: ServerConnection) -> None:
        line = _Line(socket)
        writer = asyncio.create_task(line.write())
        try:
            async for raw in socket:
                if line.too_fast():
                    break
                await self._hear(line, raw)
        except ConnectionClosed:
            pass
        finally:
            self._leave(line)
            writer.cancel()

    async def _hear(self, line: _Line, raw: str | bytes) -> None:
        try:
            message = json.loads(raw)
            kind = message["t"]
            if kind in ("host", "join"):
                await getattr(self, f"_on_{kind}")(line, message)
            elif kind == "list":
                line.send({"t": "list", "games": self.public_games()})
            elif line.table is not None and line.member is not None:
                self._play(line.table, line.member, kind, message)
        except GameError as exc:
            line.send({"t": "error", "message": str(exc)})
        except (ValueError, KeyError, TypeError, AttributeError, OverflowError):
            # Not something the page sends.
            line.send({"t": "error", "message": "That message makes no sense."})

    # --- messages -----------------------------------------------------------

    async def _on_host(self, line: _Line, message: Message) -> None:
        ticket = read_ticket(message.get("ticket"))
        self.clean_up()
        if len(self.tables) >= MAX_GAMES:
            raise GameError("The server is full. Try again in a few minutes.")
        setup = await sync_to_async(self._load)(ticket)
        seed = random.SystemRandom().getrandbits(63)
        game = SharedGame(setup, public=bool(ticket["public"]), seed=seed)
        table = _Table(self._new_code(), game)
        self.tables[table.code] = table
        self._sit(line, table, game.join(message.get("name", ""), _owner(message)))

    async def _on_join(self, line: _Line, message: Message) -> None:
        table = self.tables.get(str(message["code"]).strip().upper())
        if table is None:
            raise GameError("There is no game with that code. It may have ended.")
        member = table.game.come_back(str(message.get("key") or ""))
        if member is None:
            member = table.game.join(message.get("name", ""), _owner(message))
        self._sit(line, table, member)

    def _play(self, table: _Table, member: Member, kind: str, message: Message) -> None:
        game = table.game
        if kind == "act":
            game.act(member, int(message["n"]), dict(message["action"]))
        elif kind == "at":
            game.move(member, *(float(message[key]) for key in ("x", "y", "h")))
        elif kind == "pick":
            slot = message.get("slot")
            game.pick(member, None if slot is None else str(slot))
            table.tell_all(game.lobby())
            if game.state == "playing":
                table.tell({member.id: game.frame(member)})
        elif kind == "start":
            game.start(member)
            table.tell_all(game.lobby())
            table.tell({m.id: game.frame(m) for m in game.present})
            table.clock = asyncio.create_task(self._watch(table))
        elif kind == "again":
            game.again(member, random.SystemRandom().getrandbits(63))
            table.tell_all(game.lobby())

    # --- games --------------------------------------------------------------

    def public_games(self) -> list[Message]:
        """The public games someone can join now, fewest people last."""
        self.clean_up()
        rows = [
            {
                "code": table.code,
                "state": table.game.state,
                "host": table.game.members[table.game.host].name,
                "people": len(table.game.present),
                **{
                    key: table.game.setup[key]
                    for key in ("team_red_name", "team_blue_name", "arena_map_name")
                },
            }
            for table in self.tables.values()
            if table.game.public
            and table.game.state != "over"
            and table.game.host is not None
        ]
        return sorted(rows, key=lambda row: -row["people"])

    def clean_up(self) -> None:
        """Forgets the games nobody is in and those that are long over."""
        now = time.monotonic()
        for table in list(self.tables.values()):
            if table.clock is not None and not table.clock.done():
                continue  # it ends by itself
            over = table.game.state == "over"
            if table.deserted or (over and now - table.quiet_since > OVER_SECONDS):
                del self.tables[table.code]

    async def _watch(self, table: _Table) -> None:
        """A game that breaks ends for the people in it, not for the server."""
        try:
            await table.run()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("shared game %s stopped", table.code)
            table.tell_all({"t": "ended", "message": "The game broke off, sorry."})
            self.tables.pop(table.code, None)
            return
        if table.game.state == "playing":  # deserted
            self.tables.pop(table.code, None)
        record = table.game.record()
        if record["results"]:
            try:
                await sync_to_async(self._save)(record)
            except Exception:
                logger.exception("shared game %s was not saved", table.code)

    def _sit(self, line: _Line, table: _Table, member: Member) -> None:
        self._leave(line)
        # The same person on a second page: the newer one plays.
        old = table.lines.get(member.id)
        if old is not None:
            old.table = old.member = None
            old.send({"t": "ended", "message": "You joined from another page."})
        line.table, line.member = table, member
        table.lines[member.id] = line
        line.send(
            {
                "t": "welcome",
                "code": table.code,
                "member": member.id,
                "key": member.key,
                "setup": table.game.about(),
            }
        )
        table.tell_all(table.game.lobby())
        if table.game.state != "lobby":
            line.send(table.game.frame(member))

    def _leave(self, line: _Line) -> None:
        table, member = line.table, line.member
        line.table = line.member = None
        if table is None or member is None:
            return
        table.lines.pop(member.id, None)
        table.game.leave(member)
        if not table.lines:
            table.quiet_since = time.monotonic()
        table.tell_all(table.game.lobby())

    def _new_code(self) -> str:
        while True:
            code = "".join(secrets.choice(_CODE_LETTERS) for _ in range(_CODE_LENGTH))
            if code not in self.tables:
                return code
