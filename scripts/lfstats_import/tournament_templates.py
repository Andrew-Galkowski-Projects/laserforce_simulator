"""Build the Tournament templates file (see docs/lfstats-import.md).

Usage:
    python scripts/lfstats_import/tournament_templates.py <lfstats_dir> <out.json>

``<lfstats_dir>`` holds two folders of saved LFstats connector answers, one file per
competition slug in each:

- ``comp/<slug>.json``: ``lfstats_competition`` with its rosters (``teams``). Without
  that file, or without ``teams`` in it, rosters come from the games;
- ``games/<slug>.json``: ``lfstats_search_games`` scoped to that competition.

Each Team's six starters are the players who fill the six positions with the most real
games in that position; mercenaries only make up the numbers. A player's ``rating`` is
their MVP per game against the event's average for the position they played, so 50 is an
average player at that event.
"""

from __future__ import annotations

import json
import math
import re
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

# Slot name -> position. The order is the Player order in the file.
SLOTS: tuple[tuple[str, str], ...] = (
    ("commander", "commander"),
    ("heavy", "heavy"),
    ("scout_1", "scout"),
    ("scout_2", "scout"),
    ("medic", "medic"),
    ("ammo", "ammo"),
)

# Rating scale: twice the average MVP is +25. PRIOR_GAMES average games are added to
# every player, so one great game does not make a star.
RATING_PER_DOUBLING = 25
PRIOR_GAMES = 3
MIN_RATING, MAX_RATING = 20, 85
# A second position is preferred from this share of the player's games.
SECOND_ROLE_SHARE = 0.2

_RR = "round_robin"
_RR_DE = "round_robin_double_elim"


@dataclass(frozen=True)
class Event:
    """How one real event ran. Every real match was two games: one app Match."""

    slug: str
    name: str
    year: int
    host: str
    format: str
    rr_legs: int
    split_pool: str = ""
    rrde_combo: str = "all"
    # Trios / duos events: matches each (rounded to whole two-game matches).
    group_matches: int = 0


EVENTS: tuple[Event, ...] = (
    Event(
        "syracuse_trios_2026",
        "Syracuse Trios 2026",
        2026,
        "Syracuse",
        "trios",
        2,
        group_matches=12,
    ),
    Event(
        "internationals_2026",
        "Internationals 2026",
        2026,
        "Syracuse",
        _RR_DE,
        1,
        "halves",
    ),
    Event(
        "europe_championship_2026",
        "Europe Championship 2026",
        2026,
        "Ricany",
        _RR_DE,
        2,
    ),
    Event(
        "loveland_random_draw_2026",
        "Loveland Random Draw 2026",
        2026,
        "Loveland",
        _RR,
        2,
    ),
    Event("internationals_2025", "Internationals 2025", 2025, "Brisbane", _RR_DE, 2),
    Event("ect_2025", "ECT 2025", 2025, "Syracuse", _RR_DE, 2),
    Event(
        "inter_nationals_2024",
        "(Inter)Nationals 2024",
        2024,
        "Loveland",
        _RR_DE,
        1,
        "alternating",
    ),
    Event("internationals_2023", "Internationals 2023", 2023, "Auckland", _RR_DE, 3),
    # Pool: 18 single games, then 15 two-game matches; 18 to 20 games per duo.
    # Its three finals games crowned nobody (LFstats has no bracket), so left out.
    Event(
        "loveland_duos_2023",
        "Loveland Duos 2023",
        2023,
        "Loveland",
        "duos",
        2,
        group_matches=9,
    ),
    Event("wct_2022", "WCT 2022", 2022, "Loveland", _RR_DE, 1, "halves"),
    Event(
        "internationals_2019",
        "Internationals 2019",
        2019,
        "Detroit",
        _RR_DE,
        1,
        "alternating",
        "8/0",
    ),
    Event("internationals_2017", "Internationals 2017", 2017, "Carmichael", _RR_DE, 2),
    Event("internationals_2015", "Internationals 2015", 2015, "Loveland", _RR_DE, 1),
    Event("internationals_2014", "Internationals 2014", 2014, "Brisbane", _RR_DE, 2),
    Event("nationals_2012", "Nationals 2012", 2012, "Carmichael", _RR, 3),
)


