# Better players do more, not only hit more

**Status:** Accepted (CAL-08, 2026-12-29). Builds on [ADR-0053](0053-every-skill-area-counts-in-the-hit-roll.md).

## Context

After CAL-07 the gap between good and bad players' MVP was still about half the real one. On
LFStats, a player whose average MVP is one point higher lands about twice as many extra shots,
missiles and Medic hits as the simulator gave them. Their hit difference already matched for
Commanders and Heavies. So real good players do more in a round, while the simulated ones only won
more of the same fights.

The import also read accuracy wrongly. LFStats counts a Resupply and a Base hit as shots that hit,
so Ammos and Medics came in as the best shots in the game.

## Decision

- **Hesitation.** A player who rolls a Tag may pass it up. The chance has a base per Role and falls
  as the Skill rating rises (`skill.HESITATION`).
- **Missiles.** A Commander's or Heavy's pull toward a missile doubles every 7 points of rating.
- **Medic hits.** A better player picks out an Active enemy Medic in sight.
- **Bases.** Heavies, Scouts, Ammos and Medics now also set out for their Bases on their own, at a
  chance a tick per Role (`base_run.OWN_START_CHANCE`), whatever their skill. A team that wipes out
  the other is given every Base its survivors have not taken. Real players have taken most of theirs
  by then; simulated ones had not, and those awards made wins a third too large.
- `SKILL_WEIGHT` drops from 0.5 to 0.25, because skill now also counts through these.
- The import takes accuracy on enemies only, and an average survival is 50 at every position.
  `HIT_BASE` rises from 49 to 61 to match.
- MVP counts Resupplies in accuracy, as LFStats does. The scoreboard's accuracy still counts only
  shots at players.

## Consequences

- Made-up players hit more often than before too, because `HIT_BASE` is shared.
- Saved rounds show a slightly different MVP for Ammos and Medics, because MVP is computed when
  read. Seeded rounds play out differently.
- Players imported before this need importing again: their accuracy and survival are on the old
  scale.

## Rejected alternatives

- **Push these effects until MVP matches in full.** At about 1.5 times the strength the MVP gap grew
  a little more, but wins became half again too large.
- **Raise `SKILL_WEIGHT` instead.** It makes wins larger without making good players busier.
