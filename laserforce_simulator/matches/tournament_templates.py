"""LG-02x-3 — **Tournament templates**: past real events to start a Tournament from.

``data/tournament_templates.json`` holds each event's format, Teams and Players
as LFstats recorded them. ``scripts/lfstats_import/tournament_templates.py``
builds it (docs/lfstats-import.md); it is not edited by hand.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

_DATA_FILE = Path(__file__).resolve().parent / "data" / "tournament_templates.json"

# The starters' Roster slots, in the file's Player order.
SLOTS: tuple[str, ...] = ("commander", "heavy", "scout_1", "scout_2", "medic", "ammo")

_LEGS = {1: "single round robin", 2: "double round robin", 3: "triple round robin"}
_SPLITS = {
    "halves": "top half / bottom half",
    "alternating": "odd ranks / even ranks",
}


@dataclass(frozen=True)
class TemplatePlayer:
    name: str
    slot: str  # one of ``SLOTS``; "" on the bench or in a trio / duo
    rating: int  # 0-100, 50 = an average player at that event
    preferred_roles: list[str]


@dataclass(frozen=True)
class TemplateTeam:
    name: str
    players: tuple[TemplatePlayer, ...]


@dataclass(frozen=True)
class TournamentTemplate:
    """One past event. ``rrde_combo`` is "" for a format without finals."""

    key: str
    name: str
    year: int
    host: str
    format: str
    rr_legs: int
    split_pool: str
    rrde_combo: str
    teams: tuple[TemplateTeam, ...]
    # Trios / Duos only: Matches per trio / duo (``teams`` are then the trios).
    group_matches: int = 0

    @property
    def description(self) -> str:
        """How the event ran, in one sentence."""
        if self.group_matches:
            return (
                f"{len(self.teams)} {self.format} with rotating partners, "
                f"{self.group_matches} matches each, no finals."
            )
        parts = [f"{len(self.teams)} teams: {_LEGS[self.rr_legs]}"]
        if self.split_pool:
            parts.append(f"then a split pool ({_SPLITS[self.split_pool]})")
        if not self.rrde_combo:
            parts.append("no finals")
        elif self.rrde_combo == "all":
            parts.append("then double elimination for every team")
        else:
            top = self.rrde_combo.split("/")[0]
            parts.append(f"then double elimination for the top {top}")
        return ", ".join(parts) + "."


def _template(row: dict[str, Any]) -> TournamentTemplate:
    teams = tuple(
        TemplateTeam(
            name=team["name"],
            players=tuple(TemplatePlayer(**player) for player in team["players"]),
        )
        for team in row["teams"]
    )
    return TournamentTemplate(**{**row, "teams": teams})


@lru_cache(maxsize=1)
def tournament_templates() -> tuple[TournamentTemplate, ...]:
    """Every shipped template, newest event first."""
    rows = json.loads(_DATA_FILE.read_text(encoding="utf-8"))
    return tuple(_template(row) for row in rows)
