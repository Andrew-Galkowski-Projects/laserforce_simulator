"""LG-02x-2 — pure Trios / Duos math: the rotating-partner schedule, the role
rotation and the Sub-group table order.

A **Sub-group** is a trio or a duo that stays together for a whole Tournament.
Two trios (or three duos) make a side of six, with other partners every Match.
The rules come from the real events (docs/agents/matches/tournaments-trios-duos.md).

Frozen import allowlist: ``collections``, ``dataclasses``, ``itertools``,
``random``. No Django, ORM or I/O (``TestNoDjangoImportsLeaked``). The schedule
uses its own fixed-seed ``random.Random``, so the same field gives the same one.
"""

import random
from collections import Counter
from dataclasses import dataclass
from itertools import combinations, permutations

# ``Tournament.format`` -> players per Sub-group.
GROUP_SIZES: dict[str, int] = {"trios": 3, "duos": 2}
SIDE_SIZE = 6
# Bounds the schedule search; far above any real event (16 duos).
MAX_GROUPS = 40

# The slots a Sub-group fills together in one Round, as the real events played it.
SLOT_SETS: dict[int, tuple[tuple[str, ...], ...]] = {
    3: (("commander", "scout_1", "scout_2"), ("heavy", "medic", "ammo")),
    2: (("commander", "heavy"), ("scout_1", "scout_2"), ("medic", "ammo")),
}

# Playing with the same partners again is worse than facing the same opponents.
_PARTNER_WEIGHT = 3
_MAX_PASSES = 6
_SCHEDULE_SEED = 20261102

Side = tuple[int, ...]


@dataclass(frozen=True)
class GroupFixture:
    """One Match: the Sub-group ids of both sides, in playing order."""

    round_number: int  # 1-based; a Sub-group plays at most once per number
    side_a: Side
    side_b: Side


@dataclass(frozen=True)
class SideRoles:
    """One side's ``{slot suffix: player id}`` in each of a Match's two Rounds."""

    round1: dict[str, int]
    round2: dict[str, int]


def groups_per_match(size: int) -> int:
    return 2 * SIDE_SIZE // size


def even_match_count(groups: int, size: int, wanted: int) -> int:
    """The smallest number of Matches each, from ``wanted`` up, that the whole
    field can play equally often."""
    each = max(1, wanted)
    while groups * each % groups_per_match(size):
        each += 1
    return each


def _pairs(a: Side, b: Side) -> list[tuple[bool, int, int]]:
    """``(partners?, low id, high id)`` for every pair that meets in a Match."""
    partners = [
        (True, min(x, y), max(x, y))
        for side in (a, b)
        for x, y in combinations(side, 2)
    ]
    return partners + [(False, min(x, y), max(x, y)) for x in a for y in b]


class _Meetings:
    """How often each pair has met; ``add`` returns the change in unevenness
    (the weighted sum of squared counts)."""

    def __init__(self) -> None:
        self.counts: Counter[tuple[bool, int, int]] = Counter()

    def add(self, match: list[list[int]], sign: int) -> int:
        change = 0
        for pair in _pairs(tuple(match[0]), tuple(match[1])):
            before = self.counts[pair]
            self.counts[pair] = before + sign
            weight = _PARTNER_WEIGHT if pair[0] else 1
            change += weight * ((before + sign) ** 2 - before**2)
        return change


