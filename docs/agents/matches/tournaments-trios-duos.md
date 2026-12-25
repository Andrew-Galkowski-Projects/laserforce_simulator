# Trios and Duos Tournaments (LG-02x-2)

Formats `trios` and `duos`. Why partners rotate, and why there are no finals:
[ADR-0052](../../adr/0052-trios-and-duos-rotate-partners.md). Term: **Sub-group** (GLOSSARY).
Migration: `0073_tournament_sub_groups`.

## Rules

- `Tournament.group_size` is 3 / 2, and 0 for every other format: branch on it. The format forces
  `team_assembly="player_pool"`; no Teams, Seeding, series or role mode.
- A Match takes 4 trios or 6 duos, so that is the smallest field; `MAX_GROUPS` is 40.
- `group_matches` (1 to 24, default 12) is the Matches per Sub-group. The lock rounds it up until
  everyone can play the same number, and saves the result. 24 bounds the schedule search (about 5 s
  for 40 duos at 30).
- Table order: Match points, Match wins, the Sub-group's own score, name. The leader is
  `champion_sub_group`; `champion` stays null.

## Code

- `matches/group_play.py` (pure): `group_schedule` spreads partners first, then opponents, with its
  own fixed-seed RNG; `role_plan` gives every Player every Role as evenly as the fixtures allow. The
  same field gives the same answer, so the plan is **not stored**: `build_group_role_hook` works it
  out again before each Match. Changing either function changes the roles of Tournaments in progress.
- `matches/tournament_groups.py` (ORM): `build_group_play` (called by `lock_and_build`) makes one
  `BracketNode` per Match (`bracket_type="group_play"`, best of 1). Each side is a marked draw Team,
  shared by every Match with the same partners and linked by `TournamentSubGroup.side_teams`.
  `sub_group_standings` is computed on read. `complete_group_play_if_finished` crowns the leader.
- `matches/tournament_services/sub_groups.py`: `SubGroupForm`, `register_sub_group`,
  `split_up_sub_group`, `draw_sub_groups`. The draw deals the Players not registered by hand by
  Tier, as the Player-pool draw does, and a re-draw keeps the registered ones (`is_drawn=False`).
- Past events: Syracuse Trios 2026 and Loveland Duos 2023 (`docs/lfstats-import.md`). Each trio / duo
  gets a Team holding its Players, so they are not on the Free Agents Team.

## Angular

`tournaments/sub-groups.ts` holds `groupSize`, `groupNoun` and `groupsPerMatch`.
`tournament-pool/tournament-sub-groups` is the setup part; `tournament-results/sub-group-standings`
is the table and the Player ranking. The League phase composer does not offer the formats.

## Tests

`test_group_play.py`, `test_tournament_sub_groups.py`, `test_tournament_templates.py`,
`laserforce_simulator/test_lfstats_tournament_templates.py`.
