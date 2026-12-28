# Every skill area counts in the hit roll

**Status:** Accepted (CAL-07, 2026-12-28)

## Context

The owner wants a simulated tournament to come out like the real one, with stats allocated as in
Kodama's talk "How to Improve in SM5": awareness 35%, positioning 25%, physical ability 15%,
adaptability 10%, communication 10%, mechanical skill 5%.

The simulator did close to the reverse. In 248 rounds with every stat randomised, accuracy and
survival (the 5%) decided almost every margin, `player_awareness` moved it some, and positioning,
communication, teamwork and game awareness had no effect that could be told from chance.

The real games side with the talk. Over the 128 usable Internationals 2026 games, team accuracy
and survival add nothing to a prediction that already has the talk's weighted average of the
LFStats-built stats. That average alone picks 105 of the 128 winners.

## Decision

- `matches/sim_helpers/skill.py` weights a player's stats by the talk's shares into one
  **Skill rating**.
- The hit roll adds `SKILL_WEIGHT` x (shooter's rating - target's rating) to
  `HIT_BASE + accuracy - survival`. Equal ratings add nothing, so an even game is unchanged.
- The LFStats import keeps a quarter of a player's distance from their position's average accuracy
  and survival (`mechanical_spread` 0.25), because those numbers are partly results of the skill
  now counted on its own.
- `adaptability` joins `_SIMULATION_STATS`.

## Consequences

- Raising any stat in the six areas now helps win games.
- With the stats' real effect measured, the rating picks 106 of 128 Internationals 2026 winners
  over many replays (98 before). A few replays show less, because luck is large in one round
  (`docs/lfstats-import.md`, **Skill rating**).
- Teams that differ in every stat are further apart than before, in Leagues with made-up players too.
- Seeded rounds change. Stored rounds are not migrated (ADR-0004).
- Players imported before this keep their old accuracy and survival until imported again.

## Rejected alternatives

- **Change only the imported stats.** It fits the results as well, but `survival` would stand for
  overall skill, and editing a player's positioning or communication would still do nothing.
- **Give each quiet stat its own mechanic first.** That is the long-term aim, and the rating can
  shrink as mechanics arrive. Each needs its own design, and none has real data to check it alone.
