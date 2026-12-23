"""Builds small ``.tdf`` logs for the IMPORT-01 tests.

``TdfBuilder`` starts as a valid SM5 game of two teams of five, one player per
role: ``#R1`` .. ``#R5`` (Fire, team 0) and ``#B1`` .. ``#B5`` (Ice, team 1), the
number being the role code (1 Commander, 2 Heavy, 3 Scout, 4 Ammo, 5 Medic).
Bases are ``@R``, ``@B`` and ``@N``.
"""

from __future__ import annotations

from dataclasses import dataclass, field

ROLE_NAMES = {1: "Commander", 2: "Heavy", 3: "Scout", 4: "Ammo", 5: "Medic"}


@dataclass
class TdfBuilder:
    centre: str = "4-43"
    mission_type: str = "5"
    #: Record 1's desc; ``fps_sm5`` writes ``Space Marines 5 (fps_sm5, <map>, round <n>)``.
    mission: str = "Space Marines 5"
    colours: tuple[str, str] = ("Fire", "Ice")
    team_names: tuple[str, str] = ("Fire Team", "Ice Team")
    start: str = "20260405193000"
    end_ms: int = 900_000
    players: list[tuple[str, str, int, int]] = field(
        default_factory=lambda: [
            (f"#{side}{code}", f"{name} {side}", team, code)
            for team, side in ((0, "R"), (1, "B"))
            for code, name in ROLE_NAMES.items()
        ]
    )
    #: Entity id -> the memberId its ``3`` row ends with (IMPORT-08); a player
    #: not in it has no memberId column.
    members: dict[str, str] = field(default_factory=dict)
    rows: list[tuple[object, ...]] = field(default_factory=list)
    tail: list[tuple[object, ...]] = field(default_factory=list)
    ends: dict[str, tuple[int, str, int]] = field(default_factory=dict)
    stats: dict[str, dict[int, int]] = field(default_factory=dict)

    def add(self, *rows: tuple[object, ...]) -> "TdfBuilder":
        """Append records as given, before the mission end."""
        self.rows.extend(rows)
        return self

    def event(self, ms: int, code: str, actor: str, target: str = "") -> "TdfBuilder":
        extra = (target,) if target else ()
        return self.add((4, ms, code, actor, " does ", *extra))

    def down(self, ms: int, *entities: str) -> "TdfBuilder":
        return self.add(*((9, ms, e, 3) for e in entities))

    def end(
        self, entity: str, *, code: str = "02", score: int = 0, ms: int | None = None
    ) -> "TdfBuilder":
        self.ends[entity] = (self.end_ms if ms is None else ms, code, score)
        return self

    def stat(self, entity: str, **values: int) -> "TdfBuilder":
        """Set end counters: medic_hits, medic_nuked, lives, shots."""
        columns = {"medic_hits": 10, "medic_nuked": 12, "lives": 16, "shots": 17}
        self.stats.setdefault(entity, {}).update(
            {columns[name]: value for name, value in values.items()}
        )
        return self

    def text(self) -> str:
        lines: list[tuple[object, ...]] = [
            (";0/info", "file-version", "program-version", "centre"),
            (0, "2.7", "9.9.99", self.centre),
            (1, self.mission_type, self.mission, self.start, 900_000, 0),
            (2, 0, self.team_names[0], 11, self.colours[0], "#FF5000"),
            (2, 1, self.team_names[1], 13, self.colours[1], "#0060FF"),
            (4, 0, "0100", "* Mission Start *"),
            *(
                (3, 0, pid, "player", name, team, 0, code, "Suit")
                + ((self.members[pid],) if pid in self.members else ())
                for pid, name, team, code in self.players
            ),
            (3, 0, "@R", "standard-target", "Red Base", 0, 0, 0, "Target"),
            (3, 0, "@B", "standard-target", "Blue Base", 1, 0, 0, "Target"),
            (3, 0, "@N", "generator-target", "Generator", 2, 0, 0, "Target"),
            *self.rows,
            (4, self.end_ms, "0101", "* Mission End *"),
            *self.tail,
        ]
        for pid, _name, _team, _code in self.players:
            ms, code, score = self.ends.get(pid, (self.end_ms, "02", 0))
            lines.append((6, ms, pid, code, score))
            stats = self.stats.get(pid, {})
            lines.append((7, pid, *(stats.get(i, 0) for i in range(2, 25))))
        return "\r\n".join("\t".join(str(c) for c in line) for line in lines) + "\r\n"

    def data(self) -> bytes:
        return self.text().encode("utf-16")


