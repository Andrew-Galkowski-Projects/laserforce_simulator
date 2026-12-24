"""LG-01 schedule generator — pure deterministic fixture-list builder.

Public surface:

* ``SCHEDULE_FORMATS`` — tuple of accepted schedule-format names.
* ``ScheduleFixture`` — frozen dataclass describing one fixture
  (``matchday``, ``round_number``, ``team_a_id``, ``team_b_id``).
* ``generate_schedule(team_ids, schedule_format="single_round_robin")``
  — returns a deterministic ``list[ScheduleFixture]`` sorted by
  ``(matchday, team_a_id)``. The output is a function of the *set* of
  ``team_ids`` (the function sorts ascending internally before running
  the algorithm).
* ``pool_fixtures(team_ids, legs)`` -- a Tournament's pool play: 1 to 3 round
  robins, played one after another.
* ``split_pools(ranked_ids, split)`` / ``split_pool_fixtures(...)`` -- the
  **Split pool**: the ranked field cut into two pools, one round robin in each.

Frozen import allowlist (the only modules this file may import):
``dataclasses``, ``typing``. No Django, no ``random``, no ``datetime``,
no I/O, no logging. The contract is enforced by the
``TestNoDjangoImportsLeaked`` subprocess check.
"""

from dataclasses import dataclass

SCHEDULE_FORMATS: tuple[str, ...] = ("single_round_robin", "double_round_robin")

POOL_LEGS: tuple[int, ...] = (1, 2, 3)


# Internal bye sentinel used by the circle method when N is odd. Pairs
# containing this value are dropped from the output. Documented here so
# tests can assert it never leaks into a fixture.
_BYE_SENTINEL: int = -1


@dataclass(frozen=True)
class ScheduleFixture:
    """One scheduled fixture in a Season."""

    matchday: int  # 1-based
    round_number: int  # 1 or 2
    team_a_id: int  # min of the pair
    team_b_id: int  # max of the pair
    leg: int = 1  # LG-02-Part2c-3a — 1 (single-RR / leg 1) or 2 (double-RR leg 2)