def group_schedule(group_ids: list[int], size: int, each: int) -> list[GroupFixture]:
    """Every Sub-group plays exactly ``each`` Matches, with partners and
    opponents spread as evenly as a local search finds. Deterministic.

    Raises ``ValueError`` for a field too small for one Match, above
    ``MAX_GROUPS``, or that ``each`` does not divide evenly
    (:func:`even_match_count`).
    """
    n, per_match = len(group_ids), groups_per_match(size)
    if not per_match <= n <= MAX_GROUPS:
        raise ValueError(f"needs {per_match} to {MAX_GROUPS} groups, got {n}")
    if n * each % per_match:
        raise ValueError(f"{n} groups cannot play {each} matches each")

    rng = random.Random(_SCHEDULE_SEED)
    meetings = _Meetings()
    left = dict.fromkeys(group_ids, each)
    rounds: list[list[list[list[int]]]] = []
    while total := sum(left.values()):
        size_of_round = min(n, total) // per_match * per_match
        # Most Matches left first, so nobody falls more than one Match behind.
        shuffled = rng.sample(group_ids, n)
        playing = sorted(shuffled, key=lambda g: -left[g])[:size_of_round]
        rng.shuffle(playing)
        for group in playing:
            left[group] -= 1
        half = per_match // 2
        rounds.append(
            [
                [playing[i : i + half], playing[i + half : i + per_match]]
                for i in range(0, size_of_round, per_match)
            ]
        )
        for match in rounds[-1]:
            meetings.add(match, 1)

    for _ in range(_MAX_PASSES):
        if not any([_improve_round(matches, meetings) for matches in rounds]):
            break
    return [
        GroupFixture(number, tuple(side_a), tuple(side_b))
        for number, matches in enumerate(rounds, start=1)
        for side_a, side_b in matches
    ]


def _improve_round(matches: list[list[list[int]]], meetings: _Meetings) -> bool:
    """Swap two Sub-groups of one round wherever that evens the meetings out."""
    improved = False
    seats = [
        (m, s, i)
        for m, match in enumerate(matches)
        for s, side in enumerate(match)
        for i in range(len(side))
    ]
    for (m1, s1, i1), (m2, s2, i2) in combinations(seats, 2):
        if (m1, s1) == (m2, s2):
            continue
        touched = [matches[m] for m in {m1, m2}]
        side1, side2 = matches[m1][s1], matches[m2][s2]
        change = sum(meetings.add(match, -1) for match in touched)
        side1[i1], side2[i2] = side2[i2], side1[i1]
        change += sum(meetings.add(match, 1) for match in touched)
        if change < 0:
            improved = True
            continue
        for match in touched:
            meetings.add(match, -1)
        side1[i1], side2[i2] = side2[i2], side1[i1]
        for match in touched:
            meetings.add(match, 1)
    return improved


def role_plan(
    fixtures: list[tuple[Side, Side]], members: dict[int, tuple[int, ...]]
) -> list[tuple[SideRoles, SideRoles]]:
    """Who plays which slot in every Match, both sides, in fixture order.

    In a Match a Sub-group plays two different ``SLOT_SETS``, one per Round, and
    its members trade places each time a set comes round again. So over three
    Matches a trio's Players each play every role once and Scout twice; duos
    come out as close to that as the schedule allows. ``members`` maps a
    Sub-group id to its Player ids. Deterministic.
    """
    played: Counter[tuple[int, int]] = Counter()  # (group, slot set) -> Rounds

    def side_roles(side: Side) -> SideRoles:
        sets = SLOT_SETS[len(members[side[0]])]
        orders = list(permutations(range(len(sets))))

        def unevenness(chosen: tuple[Side, Side]) -> int:
            extra = Counter((g, k) for order in chosen for g, k in zip(side, order))
            return sum(
                (played[key] + count) ** 2 for key, count in extra.items()
            ) - sum(played[key] ** 2 for key in extra)

        # Nobody keeps the same set for both Rounds.
        first, second = min(
            (
                (a, b)
                for a in orders
                for b in orders
                if all(x != y for x, y in zip(a, b))
            ),
            key=unevenness,
        )
        rounds = []
        for order in (first, second):
            slots: dict[str, int] = {}
            for group, set_index in zip(side, order):
                turn = played[group, set_index]
                played[group, set_index] += 1
                players = members[group]
                for i, slot in enumerate(sets[set_index]):
                    slots[slot] = players[(i + turn) % len(players)]
            rounds.append(slots)
        return SideRoles(*rounds)

    return [(side_roles(a), side_roles(b)) for a, b in fixtures]
