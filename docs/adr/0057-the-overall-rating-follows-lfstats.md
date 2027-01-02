# The Overall rating is weighted by skill area, close to the LFStats order

**Status:** Accepted (SM5-09, 2027-01-01)

## Context

`Player.overall_rating` was the plain mean of all 19 stats. It sets salaries, seeding, draws and
potential. Since ADR-0053 the simulator rates a player by the talk's six skill areas (the Skill
rating) instead. The Overall rating should also put real players in about the order of LFStats'
global player rating.

We compared the 175 imported players that LFStats ranks (rank correlation, 1 is the same order):

| Overall rating | Correlation |
|---|---|
| Plain mean of 19 stats (before) | 0.878 |
| The Skill rating's shares | 0.859 |
| **Awareness 50%, positioning 10%, the other shares kept** | **0.888** |
| Best shares on a 5% grid (awareness 60%, positioning 5%) | 0.896 |
| Every stat fitted freely, scored on players left out of the fit | 0.910 |

Positioning is the weak spot: its stat comes from uptime and hits for and against, and lines up
with the LFStats rating at only 0.60, while the awareness stats reach 0.85 to 0.89.

## Decision

- The Overall rating weighs awareness 50%, positioning 10%, physical 15%, adaptability 10%,
  communication 10% and mechanical 5% (`skill.OVERALL_SHARES`).
- The Skill rating keeps the talk's shares (awareness 35%, positioning 25%). It drives the hit roll,
  and changing it would change every simulated game.
- The four synergies and `resupply_efficiency` are in none of the areas, so they do not count.
- `skill.STAT_WEIGHTS` holds the shares as whole numbers out of 1,200. `Player.overall_rating`, the
  database sort (`annotate_overall_rating`) and the Player form repeat the same sum.
- Migration `matches/0077` brings stored ratings history, potential and salaries onto the new scale.

## Consequences

- A team of 50s still rates 50 and costs the same, so the salary cap and the finance figures stand.
- Ratings spread out more, because fewer stats carry the weight. Salaries do as well.
- Old seedings and finished drafts are not redone.
- LFStats says nothing about speed, stamina, flexibility and resource awareness (50 for every
  imported player), so the comparison cannot judge their shares.

## Rejected alternatives

- **The Skill rating itself, one number for both.** Its order is further from LFStats than the plain
  mean was.
- **The fitted weights.** They drop most stats to zero, and the gain is small.
