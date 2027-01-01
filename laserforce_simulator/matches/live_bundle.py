"""LIVE-03: what the browser needs to play a **Live round**.

``simulator_files`` is the deployed simulator's own source, so the browser can never
play other rules than the server. ``live_payload`` is one Round to play it on, and
``new_game_payload`` two teams and a map with no Round behind them (LIVE-07).
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING, Any

from core.services import get_zone_config

from .live_round import pack_map
from .models import GameRound
from .services import check_matchup
from .sim_helpers.home_arena import home_stats
from .sim_helpers.map_loader import load_map_context
from .sim_helpers.role_constants import MAX_LIVES, MAX_SHOTS, SPECIAL_COST
from .simulation import BatchSimulator
from .simulation.entrypoints import _precompute_roster, _SIMULATION_STATS

if TYPE_CHECKING:
    from core.models import ArenaMap
    from teams.models import Team

_MATCHES = Path(__file__).resolve().parent

#: Server-only modules of the two packages: PDFs, process pools and the ORM.
_SERVER_ONLY = frozenset(
    {
        "sim_helpers/parallel_worker.py",
        "sim_helpers/pdf_charts.py",
        "sim_helpers/pdf_report.py",
        "simulation/persistence.py",
    }
)

#: Stand-ins for the names the simulator imports from Django, the ORM and the modules
#: above. A Live round calls none of them.
_STAND_INS = {
    "django/__init__.py": "",
    "django/db/__init__.py": (
        "class transaction:\n"
        "    @staticmethod\n"
        "    def atomic(func):\n"
        "        return func\n"
    ),
    "core/__init__.py": "",
    "core/models.py": (
        "BaseSightLineConfig = HeavyStrongSpotsConfig = MapBaseConfig = None\n"
        "MapCellRankingConfig = SightLineConfig = None\n"
    ),
    "matches/__init__.py": "",
    "matches/models.py": (
        "FIDELITY_RANK = {}\nclass GameRound: ...\nclass Match: ...\n"
    ),
    "matches/sim_helpers/parallel_worker.py": (
        "batch_round_worker = worker_django_init = None\n"
    ),
    "matches/simulation/persistence.py": "",
}


class NotPlayableError(ValueError):
    """The Round cannot be played live; the message says why."""


@lru_cache(maxsize=1)
def simulator_files() -> dict[str, str]:
    """Path to source for every file the browser's Python needs to import
    ``matches.live_round``."""
    files = dict(_STAND_INS)
    for package in ("sim_helpers", "simulation"):
        for path in sorted((_MATCHES / package).glob("*.py")):
            name = f"{package}/{path.name}"
            if name not in _SERVER_ONLY:
                files[f"matches/{name}"] = path.read_text(encoding="utf-8")
    live = _MATCHES / "live_round.py"
    files["matches/live_round.py"] = live.read_text(encoding="utf-8")
    return files


def live_payload(game_round: GameRound) -> dict[str, Any]:
    """The seed, both rosters, the map and the bases of *game_round*.

    ``seed`` is a string: JavaScript cannot hold a 63-bit number. ``bases`` are in
    squares. Raises ``NotPlayableError`` for a Round with nothing to replay.
    """
    if not game_round.is_simulated:
        raise NotPlayableError("Only a simulated Round can be played.")
    roster = game_round.roster_snapshot_json
    if game_round.rng_seed is None or not roster:
        raise NotPlayableError("This Round is too old to play: it has no saved seed.")
    if game_round.arena_map is None:
        raise NotPlayableError("This Round has no map, so there is nowhere to walk.")
    return {
        "round_id": game_round.pk,
        "seed": str(game_round.rng_seed),
        "red": roster["red"],
        "blue": roster["blue"],
        **_arena(game_round.arena_map),
    }


def new_game_payload(
    team_red: Team, team_blue: Team, arena_map: ArenaMap
) -> dict[str, Any]:
    """LIVE-07: ``live_payload`` for a game nobody has played, with the names and the
    twelve to pick from. Writes nothing. No seed: the browser draws one each time it
    plays, so playing again is another game.

    Raises ``MatchSetupError`` for a matchup the sandbox refuses, ``NotPlayableError``
    for a player on both Sides: the browser tells players apart by id.
    """
    check_matchup(team_red, team_blue)
    sides = {
        "red": _roster(team_red, arena_map.site),
        "blue": _roster(team_blue, arena_map.site),
    }
    red_ids = {entry["player_id"] for entry in sides["red"]}
    for entry in sides["blue"]:
        if entry["player_id"] in red_ids:
            raise NotPlayableError(f"{entry['name']} is on both teams.")
    return {
        "seed": None,
        **sides,
        **_arena(arena_map),
        "team_red_name": team_red.name,
        "team_blue_name": team_blue.name,
        "arena_map_name": arena_map.name,
        "players": [
            _new_player(entry, side)
            for side, roster in sides.items()
            for entry in roster
        ],
    }


def _roster(team: Team, site: str) -> list[dict[str, Any]]:
    """A side as ``GameRound.roster_snapshot_json`` holds it, in an arena at *site*."""
    return [
        {
            "player_id": player.id,
            "name": player.name,
            "role": role,
            "stats": home_stats(
                {s: player.stat_for_simulation(s, role) for s in _SIMULATION_STATS},
                player.home_site,
                site,
            ),
        }
        for role, player in _precompute_roster(team.active_roster)
    ]


def _new_player(entry: dict[str, Any], side: str) -> dict[str, Any]:
    """One to pick from, with the role's limits as the Playback map gives them."""
    role = entry["role"]
    start = BatchSimulator.ROLE_STARTING_RESOURCES[role]
    return {
        "id": entry["player_id"],
        "name": entry["name"],
        "team": side,
        "role": role,
        "start_lives": start["lives"],
        "max_lives": MAX_LIVES[role],
        "max_shots": MAX_SHOTS[role],
        "max_missiles": start["missiles"],
        "special_cost": SPECIAL_COST.get(role),
    }


def _arena(arena_map: ArenaMap) -> dict[str, Any]:
    """The map and its Bases, in squares."""
    try:
        movement_ctx, zone_size = load_map_context(arena_map)
    except ValueError as exc:
        raise NotPlayableError(str(exc)) from exc
    if movement_ctx is None or not zone_size:
        raise NotPlayableError("This map is not set up any more.")
    return {
        "map": pack_map(movement_ctx),
        "bases": [
            {
                "type": base["type"],
                "x": base["x_px"] / zone_size,
                "y": base["y_px"] / zone_size,
            }
            for base in get_zone_config(arena_map)["bases"]
        ],
    }
