"""LIVE-08: how the web app tells the game server that someone may host a game."""

from __future__ import annotations

from typing import Any

from django.core import signing

from .errors import GameError

_TICKET_SALT = "matches.live_server.ticket"
_TICKET_SECONDS = 300


def make_ticket(team_red: int, team_blue: int, arena_map: int, public: bool) -> str:
    """What the web app gives an Account that may host this setup. The game server
    trusts it instead of a login, so only the web app decides who hosts."""
    setup = {"red": team_red, "blue": team_blue, "map": arena_map, "public": public}
    return signing.dumps(setup, salt=_TICKET_SALT)


def read_ticket(ticket: Any) -> dict[str, Any]:
    try:
        return signing.loads(str(ticket), salt=_TICKET_SALT, max_age=_TICKET_SECONDS)
    except signing.BadSignature as exc:
        raise GameError("This setup has expired. Set the game up again.") from exc