@dataclass
class PlayerGames:
    """One player's games at the event, over every team they played for."""

    callsign: str
    positions: Counter[str] = field(default_factory=Counter)
    # MVP of each game divided by the event's average for that position.
    ratios: list[float] = field(default_factory=list)


def _norm(callsign: str) -> str:
    return "".join(c for c in callsign.casefold() if c.isalnum()) or callsign


def _mvp(player: dict[str, Any]) -> float | None:
    value = player.get("mvp")
    return value if value is not None else player.get("legacy_mvp")


def rating(ratios: list[float]) -> int:
    """0-100 strength from per-game MVP ratios (1.0 = the event average)."""
    ratio = (sum(ratios) + PRIOR_GAMES) / (len(ratios) + PRIOR_GAMES)
    value = 50 + RATING_PER_DOUBLING * math.log2(max(ratio, 0.01))
    return round(min(MAX_RATING, max(MIN_RATING, value)))


def preferred_roles(positions: Counter[str]) -> list[str]:
    """The most-played position, plus the second at 20% or more of the games."""
    total = sum(positions.values())
    ranked = sorted(positions.items(), key=lambda item: (-item[1], item[0]))
    return [
        position
        for i, (position, games) in enumerate(ranked[:2])
        if i == 0 or games / total >= SECOND_ROLE_SHARE
    ]


def pick_starters(candidates: list[Counter[str]]) -> list[int]:
    """Candidate index per ``SLOTS`` entry, with the most games in position overall.

    Total games break ties, then the earlier candidate. Needs six or more candidates.
    """
    # best[mask] = (score, slot -> candidate) over the candidates seen so far.
    best: dict[int, tuple[int, dict[int, int]]] = {0: (0, {})}
    for index, positions in enumerate(candidates):
        updated = dict(best)
        for mask, (score, chosen) in best.items():
            for slot, (_name, position) in enumerate(SLOTS):
                if mask & (1 << slot):
                    continue
                gain = 1000 * positions[position] + sum(positions.values())
                key = mask | (1 << slot)
                if key not in updated or score + gain > updated[key][0]:
                    updated[key] = (score + gain, {**chosen, slot: index})
        best = updated
    _score, chosen = best[(1 << len(SLOTS)) - 1]
    return [chosen[slot] for slot in range(len(SLOTS))]


def collect_games(games: list[dict[str, Any]]) -> dict[str, PlayerGames]:
    """Every player's games, keyed by IPL id and by normalised callsign."""
    mvps: dict[str, list[float]] = defaultdict(list)
    rows = [p for g in games for t in g["teams"] for p in t["players"]]
    for row in rows:
        if (mvp := _mvp(row)) is not None:
            mvps[row["position"]].append(mvp)
    average = {position: sum(v) / len(v) for position, v in mvps.items()}

    players: dict[str, PlayerGames] = {}
    for row in rows:
        by_name = _norm(row["callsign"])
        player = (
            players.get(row["ipl_id"] or by_name)
            or (players.get(by_name) if not row["ipl_id"] else None)
            or PlayerGames(row["callsign"])
        )
        players[row["ipl_id"] or by_name] = player
        players.setdefault(by_name, player)
        player.positions[row["position"]] += 1
        if (mvp := _mvp(row)) is not None:
            player.ratios.append(mvp / average[row["position"]])
    return players