def fps_game() -> TdfBuilder:
    """A short ``fps_sm5`` style game: counters recorded after each event.

    Red's Commander tags Blue's Scout, arms a nuke and detonates it; Blue's
    Heavy missiles Red's Medic; Red's Scout takes Blue's base; Red's Ammo
    resupplies Red's Scout; and Blue's Scout loses the last life to a tag.
    """
    b = TdfBuilder(centre="0-0", end_ms=60_000)
    starts = {1: (15, 30, 5), 2: (10, 20, 5), 3: (15, 30, 0), 4: (10, 15, 0)}
    starts[5] = (20, 15, 0)
    for pid, _name, _team, code in b.players:
        lives, shots, missiles = starts[code]
        if pid == "#B3":
            lives = 5
        b.add((11, 0, pid, 0, lives), (12, 0, pid, 0, shots), (13, 0, pid, 0, missiles))
    b.event(1000, "0206", "#R1", "#B3").add(
        (12, 1000, "#R1", -1, 29),
        (5, 1000, "#R1", 0, 100, 100),
        (5, 1000, "#B3", 0, -20, -20),
        (11, 1000, "#B3", -1, 4),
    ).down(1000, "#B3")
    b.event(5000, "0404", "#R1")
    b.event(9000, "0405", "#R1").add((5, 9000, "#R1", 100, 500, 600))
    for i, (pid, left) in enumerate(
        (("#B1", 12), ("#B2", 7), ("#B3", 1), ("#B4", 7), ("#B5", 17))
    ):
        b.add((11, 9000 + i, pid, -3, left)).down(9000 + i, pid)
    b.event(20_000, "0300", "#B2", "#R5")
    b.event(21_000, "0306", "#B2", "#R5").add(
        (13, 21_000, "#B2", -1, 4),
        (5, 21_000, "#B2", 0, 500, 500),
        (5, 21_000, "#R5", 0, -100, -100),
        (11, 21_000, "#R5", -2, 18),
    ).down(21_000, "#R5")
    b.event(30_000, "0204", "#R3", "@B").add(
        (12, 30_000, "#R3", -1, 29), (5, 30_000, "#R3", 0, 1001, 1001)
    )
    b.event(35_000, "0500", "#R4", "#R3").add((12, 35_000, "#R3", 10, 39)).down(
        35_000, "#R3"
    )
    b.event(40_000, "0206", "#R2", "#B3").add(
        (12, 40_000, "#R2", -1, 19),
        (5, 40_000, "#R2", 0, 100, 100),
        (5, 40_000, "#B3", -20, -20, -40),
        (11, 40_000, "#B3", -1, 0),
    ).down(40_000, "#B3")
    b.tail = [
        (101, "greybox", "Greybox", -20.0, -15.0, 40.0, 30.0),
        (100, 0, "#R1", 1.5, 0.0, -2.25, 90.0),
        (100, 500, "#R1", 2.0, 0.0, -2.25, 95.0),
    ]
    finals = {
        "#R1": (600, 15, 29),
        "#R2": (100, 10, 19),
        "#R3": (1001, 15, 39),
        "#R4": (0, 10, 15),
        "#R5": (-100, 18, 15),
        "#B1": (0, 12, 30),
        "#B2": (500, 7, 20),
        "#B3": (-40, 0, 30),
        "#B4": (0, 7, 15),
        "#B5": (0, 17, 15),
    }
    for pid, (score, lives, shots) in finals.items():
        b.end(pid, code="04" if lives == 0 else "02", score=score)
        b.stat(pid, lives=lives, shots=shots)
    return b
