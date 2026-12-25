# Trios and Duos rotate partners and have no finals

**Status:** Accepted (LG-02x-2, 2026-12-25). Extends
[ADR-0022](0022-random-draw-player-pool-tournament.md), whose drawn Teams stay together.

## Context

The plan for LG-02x-2 was to place trios and duos on one fixed drawn Team for the whole Tournament,
and to track their results beside the Team's. LFstats holds two real events, and neither ran that way.

- Syracuse Trios 2026: 9 trios, 12 matches each, two trios a side. Every pair of trios were partners
  once or twice. Every player played every position over the event.
- Loveland Duos 2023: 16 duos, 18 to 20 games each, three duos a side.

Both ranked the trio or duo itself. Syracuse had no finals; Loveland played three finals games that
name no winning duo.

## Decision

- Two trios or three duos make a side, with other partners every Match. The whole schedule is built at
  the lock, because it does not depend on results.
- The Sub-group is ranked and is the champion. There is no fixed Team and no elimination stage.
- Roles follow a fixed plan, not `role_assignment_mode`, so that everyone plays every Role.
- `champion_sub_group` is a new column. `champion` is a Team, and no Team wins here.

## Consequences

- Code that reads `champion` must also handle a completed Tournament where it is null.
- Each pairing of partners makes a marked draw Team, so a big field makes many of them.
- A Season phase cannot use the formats, because its enrolled Teams are not Sub-groups.