def generate_schedule(
    team_ids: list[int],
    schedule_format: str = "single_round_robin",
) -> list[ScheduleFixture]:
    """Return the deterministic fixture list for these enrolled teams.

    Args:
        team_ids: list of team ids. Sorted ascending internally before
            the algorithm runs, so the output is a function of the *set*,
            not of input order.
        schedule_format: one of ``SCHEDULE_FORMATS``.

    Returns:
        list of ``ScheduleFixture`` sorted by ``(matchday, team_a_id)``.

    Raises:
        ValueError: if ``schedule_format`` not in ``SCHEDULE_FORMATS``.
        ValueError: if ``len(team_ids) < 2``.
    """
    if schedule_format not in SCHEDULE_FORMATS:
        raise ValueError(
            f"Unknown schedule_format {schedule_format!r}; "
            f"expected one of {SCHEDULE_FORMATS}"
        )
    if len(team_ids) < 2:
        raise ValueError(
            f"generate_schedule requires at least 2 team_ids; got {len(team_ids)}"
        )

    # Sort ascending so the output depends only on the *set* of inputs.
    sorted_ids = sorted(team_ids)

    # Append the bye sentinel for odd N so the circle method has an
    # even number of slots; pairs involving the sentinel are dropped
    # from the output.
    if len(sorted_ids) % 2 == 1:
        slots = sorted_ids + [_BYE_SENTINEL]
    else:
        slots = list(sorted_ids)

    n = len(slots)  # even after the bye-padding above
    # Round-1 matchdays span 1..n-1 (so n-1 matchdays).
    round1_fixtures: list[ScheduleFixture] = []

    # Circle method: fix slots[0]; rotate slots[1:] across n-1 steps.
    fixed = slots[0]
    rotating = list(slots[1:])
    rotating_len = len(rotating)  # = n - 1

    for k in range(rotating_len):
        matchday = k + 1  # 1-based
        # Pair the fixed slot with the head of the rotating slice.
        pair_fixed = (fixed, rotating[0])
        pairs: list[tuple[int, int]] = [pair_fixed]
        # Pair the remaining rotating slots symmetrically.
        for i in range(1, rotating_len // 2 + 1):
            left = rotating[i]
            right = rotating[rotating_len - i]
            assert left != right, "circle-method centre wrap should never happen"
            pairs.append((left, right))

        for a, b in pairs:
            if a == _BYE_SENTINEL or b == _BYE_SENTINEL:
                continue
            team_a_id = min(a, b)
            team_b_id = max(a, b)
            round1_fixtures.append(
                ScheduleFixture(
                    matchday=matchday,
                    round_number=1,
                    team_a_id=team_a_id,
                    team_b_id=team_b_id,
                )
            )

        # Rotate the rotating slice one step (head moves to tail).
        rotating = [rotating[-1]] + rotating[:-1]

    # Round-2 matchdays span n..2*(n-1); each round-1 matchday's
    # fixtures replay with round_number=2 on matchday k + (n-1).
    round2_fixtures: list[ScheduleFixture] = []
    for fixture in round1_fixtures:
        round2_fixtures.append(
            ScheduleFixture(
                matchday=fixture.matchday + (n - 1),
                round_number=2,
                team_a_id=fixture.team_a_id,
                team_b_id=fixture.team_b_id,
            )
        )

    all_fixtures = round1_fixtures + round2_fixtures
    all_fixtures.sort(key=lambda f: (f.matchday, f.team_a_id))

    if schedule_format == "double_round_robin":
        # LG-02-Part2c-3a: leg 2 replays the single-RR list re-emitted with
        # leg=2 on a matchday calendar offset by 2*(n-1) so it plays
        # SEQUENTIALLY after leg 1 (one monotonic 1..4*(n-1) calendar).
        leg_offset = 2 * (n - 1)
        leg2_fixtures = [
            ScheduleFixture(
                matchday=fixture.matchday + leg_offset,
                round_number=fixture.round_number,
                team_a_id=fixture.team_a_id,
                team_b_id=fixture.team_b_id,
                leg=2,
            )
            for fixture in all_fixtures
        ]
        double_fixtures = all_fixtures + leg2_fixtures
        double_fixtures.sort(key=lambda f: (f.matchday, f.team_a_id))
        return double_fixtures

    return all_fixtures


def pool_fixtures(team_ids: list[int], legs: int) -> list[ScheduleFixture]:
    """A Tournament's pool play: ``legs`` round robins on one calendar.

    Two legs are exactly ``generate_schedule(team_ids)``. ``round_number`` is
    the leg (1..3). Raises ``ValueError`` for a leg count outside ``POOL_LEGS``.
    """
    if legs not in POOL_LEGS:
        raise ValueError(f"Unknown leg count {legs!r}; expected one of {POOL_LEGS}")
    both = generate_schedule(team_ids)
    first = [f for f in both if f.round_number == 1]
    span = max(f.matchday for f in first)
    return [
        ScheduleFixture(
            matchday=f.matchday + span * leg,
            round_number=leg + 1,
            team_a_id=f.team_a_id,
            team_b_id=f.team_b_id,
        )
        for leg in range(legs)
        for f in first
    ]


def split_pools(ranked_ids: list[int], split: str) -> tuple[list[int], list[int]]:
    """Cut a ranked field into the two pools of a **Split pool**.

    ``halves`` puts the top half (the larger one for an odd field) in the first
    pool; ``alternating`` puts ranks 1, 3, 5... there. Raises ``ValueError``
    for any other ``split``.
    """
    if split == "halves":
        middle = (len(ranked_ids) + 1) // 2
        return ranked_ids[:middle], ranked_ids[middle:]
    if split == "alternating":
        return ranked_ids[::2], ranked_ids[1::2]
    raise ValueError(f"Unknown split {split!r}")


def split_pool_fixtures(
    ranked_ids: list[int], split: str, *, after_matchday: int
) -> list[ScheduleFixture]:
    """One round robin inside each half of the Split pool, both pools sharing
    matchdays that start after ``after_matchday``."""
    fixtures = [
        ScheduleFixture(
            matchday=f.matchday + after_matchday,
            round_number=f.round_number,
            team_a_id=f.team_a_id,
            team_b_id=f.team_b_id,
        )
        for pool in split_pools(ranked_ids, split)
        for f in pool_fixtures(pool, 1)
    ]
    # Stable: the first pool's fixtures stay ahead within a matchday.
    return sorted(fixtures, key=lambda f: f.matchday)