def rosters_from_games(games: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """``teams`` as ``lfstats_competition`` gives them, read from the games."""
    teams: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
    for game in games:
        for side in game["teams"]:
            if not side.get("competition_team"):
                continue
            for player in side["players"]:
                key = player["ipl_id"] or _norm(player["callsign"])
                entry = teams[side["competition_team"]].setdefault(
                    key,
                    {
                        "ipl_id": player["ipl_id"],
                        "callsign": player["callsign"],
                        "is_mercenary": True,
                    },
                )
                # One game as a member makes a member.
                entry["is_mercenary"] &= player["is_mercenary"]
    return [
        {"name": name, "players": list(players.values())}
        for name, players in sorted(teams.items())
    ]


def build_team(team: dict[str, Any], played: dict[str, PlayerGames]) -> dict[str, Any]:
    """One Team: the six starters in ``SLOTS`` order, then the bench by games."""

    def games_of(player: dict[str, Any]) -> PlayerGames:
        return (
            played.get(player["ipl_id"])
            or played.get(_norm(player["callsign"]))
            or PlayerGames(player["callsign"])
        )

    def by_games(mercenary: bool) -> list[PlayerGames]:
        rows = [games_of(p) for p in team["players"] if p["is_mercenary"] == mercenary]
        return sorted(rows, key=lambda p: (-sum(p.positions.values()), p.callsign))

    members = by_games(mercenary=False)
    candidates = members + by_games(mercenary=True)[: max(0, 6 - len(members))]
    starters = pick_starters([p.positions for p in candidates])
    ordered = [(candidates[i], name) for i, (name, _pos) in zip(starters, SLOTS)]
    ordered += [
        (player, "")
        for i, player in enumerate(candidates)
        if i not in starters and player.positions
    ]

    names: set[str] = set()
    players = []
    for player, slot in ordered:
        name, n = player.callsign.strip(), 2
        while name in names:
            name, n = f"{player.callsign.strip()} ({n})", n + 1
        names.add(name)
        position = dict(SLOTS).get(slot)
        players.append(
            {
                "name": name,
                "slot": slot,
                "rating": rating(player.ratios),
                "preferred_roles": preferred_roles(player.positions)
                or ([position] if position else []),
            }
        )
    # Some events put the pool in the Team's name.
    name = re.sub(r"\s*\(Pool \w+\)$", "", team["name"]).strip()
    return {"name": name, "players": players}


def build_sub_group(
    team: dict[str, Any], played: dict[str, PlayerGames]
) -> dict[str, Any]:
    """One trio / duo. Its players took every position in turn, so none has a
    slot or a preferred role."""
    players = []
    for player in sorted(team["players"], key=lambda p: p["callsign"].casefold()):
        if player["is_mercenary"]:
            continue
        name = player["callsign"].strip()
        games = played.get(player["ipl_id"]) or played.get(_norm(name))
        players.append(
            {
                "name": name,
                "slot": "",
                "rating": rating(games.ratios if games else []),
                "preferred_roles": [],
            }
        )
    return {"name": team["name"].strip(), "players": players}


def build_template(
    event: Event, teams: list[dict[str, Any]], games: list[dict[str, Any]]
) -> dict[str, Any]:
    """One entry of the templates file."""
    played = collect_games(games)
    build = build_sub_group if event.group_matches else build_team
    extra = {"group_matches": event.group_matches} if event.group_matches else {}
    return {
        "key": event.slug,
        "name": event.name,
        "year": event.year,
        "host": event.host,
        "format": event.format,
        "rr_legs": event.rr_legs,
        "split_pool": event.split_pool,
        "rrde_combo": event.rrde_combo if event.format == _RR_DE else "",
        **extra,
        "teams": [build(team, played) for team in (teams or rosters_from_games(games))],
    }


def _load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))["data"] if path.exists() else {}


def main(argv: list[str]) -> None:
    source, out = Path(argv[1]), Path(argv[2])
    templates = [
        build_template(
            event,
            _load(source / "comp" / f"{event.slug}.json").get("teams", []),
            _load(source / "games" / f"{event.slug}.json"),
        )
        for event in EVENTS
    ]
    # One Player per line: a rebuild then diffs by Player.
    text = json.dumps(templates, ensure_ascii=False, indent=1)
    text = re.sub(
        r"\{\s+(\"name\": [^\n]+)\s+(\"slot\": [^\n]+)\s+(\"rating\": [^\n]+)\s+"
        r"\"preferred_roles\": \[\s*([^\]]*?)\s*\]\s+\}",
        lambda m: '{%s %s %s "preferred_roles": [%s]}'
        % (m[1], m[2], m[3], re.sub(r"\s+", " ", m[4])),
        text,
    )
    out.write_text(text + "\n", encoding="utf-8", newline="\n")
    print(
        f"{len(templates)} templates, {sum(len(t['teams']) for t in templates)} teams"
    )


if __name__ == "__main__":
    main(sys.argv)
