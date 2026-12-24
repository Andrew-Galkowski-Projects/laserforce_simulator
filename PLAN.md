# Development Plan

Organized by phase. Phases 0–2 are prerequisites for later phases; don't skip ahead.
Story IDs from `sm5_user_stories_v2.html` are referenced where applicable.

This file holds only open work. Shipped stories, with their implementation notes, live in
[`PLAN-completed.md`](PLAN-completed.md), grouped by the same phase headings.

---

## Found Issues — UX & Live-Play Fixes (added 2026-06-25)

Surfaced from hands-on use of the running app. Grouped here at the top because they
are cross-cutting UX / live-play defects rather than new feature phases. The
simulation-mechanics bugs from the same review (start-of-game state, cell-occupancy,
goal-balling) were distributed into the **Phase 3 — Simulation Mechanics Backlog**
(see `MECH-15` / `MOVE-05` / `MOVE-06`), and the score-rebase ask into `CAL-01`
there. GEN-01, NAV-01, PLAY-01, DEL-01, CRE-01, CRE-02 and CI-01 are shipped (see
[`PLAN-completed.md`](PLAN-completed.md)); the deferred GEN-02 stub remains here.
PERF-01, PERF-02, PERF-03 and PERF-04 are shipped.

### GEN-02 · [DEFERRED to bottom — see "Parked — deferred compute-tier work" (2026-06-26)]

**Deferred (2026-06-26 grill).** Pushed to the bottom of this plan — too thorny to
build now, no easy path. Two blockers surfaced: (1) a compute-tier "upgrade" can't be
the GEN-01 `ensure_fidelity` pattern — a higher *compute* tier is a genuinely different
game, so an in-place upgrade must either rewrite the scoreboard (retroactive
Standings-shift, the ADR-0029 hazard) or leave an incoherent scoreboard-vs-replay; and
(2) the `scores`-compute statistical model is blocked on baseline `score_averages` data
that doesn't exist yet (entangled with the still-pending CAL-01 re-baseline). Full
write-up parked below.

PERF-01 (the five known N+1 read actions) is **[DONE]**; see `PLAN-completed.md`.

PERF-03 (narrow the Team history Season scan) is **[DONE]**; see `PLAN-completed.md`.

PERF-02 (speed up the CI Python test job) is **[DONE]**; see `PLAN-completed.md`.

PERF-04 (rebalance the CI test shards on CI timings) is **[DONE]**; see `PLAN-completed.md`.

PERF-05 (use a fast password hasher in tests) is **[DONE]**; see `PLAN-completed.md`.

PERF-06 (rebalance the CI shards after PERF-05) is **[DONE]**; see `PLAN-completed.md`.

TEST-01 (keep test media writes out of the real `MEDIA_ROOT`) is **[DONE]**; see `PLAN-completed.md`.

TOOL-01 (script the PLAN.md to PLAN-completed.md move) is **[DONE]**; see `PLAN-completed.md`.

---

## Phase 8 — Angular Frontend Migration

Replaces Django's server-rendered HTML templates with an Angular single-page application (SPA).
Django becomes a pure API backend; Angular handles all UI in the browser. This phase requires Phase 5's
API-02 (REST API) to be complete and deployed (Phase 7) before starting.

**Approach:** migrate one feature area at a time. Django templates remain live until the Angular
equivalent is complete and verified. Django Admin is a permanent exception and is never migrated.

### ANG-06 · [DONE] Migrate views by feature area

Migrate one area at a time in order of complexity. Each item: build the Angular route/component,
verify feature parity with the existing Django template. The Django template + view stays: removal
is ANG-08 (owner, 2026-10-21 — until ANG-07 serves Angular, production is Django-only, and removing
a URL name raises NoReverseMatch site-wide). "Parity" means the same features, not the same look.
Every component uses the theme chosen in ANG-04b.

1. **[DONE] Teams list & detail** — simple CRUD table + form; good first Angular component to build
   (ANG-06a, in `PLAN-completed.md`)
2. **[DONE] Player add/edit** — stat form with live `overall_rating` preview (ANG-06b, in
   `PLAN-completed.md`)
2b. **[DONE] Generate Players + Import Roster** — the two Teams-list header actions, split out of
   ANG-06a (ANG-06 2b, in `PLAN-completed.md`)
3. **[DONE] Match list & create** — team picker, match creation, results list (ANG-06c, in
   `PLAN-completed.md`)
4. **[DONE] Round detail** — per-player stat table, MVP scores (ANG-06d, in `PLAN-completed.md`)
5. **[DONE] Event timeline** — filtered event log, color-coded by type (ANG-06e, in
   `PLAN-completed.md`)
5b. **[DONE] Playback** — scrubber, play/step/speed, live Side scoreboards, current row, beta map
   (ANG-06f, in `PLAN-completed.md`). RV-04's timeline pips and MECH-15's tick-0 frame attach here.
5c. **[DONE] Event charts** — four Shots / Lives / Points / SP charts with filters and Chart
   overlays (ANG-06g, in `PLAN-completed.md`). RES-05 and RV-04's chart toggle attach here.
6. **[DONE] Map editor** (ANG-06h, in `PLAN-completed.md`).

Items 7-20 (planned 2026-10-25, owner-approved). Each is frontend parity work like 1-6, with its own
grill. Order is by dependency, then complexity. ANG-01 covers most of their API, but not all: item 9's
Team match history had no endpoint. A check on 2026-10-26 (ANG-06-9 retro) found every screen in
10-20 has an endpoint, and four only partly cover their template. Each gap is noted on its item
below (13b, 14, 16); the item's grill confirms it.

7. **[DONE] Accounts screens** (ANG-06-7, in `PLAN-completed.md`).
8. **[DONE] Player pages** (ANG-06-8, in `PLAN-completed.md`).
9. **[DONE] Head-to-head & history** (ANG-06-9, in `PLAN-completed.md`).
10. **[DONE] Round extras** (ANG-06-10, in `PLAN-completed.md`).
11. **[DONE] Enhanced setup / detail check** (ANG-06-11, in `PLAN-completed.md`).
12. **[DONE] Batch simulate** (ANG-06-12, in `PLAN-completed.md`).
13a. **[DONE] Tournaments: list, create, participant pool** (ANG-06-13a, in `PLAN-completed.md`).
13b. **[DONE] Tournament detail** (ANG-06-13b, in `PLAN-completed.md`).
14. **[DONE] League core** (ANG-06-14, in `PLAN-completed.md`).
15. **[DONE] League stats** (ANG-06-15, in `PLAN-completed.md`).
16. **[DONE] League team & player** (ANG-06-16, in `PLAN-completed.md`).
17. **[DONE] League finances** (ANG-06-17, in `PLAN-completed.md`).
18. **[DONE] Season screens** (ANG-06-18, in `PLAN-completed.md`).
19. **[DONE] Season play loop** (ANG-06-19, in `PLAN-completed.md`).
20. **[DONE] Landing & nav** (ANG-06-20, in `PLAN-completed.md`).

Settled (owner, 2026-10-25): ANG-08 stays blocked until 7-20 are all `[DONE]` (no per-area
template removal in between); Phase 3.5 (LFS-01 / LFS-02) waits until after all of ANG-06.

**Note (ANG-04b, 2026-10-21):** ANG-06 builds to
[ADR-0043](docs/adr/0043-visual-theme-lfstats-layout-and-token-contract.md): layout B (lfstats-like)
structure, the `--lf-*` tokens and `data-lf-side` only (no hex in components), Material kept and
themed, round score = base + a separate muted `(+N elim bonus)`. Candidates left out of ANG-04b
(spec #246) for ANG-06 to scope: the MVP breakdown dialog, the player side sheet, per-player
expandable timelines, momentum and score charts (and choosing a charting library), replay controls
and log search, and position icons (roles stay CMD / HVY / SCT / AMO / MED until then).

**Note (ANG-01 re-slice, 2026-10-14):** the League / Season, League-screens and Tournament surfaces
will have full API coverage from ANG-01d-1 / ANG-01d-2 / ANG-01e / ANG-01f, but they are **not yet planned** as
ANG-06 migration items — add them (and the Accounts screens backed by ANG-01g) here once the six
items above are scoped. *Done 2026-10-25: items 7-20 above.*

ANG-07 (serve Angular from Docker) is **[DONE]**; see `PLAN-completed.md`.

ANG-08 (remove Django template views) is **[DONE]**; see `PLAN-completed.md`.

ANG-09 (Investigate a standalone single-player executable) is **[DONE]**; see `PLAN-completed.md`.

ANG-10 (serve the SPA from Django in every deploy) is **[DONE]**; see `PLAN-completed.md`.

DESK-01 (desktop App code in `main`, with tests) is **[DONE]**; see `PLAN-completed.md`.

DESK-02 (Desktop App build in CI) is **[DONE]**; see `PLAN-completed.md`.

DESK-03 (Desktop App native window) is **[DONE]**; see `PLAN-completed.md`.

DESK-04 (Desktop App distribution) is **[DONE]**; see `PLAN-completed.md`.

DESK-05 (sign the Desktop build) is **[DEFERRED]**; see *Deferred Items*.

BUG-SL-01 (Sight-line compute fails after a saved zone config) is **[DONE]**; see `PLAN-completed.md`.

## Playback debugging aids, before more calibration (owner, 2026-11-09)

The owner moved RV-06 and RV-07 ahead of CAL-03: reading tags, bases and each player's resources
off the Playback map is the debugging aid the next calibration passes need. RV-06, RV-07 and RV-08
(added by RV-07's grill) shipped (2026-11-09); MECH-21 (added by RV-08's grill: the engine's
missile follows the real Lock) shipped (2026-11-10); CAL-03 shipped (2026-11-11).

RV-06 (Playback map: position icons, tag lines and bases) is **[DONE]**; see `PLAN-completed.md`.

RV-07 (Playback map: shots, lives and special beside the moving icon) is **[DONE]**; see `PLAN-completed.md`.

RV-08 (Playback map: animate a missile) is **[DONE]**; see `PLAN-completed.md`.

MECH-21 (One Lock at a time, the missile spent at launch) is **[DONE]**; see `PLAN-completed.md`.

## Phase 3.5 — LFstats realism (added 2026-10-21)

Follow-ups to the LFstats player import (#256). The import turns real players' LFstats numbers
into the 19 Player stats. The formulas, the meaning of each stat and the sim oddities found
along the way are in [`docs/lfstats-import.md`](docs/lfstats-import.md). The rebuild tools are
`scripts/lfstats_import/` and the data is `data/lfstats_snapshot_2026-10-21.json`. Scheduled
directly after the Phase 8 Angular work (owner, 2026-10-21). LFS-01 shipped first (2026-11-03);
mechanics changes from LFS-02 or CAL-01 call for re-running its `lfstats_calibrate` harness.
Re-run on 2026-11-06 after the Syracuse scale fix (20 px squares at 1 ft, from 30 px / 5 ft):
baseline 14/36 cells; the support-survival switches T, H, M, A (`sim_helpers/support_survival.py`)
became the defaults at 15/36, objective 0.144; the real side of every cell is committed as
`data/lfstats_cell_targets.json` (`lfstats_calibrate --split targets`). Results are in
`docs/lfstats-import.md`. The three follow-up constants were re-run on top of the switches on
2026-11-06 (`docs/lfstats-import.md`, "Nukes and missiles"): the Commander nuke gate at 20 SP (#558)
is the default, with the Commander hiding while the fuse runs (`sim_helpers/nuke_arming.py`) and,
from 2026-11-07, the activation telling the enemy team only that a nuke is going off (the old
broadcast of the Commander's cell is gone; "Real nukes" in `docs/lfstats-import.md`); the
Downed option Stay weight 40 (#559) and the missile bump 30 (#560) moved no cell and stay as they
were. Where missiles died was a double spend on a hit (MECH-16, fixed) and the lock's 3-tick
exposure: a third of completed locks are dropped at impact because a participant was Downed.
The TDF event logs of the 165 Internationals games (`docs/lfstats-import.md`, "When Commanders
fire") then gave four more rules, all in `sim_helpers/nuke_arming.py` and shipped 2026-11-07: no
support resupplies an arming Commander, bar a per-nuke slip that lands about 1% of nukes (the
sim's own Medic and Ammo were 45% of its nuke cancels; in the arena 0.4% of nukes are resupplied
in the fuse),
each nuke draws its SP threshold from the real SP-at-activation table above a 20 SP floor, the
nuke weight is boosted just after the Commander comes back from a Down, and every Down ends the
nuke in `record_down` (a missile Down used to leave it armed).

CAL-02 (Tags and times tagged in line with the arena) is **[DONE]**; see `PLAN-completed.md`.

CAL-03 (Supports stay on the floor, and goal-cell variety) is **[DONE]**; see `PLAN-completed.md`.

CAL-04 (Resupply visits stick together, supports last the round) is **[DONE]**; see `PLAN-completed.md`.

MECH-23 (Hiding means getting out of sight, not a 50% miss) is **[DONE]**; see `PLAN-completed.md`.

MECH-24 (Missile dodge as an Action while being locked) is **[DONE]**; see `PLAN-completed.md`.

MECH-25 (Board flip: supports move across the arena when hiding fails) is **[DONE]**; see `PLAN-completed.md`.

MECH-26 (Base run by the supports) is **[DONE]**; see `PLAN-completed.md`.

### MECH-27 · Field of view: a heading and a sight cone (owner, 2026-11-12)

From real play. Every player on the map has a **heading** and a sight cone of 75-110 degrees
(width to be settled). The heading faces the direction of movement, except while tagging, when
it faces the player being tagged. Inside the cone a player trades Tags more readily, and an
Active player never leaves a taggable enemy in its cone untagged; outside the cone or behind, the
trading chance is lower. The cone shows on the Playback map. **Open for the grill:** the cone
width and whether a stat sets it; how "higher" and "lower" trading chances enter the shot and
Reaction-shot rolls; whether the cone also limits memory updates and detection (who "sees"
whom); heading while Stationary (hide, hold, capture); how "never leaves untagged" sits with
shot cadence and the stamina spend; the Playback drawing; the engine cost of an angle check per
pair per tick.

### MECH-28 · The locker Locks like a real player (MECH-24 grill, 2026-11-13)

From MECH-24's baseline (its round 3 in this file): the sim starts 66.5 Locks a round against a
real 15.9, puts 33% of them on a Reset-window target against a real 69%, and ends 47% of them in
the locker's own Shot, so only 18% become a missile against a real 53% (65% on a Reset-window
target, 23% on an Active one). **Open for the grill:** the `missile_player` weight and how often a
Lock starts; a preference for Reset-window targets; when a locker keeps the Lock instead of firing
(and which Shots cancel it: Reaction, Follow-up and Overwatch shots count today); the real figures
to match (Locks per game, target state, conversion by state); the Heavy's missiles per round
(3.23 against a real 1.76), moved here from MECH-24's acceptance. Depends on MECH-24.
MECH-24's `round_probe` Lock block (seeds 1-2, before MECH-24b) read 82.5 Locks a round, 9%
conversion and 52% of Locks ended by the locker's own Shot: start this grill from its acceptance run.

### MECH-29 · Only a Downed player flees a nuke (MECH-24 review, 2026-11-13)

Owner (2026-11-13): fleeing an incoming nuke should happen only while a player is deactivated; an
Active one fights on. Today `round_loop.py` sets `reacting_to_nuke` on every target-team player who
passes the awareness roll, Active or not, and the Medic and Ammo weight functions then move all
their Tag weight into Resupply (`weights.py`, the MECH-04 nuke blocks). **Open for the grill:**
whether the flag (or only its weight shift) needs not Active; what the goal override
(`choose_goal_cell`'s nuke reaction) does for an Active player; the real figures to check against.

### CAL-06 · Support base captures toward the real rate (MECH-26 grill, 2026-11-15)

MECH-26's two triggers (an allied nuke, a Tag streak) lift support live captures from Medic 0.2 /
Ammo 0.3 a round to about 0.7 / 0.7 (prototype 4b, 128 Test games); real Medics destroy 1.53 bases
a game and Ammos 1.78, a third of them more than 60 s after any allied nuke and a quarter before
the first. **Open for the grill:** what sends a support to a Base the rest of the time; the Ammo's
within-10 s-of-a-nuke share (sim 33-43%, real 15%); the other roles' gap (Scout 0.7 against 1.81,
Heavy 0.7 against 1.62). Depends on MECH-26.

### MECH-30 · A Tag needs sight when it lands (MECH-26 grill, 2026-11-15)

About 30% of Tags on the Medic land when the attacker no longer sees it, and in 21-25% of them no
enemy sees the Medic at all at that moment (32 Test games, MECH-26's streak probe, in its `PLAN-completed.md` section).
A Tag attempt is planned before the Advance and resolved after it with no fresh sight check
(`_resolve_tag_attempts` calls `resolve_shot` directly). **Open for the grill:** whether the Tag is
dropped, re-targeted or still fired as a miss when sight is lost; which other roles it hits; the
effect on the Medic's Tag rate (13.2 a round, real 9.9) and on CAL-05.

### CAL-05 · The Medic is tagged at twice the real rate in the opening (owner, 2026-11-11)

From CAL-04 (its section in `PLAN-completed.md` holds the numbers). The Medic loses ~12 of its 20 lives by minute 5
(Tag rate 1.9-2.07 per alive minute, real 1.05), and no CAL-04 lever moved it; M s9 ~41 against
real 62. 42% of Medic Downs land in the Reset window. Re-measure after MECH-23 first; then
**open for the grill:** the Downed option for supports (leave the attacker's sight), whether the
Medic's Defense cells are in enemy sight lines at the opening, and nukes (20% of sim Medic losses
against 38% real). MECH-26's grill (2026-11-15): sim Tag streaks run 2.4x real (1.42 per Medic-round
against 0.59), driven by the Medic's Tag rate; at a Tag the Medic is mostly mid-Resupply in the open
(seen at 79% of its Tags against 7% of random ticks). Do MECH-30 first. MECH-26's prototype 4b:
Medics that did not start a base run before minute 9 have s9 42.9% (those that did 52.8%; the
null 53.9%); one suspect is a lone Ammo run leaving the Medic.

LFS-01 (Tune the numbers so imported players reproduce their LFstats results) is **[DONE]**; see `PLAN-completed.md`.

LFS-02 (Suggest app changes from Kodama's "How to Improve in SM5" talk) is **[DONE]**; see `PLAN-completed.md`.

---

## SM5 talk follow-ups

Accepted LFS-02 suggestions, in priority order. Each row and its code facts are in
`docs/proposals/lfs-02-sm5-talk.md`. Every entry that changes the sim changes seeded outcomes:
it folds into the **CAL-01** re-baseline, and LFS-01's `lfstats_calibrate` harness is re-run
after it.

SM5-01 (`_stress_fail` rewards weak supports) is **[DONE]**; see `PLAN-completed.md`.

SM5-02 (Downed players can still fire) is **[DONE]**; see `PLAN-completed.md`.

### SM5-03 · Resource-aware aggression (resource_awareness)

resource_awareness has no effect: `_observe_lives` (`simulation/round_loop.py`) writes the
enemy's lives into memory and nothing reads them back. Two parts:
- **(a) Own resources.** Replace the flat 30% lives/shots retreat rule (`_apply_seek_ally`,
  the `pathfinding.py` medic/ammo goals) with the talk's bands: about 9-13 lives is safe and
  6-7 means head home, adjusted for the nukes the enemy Commander is likely holding.
  resource_awareness sets how reliably a player follows the bands.
- **(b) Enemy resources.** Read the remembered enemy lives back, so a player prefers
  low-lives targets and finishes Eliminations.

**Open questions:** the exact bands per role; what "home" is (medic, own base); how the
likely-nukes estimate is made. Reads memory, so it composes with MECH-13. The importer writes
resource_awareness = 50 for everyone until the TDF route exists.

SM5-04 (Missile dodge from flexibility) is **[DONE]**; see `PLAN-completed.md`.

### SM5-05 · Losing-state modifier (adaptability)

adaptability is never read. While the score broadcast says a player's team is behind, low
adaptability costs hit chance and decision sharpness; high adaptability holds steady. Matches
the importer's formula (MVP in losses). **Open questions:** the size of the penalty, and
whether the deficit's size scales it.

### SM5-06 · Control-zone positioning (positioning)

`positioning` sets how sharply a player draws a goal (MOVE-06), and MECH-07 defines Control cells
and the Control value rule. What is left is how far forward to play, set from a player's own shots
and lives. **Open question:** how "how far forward" shares work with SM5-03(a). Once zones are defined, the three zone synergies (rejected for
LFS-02) are candidate modifiers here.

### SM5-07 · Nuke call-outs and reaction delay (communication)

Today every enemy learns the Commander's cell the tick a nuke starts (`round_loop.py`), whatever
anyone's communication, and the reaction roll `(ga + pa) / 200` has no delay. In the talk an
announced nuke removes teammates' 1-3 s reaction delay. Unseen nukes start with a reaction
delay of 2-6 ticks; a teammate who sees the Commander and passes the communication roll makes a
**Call-out**, which removes it. The fuse is 8-14 ticks, so the delay decides whether a
cancel is possible.

### SM5-08 · Sprint vs jog

**Prio: Low.** No pace choice exists: cells per tick come only from speed
(`sim_helpers/pathfinding.py`). Add one per goal: a sprint moves full speed with a lower chance
of a memory update; a jog moves about 60% speed with full awareness. decision_making or
game_awareness picks the pace. **Open questions:** which stat picks; whether stamina limits
sprinting (MECH-11 also spends stamina).

### SM5-09 · Weight `overall_rating` by skill area

`overall_rating` is a plain mean of all 19 stats (`teams/models.py`, plus the DB versions in
`teams/services.py` and `matches/league_screen_services.py`). Weight it by the talk's six
areas: game sense largest, mechanical skill about 5%. It changes salary, seeding, draws and
development, not the sim. **Open question:** the other areas' shares, which
`docs/lfstats-import.md` does not record.

---

## Parked — deferred Tournament work

Deprioritised to the end of the plan (maintainer decision, 2026-06-04). The
shared player-pool foundation this builds on — Random Draw (LG-02x-1) — is
shipped; this is the last remaining LG-02 Part-1 slice, intentionally pushed
below all other planned work.

- **LG-02x-2 · [NOT STARTED] Duos / Trios (+ `TournamentSubGroup`) — needs its own
  grill.** The second player-pool slice, deferred from LG-02x-1. **Duos / Trios** —
  players register as **pairs / triples** placed on 6v6 teams alongside other groups,
  with sub-group performance tracked **independently** of the full-team result via a
  new **`TournamentSubGroup` model** (links players as partners within a specific
  tournament) + **per-subgroup stat aggregation**. *Why deferred:* LG-02x-1 shipped the
  single-Player pool (intake + tier-balanced draw + per-Round roles) as the foundation;
  Duos / Trios add a fundamentally different unit — a *bonded sub-group* that must be
  kept together by the draw and have its own stat rollup — which the LG-02x-1
  `TournamentPlayerEntry` (one row per *individual* Player) does not model. Grill the
  sub-group registration + group-aware draw + per-subgroup-stats domain before building;
  it composes the LG-02x-1 draw model rather than replacing it.
- **LG-02 Part2c · [DEFERRED] Mid-season `random_draw` re-draw — own slice.** The only
  remaining Part2c follow-up (the rest of LG-02 is in `PLAN-completed.md`). A pre-selected
  per-League option to **randomize the mid-season tournaments per season**: the
  non-season-ending `tournament` phases that sit before the main `round_robin` + the
  end-of-year tournament are re-drawn (format / seeding) each cycle by `next_season`
  instead of carried forward verbatim. Selected beforehand as a League-level toggle.

---

---

## Phase 5.6 probability features

### PR-01 · Pre-match win probability forecast

`/matches/forecast/?red=<id>&blue=<id>` — triggers 100-sim batch (requires SIM-02 and STAT-02). 
Shows win% per team, projected score range (10th–90th percentile), projected avg survivors, per-player risk flags.

### PR-02 · Roster composition comparison

Two side-by-side roster selectors vs same opponent, each running 100 sims. Side-by-side win%, avg score, avg survivors.
Recommended scenario highlighted with rationale.

### PR-03 · What-if scenario editor

Fork a real `GameRound`, change one variable (swap role, adjust stat, change player), 
re-simulate, show diff vs original. Forked scenario is temporary, not a permanent Match record.

---

---

## Sequencing Summary

Updated 2026-11-03. Phases 0–2, 5, 5.5, 6, 7 and 8 are complete, as are the Found Issues at the
top of this file. Everything below the scheduled list is an unscheduled backlog.

**Done — Phase 8 (Angular Frontend Migration).** The API half (ANG-01..ANG-04), the look (ANG-04b,
ADR-0043), the client layer (ANG-05), every screen (ANG-06), the Docker front door (ANG-07), the
template removal (ANG-08: the SPA is served at /, ADR-0047) and Django serving the SPA in every
deploy (ANG-10, ADR-0049). Phase 3.5 (LFS-01, LFS-02) followed it.

**Current — the Playback-map and behaviour tasks from the CAL-02 review (2026-11-08), then
MECH-19, then the SM5 talk follow-ups** (from LFS-02's proposal), in order (CAL-02 itself
shipped 2026-11-08; CAL-03 shipped 2026-11-11):

```
MOVE-10         A Downed player in view keeps moving
MECH-18         Re-engage a known enemy the tick it comes back into sight
MECH-09         Reset re-tag action/goal (refreshed with the 2026-11-08 review)
MECH-19         Control Mode by goal and map context, not by resources
SM5-03..SM5-09  SM5 talk follow-ups (from LFS-02)
```

The five after CAL-02 came out of the owner's review of a CAL-02 round on the Playback map
(2026-11-08). The two map tasks go first because every later behaviour task is judged on that
map; the order of the three behaviour tasks is the owner's to change.

**Alongside: replays of `fps_sm5` games (owner, 2026-12-20).** IMPORT-01 to IMPORT-04 have
shipped; the owner's follow-ups (share link, account linking, host upload) and the runthrough's
IMPORT-05 to IMPORT-11 are listed after IMPORT-04.

**Later — Phase 3.6 Learned player AI:** AI-01..AI-06; MECH-07, which they build on, has shipped.

**Backlog — unscheduled, no fixed order.** Each item needs its own grill before it is picked up.
Mechanics items can run in parallel with Phase 8, because they don't touch the frontend. Analytics
items that add pages (RV-04, RES-05, HX-02) should wait for ANG-06, so they are built once, in
Angular.

- **Phase 3 — Simulation Mechanics:** MECH-08, MECH-11..MECH-15, MOVE-05, SIM-13, SIM-14,
  CAL-01 (MECH-09, MOVE-10 and MECH-18 are scheduled above).
- **Phase 4 — Analytics:** RV-04, RES-05, HX-02, HX-03.
- **Other:** LG-06, LG-07b, SIM-04, STAT-03, STAT-PROXY-01.
- **Phase 5.6 — Probability features:** PR-01, PR-02, PR-03.

**Parked, below everything:** GEN-02 (compute tiers), LG-02x-2 (Duos / Trios) and the LG-02
mid-season `random_draw` re-draw. See also
**Deferred Items** below.

---

## Deferred Items

The following were explicitly scoped out and should not be implemented until re-evaluated:

- **Mirrored/reflective walls** (MAP-07) — shot-bouncing mechanic; deferred from Phase 1
- **Per-stat-per-role weight tuning** (STAT-02 follow-up) — granular multipliers per stat per role;
  deferred until baseline simulation data exists to inform the values
- **Google/OAuth social login** (UX-01) — deferred from Phase 6; email/password only for now
- **Map pickers offer maps with no sight lines** (IMPORT-02 decision 6): `simulation_ready` and
  `_maps_with_confirmed_config` check the confirmed config and both bases only, so a loaded `fps_sm5`
  map is offered and simulating on it stops with "no sight lines computed". Same for any such map
- **DESK-05 · Sign the Desktop build with Azure Trusted Signing** (deferred by the owner,
  2026-11-02: not paying for Azure Trusted Signing for now). Split from DESK-04 (decision 2). Sign
  the `.exe` in CI with Azure Trusted Signing so SmartScreen reputation builds on the publisher, not
  on each zip. Needs the owner's Azure subscription and identity validation first; check prices and
  eligibility then (ADR-0048 Distribution)
- **Editor saves drop blocked edges** (BUG-SL-01 grill, 2026-11-02) — a zone-config PUT that sends
  `zones` (every SPA editor save) stores `blocked_edges: {}`, so sight lines computed afterwards
  ignore the image's sub-cell wall edges, while an auto-detected save keeps them. Keeping the
  detected edges on an edited save would change sight lines on every edited map
- **Last blocked edge before the target is ignored** (BUG-SL-01 grill, 2026-11-02) — `_has_los`
  returns `True` on reaching the target cell before checking the edge it just crossed, so a blocked
  edge next to the target never blocks: on a 5x3 floor with `1,1,e` blocked, (1,0) sees (1,2) but
  not (1,3). Fixing it changes sight lines, Rankings and Heavy strong spots on every map with
  non-empty blocked edges; pair it with *Editor saves drop blocked edges* above
- **Map upload size limit** (ANG-10, 2026-11-01) — nginx capped request bodies at 20 MB; with
  Django serving every deploy directly, gunicorn and Django set no cap on file uploads. A size check
  in the map upload form is the fix
- **Revoke refresh tokens on password change** (ANG-03) — a password change keeps the Account's
  outstanding refresh tokens valid until they expire (7 days). Blacklisting every `OutstandingToken`
  for the Account on change is the fix; access tokens already expire within 15 minutes
- **Play All 500 without Redis** (found in the ANG-06-13b browser check, 2026-10-28) — with no Redis,
  `POST tournaments/<id>/play-all/` (and the HTML play-all) returns an unhandled 500: `apply_async`
  raises redis `ConnectionError` from the result backend, and `enqueue_play_all` catches only kombu's
  `OperationalError`, so the claim is never released and the 503 `broker_unavailable` never shows.
  Catch the backend's connection error too (and check the batch / Season enqueues for the same gap)
- **Custom domain** — deferred until the project grows; fly.dev subdomain is sufficient for now
- **Serve the Angular SPA on Fly.io** (ANG-07 follow-up, ADR-0046) — ANG-07's nginx front door runs
  only in the two compose stacks. Fly runs one image per machine, so a sidecar doesn't map onto it;
  Fly stays Django-only until a task puts nginx and gunicorn in one image (or a second Fly app)
- **Goal-recompute throttling** (MOVE-04) — behavioural perf lever (staler goals every *N* ticks);
  out of MOVE-02 scope, opened only if the MOVE-02 path cache alone is insufficient for the
  map-mode perf target
- **Per-fixture map override** (CONF-06 follow-up) — the "with a per-fixture override option" half
  of the original CONF-06 sentence, cut from the shipped slice: a `ScheduleFixture` is a plain
  dataclass regenerated on demand by `generate_schedule`, not a persisted row, so there is nothing
  to hang an override column on. Reopening it needs its own model keyed on synthetic fixture
  identity (Season + matchday + round number + both team ids — the `random_per_round` seed tuple)
  plus an authoring surface to set and clear it; deferred until a concrete need for pinning a
  one-off arena to a single fixture appears
- **Password reset / account recovery** (UX-01 follow-up) — the four `password_reset*` views, URLs
  and templates are deliberately **not** defined, not routed and not linked; they need a mail
  provider the deploy does not have, so they are deferred alongside OAuth. Only login / logout /
  register / password-change shipped. Recovery today is the operator command
  `python laserforce_simulator/manage.py changepassword <email>`
- **League membership, invitations and joining** (UX-01, struck from the original UX-01 wording) —
  the "invite-only / send invitations to specific users" half. UX-01 ships **only** the dormant
  `League.visibility` column (`closed` / `open`, default `closed`) plus one create-League control;
  **nothing reads it**. Reopening it needs a membership model (Account × League with a role), an
  invitation model with an accept/decline surface, a join path for `open` Leagues, and a real read
  of `visibility` in the permission seam — at which point the **Unmanaged-row** rule (NULL = open to
  every Account) must be tightened too. See
  [ADR-0038](docs/adr/0038-accounts-and-uniform-manager-ownership.md)
- **Cross-Account sharing** (UX-01, struck from the original UX-01 wording) — the "read-only access
  to others" half. UX-01 refuses cross-Account access outright (**404, never 403**); a genuine
  sharing feature needs an explicit *viewable by others* marker on the Ownership root plus a
  read-vs-write split in `accounts.permissions.is_owned_by`, which today is a single boolean gate
  covering both. Deferred on the maintainer's call: content is private until an explicit sharing
  feature exists
- **Per-`ArenaMap` `is_public` ownership** (UX-01 follow-up) — `ArenaMap` and the six map-config
  models were deliberately left **outside** the ownership axis (no `manager`, no filtering on any
  `/maps/` route) because `is_default`, `Season.map_mode`, the CONF-06 **Map pools** and
  `rotate_by_matchday` all reference maps across League boundaries, so a privately-owned map would
  silently break another Manager's rotation. A per-map `is_public` flag is the correct end state and
  needs the cross-League referencing rules settled first (what happens to a running rotation when a
  referenced map goes private)
- **Ownership-filtered head-to-head / career / benchmark corpora** (ANG-01b follow-up) — the HX-03 /
  HX-04 round sets (`_h2h_matches_qs`, `_h2h_rounds_qs`, `_player_h2h_rounds_qs`) and the HX-01 career
  round set are **not ownership-filtered** (the HX-02 benchmark population was scoped by UXP-14), in HTML or the API: a
  foreign Account's Match between two Unmanaged Teams can appear in `detail_list` (scores plus round
  ids, which then 404). Fixing it means passing `user` into the `matches.services` /
  `teams.services` builders and filtering by `owned_match_q` / `owned_game_round_q`; it changes HTML
  output, so it was held back to keep ANG-01b's byte-identical guarantee
- **HTML batch save trusts session team ids** (ANG-01b follow-up) — the HTML `save_batch_games` reads
  the team ids the status poll wrote into the session from its query params, with no ownership check.
  The API save is unaffected (teams in the body, resolved by `resolve_batch_teams`); the HTML path
  could reuse `resolve_batch_teams` the same way
- **Map zone-config shape / bounds checks** (ANG-01c follow-up) — `ZoneConfigForm` has no
  cross-field check that `elevation` matches the `zones` grid shape, and no Form or service checks
  spawn cells, Heavy strong-spot cells or base-sight cells against the grid bounds (an out-of-grid
  pair is stored as-is; `compute_single_cell` already returns `[]` off-grid). Fix with a grid-aware
  `clean()` once the zone grid is resolvable inside the Form
- **Strict `wall_meta` may reject a legacy re-save** (ANG-01c follow-up) — `ZoneConfigForm` accepts
  only `facing` / `height` keys per wall cell, so a stored legacy config carrying any other key fails
  to re-save from the editor (400) until the wall is repainted. Low risk (the editor only writes those
  two keys); relax to ignore-unknown-keys if one ever surfaces
- **No fired check on new-team candidates / reassign** (ANG-01d-1 follow-up) — neither the HTML
  `new_team_picker` / `reassign_team` nor the API `new-team-candidates` / `reassign-team` checks that
  the Manager was actually fired, so a career Manager in good standing can switch teams between
  Seasons. Kept for HTML parity; gate both on the latest `OwnerEvaluation.verdict == "fired"` if it
  matters
- **League team schedule accepts any owned Team** (ANG-01d-1 follow-up) — HTML `team_schedule` and
  `GET /api/leagues/<pk>/teams/<team_id>/schedule/` resolve any Team the requester owns, enrolled in
  the displayed Season or not (an un-enrolled Team gets an empty schedule). Kept for parity; add an
  enrolment check if a 404 is preferred
- **History API does not pin the in-progress Season** (ANG-01d-1 follow-up) — the HTML League
  history repeats the in-progress row at the top of every page; the API lists it once (first item of
  page 1). Deliberate; revisit only if the Angular history screen needs the pinned row
- **`LeagueSerializer.active_season` is one query per League** (ANG-01d-1 follow-up) — acceptable at
  page size 20; prefetch non-completed Seasons if the League list grows
- **A never-consumed Tournament play run stays stuck** (ANG-01f-6 follow-up) — a sandbox
  Tournament's run guard releases `active_play_job_id` only when `AsyncResult` reports `SUCCESS`,
  `FAILURE` or `REVOKED` ([ADR-0040](docs/adr/0040-single-active-play-run-per-season.md),
  Tournaments). A Play All message that no worker ever consumes reads `PENDING` forever, so that
  bracket's play-next and play-all stay a 409 `play_in_progress`. The fix is a Tournament Cancel
  (the Season `request_play_cancel` pattern: set a cancel flag and release a `PENDING` run with an
  update filtered on its id)

---

## Phase 4 — Highlight Surfacing & Chart Overlays (added 2026-05-21, post-RV-02)

Frontend-only follow-ons that reuse data already persisted/logged by earlier work — no new
simulation, no migration. Both build on the existing `game_round_events.html` infrastructure
(M-1 JSON windowing, the SIM-05 playback engine, and the RES-02 `_overlay_plugin` Chart.js v4
vertical-overlay pattern).

### RV-04 · Highlight overlay on the playback timeline + chart toggle

Surface the RV-02 **Highlight** list (`GameRound.highlights_json`) in two more places beyond the
Highlights tab:

- **Playback timeline (SIM-05):** mark each Highlight at its tick on the playback scrubber / event
  timeline (a coloured pip per `kind`, reusing the `OVERLAY_KIND_STYLE` palette extended for the
  RV-02 kinds — `nuke_detonation`, `nuke_cancelled`, `medic_reset`, `first_elimination`,
  `team_elimination`, `scoring_burst`). Clicking a pip jumps playback to that tick;
  the currently-playing Highlight is indicated. No new backend — `highlights_json` is passed to the
  page via `json_script` alongside `events_data`.
- **Chart toggle:** an optional overlay on the four event-page charts (`chart-shots`, `chart-lives`,
  `chart-points`, `chart-sp`) drawing one vertical line per Highlight, coloured by `kind`, label =
  kind + player/team — using the **existing** RES-02 `_overlay_plugin` registration path (inline
  `plugins:` array, `drawOverlays` mutating the closure-captured overlay list). A "Highlights" toggle
  in the chart filter UI mirrors the existing elimination/special/nuke overlay toggles exactly.

**Scope:** read-only/derived; no model change, no migration, no simulator change. Depends on RV-02
(`highlights_json`). **Acceptance:** every Highlight in `highlights_json` appears as a timeline pip
and (when toggled) a chart overlay line at the correct tick; toggling Highlights off restores the
prior chart appearance; clicking a timeline pip scrubs playback to that Highlight.

### RES-05 · Medic-hits overlay on the event-page charts

Add **medic hits** as a toggleable overlay on the four event-page charts, reusing the RES-02
`_overlay_plugin` pattern. The exact definition of "medic hit" is to be pinned during the grill
(candidates: every `tag` row whose **target** is a **Medic**; the **medic-under-fire alert** moments
— a Medic tagged 2× within `MEDIC_ALERT_WINDOW_TICKS`; or hits *landed by* a Medic) — the data is
already in the event log (`tag` rows carry actor/target roles in `metadata`), so this is a
client-side scan + overlay with no backend change. A "Medic hits" toggle joins the existing chart
filter toggles.

**Scope:** frontend-only; no model change, no migration, no simulator change. Depends on RES-02
(chart + overlay-plugin infrastructure). **Acceptance:** toggling "Medic hits" marks each qualifying
event on the charts at the correct tick and toggling it off restores the prior appearance; the
definition chosen in the grill is documented in GLOSSARY.md if it introduces new domain language.

---

## Phase 3 — Simulation Mechanics Backlog (added 2026-05-21)

Mechanics and decision-making items captured from working notes. These extend the MECH / MOVE
families and the role-aware goal selection work (MAP-05). None are scheduled yet — each carries an
open question or design dependency that must be resolved before implementation. Items are ordered
roughly by readiness.

### MOVE-10 · A Downed player in view keeps moving (owner, 2026-11-08)

From the owner's review of a CAL-02 round: "a decent portion of the time the downed player just
sits there after getting tagged; they should be moving nearly all the time if they are in view of
an opponent that is active while they are deactivated." Today MOVE-08's Downed option is rolled
once at the Down and kept until Active: **Stay hidden** sits on the Down cell for the whole Down
(the 50% hide miss is its only protection), **Shuffle to cover** moves at most 5 ft once, and only
**Make a trail** keeps moving (10 ft out and back). The MECH-10 probe found Downed players move in
about 5% of their Downed ticks. Rule to build: while a Downed player is Taggable (from 8 ticks
after the Down) and an Active enemy it knows of (seen, remembered or the tagger) can see its cell,
it moves every tick, away from that enemy toward the nearest cell no known enemy sees, re-chosen
each tick as enemies move; Stay hidden is allowed only on a cell no known Active enemy can see.
Measure with `round_probe` (share of Downed ticks moved, times tagged in the Reset window, the
MECH-10 Trail length) and the CAL-02 counter (times tagged per role): a moving Downed player is
tagged less in its Reset window and leaves a longer Trail for the Follow rule. Keep the MOVE-08
formula's three options as the choice when no enemy sees the player.

**Ticket to carry (owner, 2026-11-11): #596** pins the 11 `simulate_single_round_detailed` calls in
`test_map.py` that pass no `rng_seed`. Without a seed the round draws its own from OS entropy, so the
tests' `random.seed` never reaches it. Attach #596 as a sub-issue when MOVE-10's spec issue is
created. Run it early: MOVE-10 changes the Downed options, which caused the #595 failure. Since
CAL-03, about 0.65% of seeds let blue Down red within a tick on the open 10×10 floor, and red's Stay
hidden and trail-back-to-spot left the whole team on spawn at tick 40. Re-measure that rate under
the new rule.

### MECH-18 · Re-engage a known enemy the tick it comes back into sight (owner, 2026-11-08)

**From CAL-03 (2026-11-10):** in the sim a defender's planned Shot never lands before its
attacker's: every shot-first Tag is a Reaction or Follow-up. Defenders tag their attacker in the
2 s before the Down, real / sim: Commander 24 / 17%, Heavy 8 / 0%, Scout 18 / 7%, Ammo 19 / 8%,
Medic 20 / 4% (CAL-03's trade measures).

From the same review: "a player will trade, the losing player goes behind a wall, then when they
come back out it still takes several ticks for the players, in each other's sights, who assumedly
knew where each other were, to tag each other." They should be attempting to tag each other at
once, most of the time. Today a Shot needs a `tag_player` roll to come up (the Commander rolls it
on about half its Active ticks, the Scout on a fifth, after the decision-making spread), planning
runs before the Advance (so a player who steps into view is shot at a tick later at the earliest),
and only a Holding player's Overwatch fires the moment an enemy enters its line of sight. Rule to
build: a **sighting**: when an enemy the player remembers (fresh memory, including the cell it was
last tagged from, CAL-02 decision 12) comes into the player's line of sight, or the player comes
into the enemy's, the player attempts a Shot that tick with a probability from `player_awareness`
(so an aware player fires at once and a poor one still dithers), without waiting for the action
roll; the shooter must be Active with a shot and the target Taggable, as for any Shot. Both players
of a trade get the rule, so the one who steps out is shot as it shoots. Measure on the CAL-02
counter: ticks from mutual sight to the first Shot (today several), tags and times tagged per role,
and the shot cadence against the TDF bins; keep the MECH-17 Still / squares numbers.

### MECH-19 · Control Mode by goal and map context, not by resources (owner, 2026-11-08)

MECH-07's Modes switch a Commander or Scout into Control the moment its lives or shots pass half
(`modes.LOW_RESOURCE_SHARE`), and only Attack hunts. On the Test set a Commander spends 86% of its
floor time in Control, a Heavy 67%, a Scout 74% (Ammo and Medic 30%, the rest Defense). The owner:
Control should not hang on a player's resources at all; it should follow the map context and the
player's goal. A Scout whose goal is to assist the Commander and tag the enemy Heavy controls the
area the Heavy wants to be in, tags the Heavy and trades there; a Scout whose goal is the enemy
Medic is not in Control, and when it runs low it goes back to resupply rather than switching Mode.
CAL-02's ladder measured Control at a quarter of resources (+4.5 Heavy Tags, +2 Commander times
tagged a round) and the owner declined it as the wrong lever. **Open for the grill:** the goal
vocabulary (assist the Commander, hunt the Heavy, hunt the Medic, hold an area, resupply), who
assigns a goal and when it changes, what "the area the Heavy wants" is on the map (its Control
cells, its strong spots), and how the Modes' weight nudges and goal rules map onto goals. Measure
time in each Mode and the CAL-02 counter before and after.

### MECH-20 · Capture a base over three tags (owner, 2026-11-09)

From RV-06's grill: a base capture is one `base_capture` event that takes its three shots at once
(`combat.py`, `capture_base`), so the replay can only show the capture moment. In the arena a base
falls on its third tag, and a missile takes it outright. The capture should take three base tags on
separate ticks (each one an event the replay can draw), with the third tag (or a missile, if
missiles on bases come in) capturing it. **Open for the grill:** whether a base hit is a tag roll
like a player hit or always lands, whether the three tags must come from one player and within a
window (or count across the team), what happens to a partial capture when the player is Downed or
leaves sight, whether missiles on bases come in with this task, the new event's name and
metadata, and the Tag counts this changes for CAL-03's numbers. RV-06's radial lasers then fire on
the third tag.

### RV-09 · Playback map: each player's goal and attempted action as a colored dot (owner, 2026-11-10)

From CAL-03's review of the stack game: debugging why players move where they do needs their
intent on the map. Above the playback map, a legend maps colored dots to objectives (e.g.
Resupply visit, seek a support, Defense cell, Attack cell, hide, chase, call-out); every player
icon carries a dot for its current goal or attempted action, so the viewer can see why it made a
decision. **Open for the grill:** whether goal source and chosen action are persisted per tick
today (if not, the event or column that carries them, and its size on a 1800-tick round), whether
the dot shows the goal, the action roll or both, the legend's categories, and whether it is a
toggle.

### MECH-22 · An enemy in sight for several ticks is tagged quickly (owner, 2026-11-10)

From CAL-03's review: players sit in each other's sight without tagging. In real games that
almost never happens. When an enemy has been in sight for more than one tick, the chance of
choosing to tag it should rise very quickly with each further tick in sight. **Open for the
grill:** the curve (per-tick ramp and cap), whether it counts per enemy or for any enemy, whether
it resets on a Down or loss of sight, which stats scale it, the real measure to calibrate it
against (time from first sight to first shot in the TDF logs), and how it interacts with CAL-03's
idle trade (P2) and MECH-18's re-engage rule.

### MECH-08 · Reset-timing miss penalty

Players currently have no notion of *when* a downed enemy will turn back on, so they cannot mistime a
shot. Add behaviour where a player attempting to tag a reset target can fire **too early** — before
the target reactivates — and waste the shot. The miss should fall out of imperfect timing rather than
the existing hit-chance roll.

**Open question:** which stats drive the timing estimate? Candidates already on the model —
`game_awareness` (already gates the MECH-02 reset filter), `nuke_awareness`/reaction-style stats, and
possibly a new dedicated stat. Resolve which stat(s) feed the early-fire probability before wiring.

### MECH-09 · Reset re-tag action/goal

For reset handling, lean on the existing LOS infrastructure (MAP-03) and the per-tick candidate
filters rather than the abstract zone check. Add an action/goal so a player actively **looks for a
reset opportunity to re-tag a downed enemy** once it reactivates, using `SightLineConfig` for
eligibility and the appropriate target filters. Pairs with MECH-08 (timing) and builds on the MECH-02
`last_tagged_id` reset-target machinery.

**From LFS-02:** stubborn zone control. A player holding a spot keeps resetting the enemy there
about 3 times before leaving, instead of moving on after one Down.

**From the owner's CAL-02 review (2026-11-08):** "players nearly never get a reset then go and tag
a downed player again if they know where they were." The rule to build: a player who Downed an
enemy, or saw one Downed, and remembers the cell, keeps that cell in its sights (or moves to a cell
that sees it) and tags the player again the tick it is Taggable (8 ticks after the Down), unless
the Follow rule bars it (a Chaser cannot tag the player it chased) or the enemy has moved out of
sight; MECH-02's `last_tagged_id` lock only stops a shot at a target that is not yet Taggable, so
it does not stand in the way. The lives budget of CAL-02 (the arena's 3-hit roles take 26 and 20
Downs a game against the sim's 13 and 13) says this is where the missing Downs are; measure on the
CAL-02 counter (Downs given and taken per role, times tagged in the Reset window) and with
`round_probe`. Pairs with MOVE-10, which makes the Downed player move away: the two together are
the chase the arena's logs show (76% of a 1-hit player's three-tag Downs go unanswered).

MECH-10 (Follow rule — a Chaser cannot tag the player they chased) is **[DONE]**; see `PLAN-completed.md`.

### MECH-11 · Crouch mechanic + stamina cost

Add a **crouching** mechanic that makes a player un-hittable over a **half wall** (the low-wall type
from MAP-07). To prevent continuous abuse, crouching **drains stamina** — either disallowing
sustained crouch outright, or applying a **movement penalty** when stamina is depleted. Touches the
hit-eligibility path (low walls currently block movement but not sight) and the stamina schedule.

**Open question:** which lever — hard stamina gate vs. movement-penalty-on-empty — and whether
stamina here reuses the existing proportional stamina schedule or needs a separate pool.

### MECH-12 · High-ground / half-wall sight-line falloff formula

Rework the high-ground LOS formula (MAP-09) so elevation does **not** grant a clean look at everything
directly below a half wall. Behaviour: a player on elevation should **not** see the cells directly
below a half wall unless **close to the wall**. The farther the elevated player stands from the half
wall, the more of the near sight lines below the wall are removed; farther still removes more. The
falloff should follow a **triangle-type formula** (sight removed grows with distance from the wall).

**Status:** this is a formula rework of the MAP-09 shoot-over / `SightLineConfig` computation, not a
new subsystem. Lands in `compute_sight_lines` / `_has_los` (the `can_shoot_over_wall` path).

### MECH-13 · Per-player information table (imperfect information)

Players currently act on **perfect information**, which is incorrect — each player should decide using
only what they personally know. Add (or fully wire) a **per-player information table** that informs
decision-making, so choices are made against believed/last-known state rather than ground truth.

**Status:** a per-player view already exists via the MECH-06 `player_memory` dict (transient, staleness
thresholds per role). Unclear how much of decision-making actually consults it today — audit current
usage in goal/target selection, then route remaining perfect-information reads through the table.

### MECH-14 · Memory/comms-driven adaptive role behaviour

Now that memory (MECH-06) and communication are implemented, players should **change what they do**
based on new information they receive, rather than following static role scripts. Concrete behaviours
to encode:

- **Ammo** can resupply the Heavy for free when the Commander is down.
- **Down call-outs with a location** (from LFS-02): "commander down at big box" sends teammates
  to finish the downed enemy. Memory entries already carry `downed` / `reset_window` status;
  nothing reads it yet.
- **Shared shots and lives** (from LFS-02): a teammate's call of their own shots and lives
  changes how the others play (cover a low-lives ally, send the ammo).

These are conditional goal/action overrides keyed off teammate-status memory; they extend the MECH-06
broadcast/memory hooks and feed into the role goal selection (MAP-05 / MECH-07).

### MECH-15 · Persisted start-of-game (tick-0) state event

**Prio: Medium (found 2026-06-25).** The event log has no authoritative opening
frame — it begins at the first action, so the replay/playback surfaces cannot show
where players actually started or their initial resources. Add a **persisted tick-0
`GameEvent`** (a new `event_type`, e.g. `game_start`, added to `EVENT_TYPES` via
migration — the RV-02 `0027 AlterField` precedent) recording, for every player, their
**spawn cell** and **initial resources** (lives / shots / special / missiles). Emitted
via the `EventLog` / `flush_to_db` path so it lands on every save path. Gives
round-playback and the LG-01i live-watch an authoritative opening state instead of
reconstructing it. **Locked (grilled 2026-06-25):** persisted event, **not** a
playback-only derivation. Pairs with the replay system but is logged for *all* rounds.

MECH-16 (Missile spent twice on a hit) is **[DONE]**; see `PLAN-completed.md`.

### MOVE-05 · Enforce cell occupancy (no two players end a tick on the same cell)

**Prio: Medium (found 2026-06-25).** Players sometimes **end a tick on the same cell
as another player**, which should be impossible. Enforce single-occupancy at the
**destination** cell in the movement path (`BatchSimulator._move_player_in_memory` /
`astar_advance_cached`, `sim_helpers/pathfinding.py`): a player may not finish an
Advance on a cell already occupied by another player — claim/skip the occupied target
and resolve to the nearest free cell along the committed route. **Open questions for
its own grill:** hard block vs allow transient mid-Advance pass-through but forbid
end-of-tick co-occupancy; whether occupancy is enemy-only or also same-team; tie-break
when two players target the same free cell the same tick. Consumes/perturbs movement
resolution → folds into the `CAL-01` re-baseline.

MOVE-08 (Downed players move off) is **[DONE]**; see `PLAN-completed.md`.

MOVE-06 (Goal-location noise to reduce balling-up) is **[DONE]**; see `PLAN-completed.md`.

MOVE-07 (Varied pathing + action-choice sweep) is **[DONE]**; see `PLAN-completed.md`.

### SIM-13 · Tick-native cooldowns on `PlayerRoundState`, plus a literal check

**Prio: Medium (found 2026-11-04, SM5-02 retro).** `PlayerRoundState.is_active_at` /
`is_taggable_at` (`matches/models.py` ~L580-607) still use the seconds-era `< 8` / `< 4`, and
their docstring says only `ResourceBasedSimulator` reaches them, but `BatchSimulator` is the
sole engine. The weight tests pass `PlayerRoundState` rows straight to the role functions, so
`test_weights.py`'s Downed tests run on 8 / 4 rather than the engine's `RESPAWN_TICKS` (16) /
`NOT_TARGETABLE_TICKS` (8). Use the tick constants (or delete the methods if nothing but tests
reaches them) and fix the docstring. SM5-02 found the same seconds-era bug in the resupply
queue (`<= 7`) by hand. Then add `scripts/check_tick_literals.py` beside
`check_sqlite_json_lookups.py`: it fails on `last_downed_time` compared with a bare number
literal. Wire it into `/verify` and CI's lint step. It goes red on `models.py` until the fix lands,
so land both in one PR.

### SIM-14 · De-flake `test_strong_team_winpct_not_diluted_by_alternation`

**Prio: Medium (SIM-12 / RV-05 retro, 2026-10-22; again in the SM5-02 retro).** The test in
`test_batch_sim.py` asserts one master seed's batch. Its threshold or seed was hand-tuned in
SIM-12 (58% -> 55%, seed 7777 -> 2) and again in SM5-02 (seed 2 -> 3); both times six seeds
showed seed noise (43-63%, then a mean of 57.9%). Every engine change can trip it. Either
assert the mean across several seeds against the 55% floor, or move it behind a `calibration`
pytest marker run in a non-blocking CI job.

### CAL-01 · Score Calibration re-baseline

**Check the Down rate here (MECH-07, 2026-11-05).** On `origin/main`, 6 seeded Syracuse rounds, the
share of ticks a player is not Active: Scout 64.4%, Heavy 62.8%, Commander 55.6%, Ammo 52.7%,
Medic 34.2%. That limits how far Modes can move players, so it is worth settling before Mode tuning.

**Compare shots and time not Active with LFStats (owner, MECH-17, 2026-11-05).** Sim numbers are
planned Shots on seeded Syracuse rounds with default stats, partway through MECH-17, so re-measure them.
Real numbers are LFStats SM5, last 365 days, players with 10+ games at the position. Real shots fired is
estimated as average shots hit / average accuracy, as LFStats has no shots-fired average.

| Role | Real shots fired | Sim planned Shots | Real not Active | Sim not Active |
|---|---|---|---|---|
| Commander | about 83 | 93.3 | 50% | 55.8% |
| Heavy | about 62 | 84.9 | 46% | 59.4% |
| Scout | about 71 | 87.7 | 51% | 65.3% |
| Ammo | about 93 | 33.0 | 39% | 61.1% |
| Medic | about 69 | 7.1 | 25% | 60.8% |

The biggest gaps are support shots (Ammo about a third of real, Medic about a tenth) and time not Active.
Check first that a planned Shot means a shot fired, and that the two not-Active definitions match: LFStats
uptime may leave out time after Elimination, and the sim's number includes it.

On the finished MECH-17 code (seeds 1-12): planned Shots Commander 99.5, Heavy 107.5, Scout 69.6, Ammo 48.2,
Medic 5.2; not Active 45.0%, 58.0%, 65.3%, 63.9%, 81.9%, in that order. Also check:

- **Eliminations.** Sim over 24 rounds, real in brackets: Commander 21% (32%), Heavy 46% (39%), Scout 56% (42%),
  Ammo 81% (43%), Medic 100% (72%). No hide rule tried brought Medics much below 100% without giving up
  the Still target.
- **Scout tags.** Hold baselines left a Scout's `only_move` above `tag_player`, so `only_move` takes the
  decision-making boost. Setting it back to 50 gave 81 planned Shots, with Heavy Still at 41%.
- **Misses from MECH-17:** Commander Still 23.1 (target 20), Commander squares 23.3 (target 21), Scout tags 69.6
  on seeds 1-12 and 71.5 on seeds 1-24 (floor 70).

**Prio: Medium (found 2026-06-25).** Rebase the map-model average scores toward the
documented **Score Calibration Targets** (Commander 9,952 / Heavy 6,482 / Scout
5,102 / Ammo 3,242 / Medic 2,282 — `docs/agents/matches/simulation-engine.md`). This is the long-pending
post-MOVE-01 re-baseline and **absorbs** the seeded-outcome deltas from MOVE-05 /
MOVE-06 (and SIM-12) in a single pass — do **not** create separate re-baseline
obligations for those. **Locked (grilled 2026-06-25):** **tune** the existing action
weights / hit-chance / movement constants to converge on the targets; keep the 19-stat
model + role MVP/weight formulas as-is for now. The **deeper rework** the user wants
scheduled later — revisiting action selection, movement selection, and goal selection
themselves — shipped for goals and movement in `MECH-07`, and for actions in `MECH-17`.

MECH-07 (Role-aware action / movement / goal-selection rework) is **[DONE]**; see `PLAN-completed.md`.

MECH-17 (Action-choice sweep) is **[DONE]**; see `PLAN-completed.md`.

---

## Phase 3.6 — Learned player AI (added 2026-11-04)

Long-term goal (owner, 2026-11-04): teach an AI / neural net to play the sim with a genetic
algorithm. Sequenced after MECH-10, MOVE-06/07 and MECH-07. Each task needs its own grill.

### AI-01 · Close the rule loopholes a learner would exploit

A learner exploits every bug. Prerequisites: MECH-10 (follow rule), MECH-16 (missile spent
twice), MOVE-05 (cell occupancy) and MECH-13 (imperfect information; without it the policy
learns from ground truth no real player has). This task is the audit that they are done and
that nothing else hands out free points.

### AI-02 · Player controller seam

Separate decision-making from the engine: an observation (own resources, memory of enemies,
teammates' states, candidate cells with features) and a decision (Mode, candidate-cell scores,
optionally action weights). The scripted role logic becomes one controller; A* keeps doing
the movement. Deterministic for a given seed, so Replay and serial == parallel still hold.

### AI-03 · Headless throughput budget

Time a headless round and size the training budget (e.g. 50 policies x 20 games = 1,000 rounds
per generation; SIM-14 shows seed noise needs many games per fitness). Reuse
`parallel_worker.py`.

### AI-04 · Evolve the scripted policy's parameters

A GA or CMA-ES over the ~20-50 numeric parameters of the scripted Mode policy. Cheap,
interpretable, and it proves the training loop end to end.

### AI-05 · Neuroevolution of a small network

Evolve a small MLP (fixed-topology weights with CMA-ES / evolution strategies, or NEAT) behind
the AI-02 seam. Self-play against a hall of fame of past champions plus scripted bots, across
several maps and seeds; one policy per role or role as an input.

**Open for the grill:** the fitness goal. A strong AI (win rate, score) and a realistic AI
(matching LFstats per-role distributions) pull apart; a pure win-rate learner will not play
like real players.

### AI-06 · Ship the trained controller

Store weights as a file, run inference in plain numpy (keeps the Desktop build free of
PyTorch), offer it as a per-player or per-team controller option, and record the design in an
ADR.

---

---

## Phase 4 — Individual Performance & PDF Graphs (added 2026-05-22)

Three analytics/export follow-ons. They reuse data already persisted by earlier work (per-player
`PlayerRoundState`, the `GameEvent` log, and the RES-02 SP / shots / lives / points series) and the
RV-03 ReportLab export. **Decision (locked at planning):** charts are rendered **server-side with
matplotlib** (pure-Python, no browser, deterministic) rather than capturing the client-side Chart.js
canvases or printing the page in headless Chrome — keeps the export self-contained and avoids a
browser dependency ahead of the Angular migration, consistent with RV-03's ReportLab rationale. Both
PDF items below share a single matplotlib-to-ReportLab rendering helper.

**Shared prerequisite:** add `matplotlib` to `requirements.txt`. A new helper module
(`matches/sim_helpers/pdf_charts.py`, pure: data series in → PNG bytes / ReportLab `Image` out, no
ORM, no I/O beyond an in-memory buffer) re-plots each chart series with matplotlib using the
`Agg` (non-interactive) backend so it runs headless on the server. The chart **data** is the same
series the events page builds (per-player SP / shots / lives / points over time, sourced from
`GameEvent` rows — RES-02 contract); the helper does not need Chart.js. Charts won't be pixel-identical
to the on-screen Chart.js versions, but carry the same data.

### HX-02 · Individual performance per round page

A **single-round, single-player** drilldown — distinct from HX-01, which aggregates a player's career
across *all* rounds. New page `/matches/game-round/<id>/player/<pid>/` (URL name e.g.
`round_player_detail`), linked from each player row on the round detail scoreboard
(`game_round_detail.html`) and from the round events page. Surfaces that player's performance **within
this one round**: their `PlayerRoundState` stat line (points, MVP, tags made / times tagged, accuracy
%, final lives, resupplies given, missiles landed, specials used, follow-up / reaction shots, combo
resupplies), their personal `GameEvent` timeline filtered to events where they are actor or target,
and their SP / shots / lives curves over the round (the RES-02 series, filtered to this player). If the
round has a movement heatmap (RES-04 `cell_occupancy_json`), embed this player's per-cell occupancy as
a mini-heatmap.

**Depends on:** existing `PlayerRoundState` + `GameEvent` data (no new persistence); reuses RES-01
accuracy, RES-02 SP series, and optionally RES-04 occupancy. **Scope:** read-only/derived — no model
change, no migration, no simulator change. **Acceptance:** the page renders the correct stat line and
event timeline for the given (round, player); a player who has no `PlayerRoundState` on the round
404s; the per-player charts show only that player's series; the round-detail scoreboard links to it.

### HX-03 · Export individual performance as PDF (extends HX-02)

`GET /matches/game-round/<id>/player/<pid>/export/` — a per-player, single-round PDF stat sheet:
header (player name, role, team, round), the stat line, the personal event timeline, and the player's
SP / shots / lives / points graphs rendered server-side via the **same** `pdf_charts.py` helper used by
RV-05 (one rendering path, reused). "[Simulated]" watermark on simulator-generated rounds, matching
RV-03 / RV-05.

**Depends on:** HX-02 (the page + its data assembly) and the RV-05 shared chart helper. **Scope:**
read-only/derived — no model change, no migration, no simulator change. **Acceptance:** the exported
PDF contains the player's stat line, timeline, and graphs for the one round; an absent
(round, player) pairing 404s; the watermark appears for simulated rounds.

IMPORT-01 (Real-game `.tdf` log parser + import tool) is **[DONE]**; see `PLAN-completed.md`.

IMPORT-02 (Load `fps_sm5` maps as Arena maps) is **[DONE]**; see `PLAN-completed.md`.

IMPORT-03 (Playback of an imported Round's recorded positions) is **[DONE]**; see `PLAN-completed.md`.

IMPORT-04 (Upload a `.tdf` in the app) is **[DONE]**; see `PLAN-completed.md`.

**Follow-ups to IMPORT-04 the owner asked for, each its own task and grill:**

- **Share link:** anyone with the link watches that one game, without signing in. The Round itself
  stays 404 for other Accounts. After IMPORT-03, which owns the Playback screen now.
- **Account linking (UX-03):** link an Account to Discord, Steam or Google (lifts the UX-01 deferral). Needs
  the owner's app registrations.

  Spec: #643

  Grill decisions (owner, 2026-12-23):

  1. A linked provider is **both** an identity attached to the Account **and** a way to sign in
     (owner overrode "attach only"). Round 2 settles how sign-in works.
  2. All three providers (Discord, Google, Steam) ship behind one flow. A provider with no
     credentials configured is hidden.
  3. A custom flow on stdlib `urllib`, not `django-allauth`, recorded as an ADR. Discord and Google
     use the OAuth2 authorization code flow with `state`. Steam uses OpenID 2.0 (`checkid_setup`,
     then a server-side `check_authentication`, SteamID64 taken from `claimed_id`).
  4. A new `accounts.LinkedIdentity` row: `user`, `provider`, `uid`, `display_name`, `linked_at`.
     It is unique on `(provider, uid)` and `(user, provider)`, and it stores no provider tokens.
     New GLOSSARY term: **Linked identity**.
  5. An identity already linked to another Account is refused ("That Discord account is already
     linked to another Account."). Nothing moves. Linking the same identity again is a no-op success.
  6. Unlinking is always allowed, behind a confirm dialog. Switching to a different identity means
     unlink, then link again.
  7. Each flow is bound to the browser that started it: a signed `state` that expires after 10
     minutes, plus a short-lived httpOnly nonce cookie. The callback is login-exempt.
  8. The Desktop App has linking off and shows no providers. The Launch code is unchanged.
  9. Credentials come from env vars `DISCORD_CLIENT_ID` / `DISCORD_CLIENT_SECRET`,
     `GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET` and `STEAM_LINKING` (plus an optional
     `STEAM_WEB_API_KEY` for the persona name). Placeholders go in `.env.selfhost.example` and
     `.env.example`. Tests use fakes. No app registrations exist yet: the docs give the redirect URIs
     to register.
  10. A new **Linked accounts** screen at `/account/links`, reached from the same place as Change
      password.
  11. Out of scope: desktop linking, storing provider tokens, matching a Linked identity to a Player
      or an fps_sm5 `memberId`, and showing other Accounts' links.
  12. Signing in with an identity no Account has linked starts **sign-up through the provider**
      (owner overrode "no sign-up"). The person is prompted to **complete account setup**, which
      asks for a username. Round 3 settles the details.
  13. No automatic match by email. A Google sign-in whose email matches an Account still needs that
      Account to have linked Google itself.
  14. Provider sign-in finishes like the Launch code. The callback calls `set_refresh_cookie` and
      sends a `302` to `/`, and the SPA signs in through its usual refresh. A refusal goes to
      `/login?error=<code>`.
  15. One start endpoint and one callback per provider serve both linking and sign-in, with `purpose`
      in `state`. Routes: `POST /api/accounts/oauth/<provider>/start/`, then
      `GET /api/accounts/oauth/<provider>/callback/`, which is the one URI to register.
      `GET /api/accounts/oauth/providers/` is anonymous. Your own links are managed with
      `GET /api/accounts/links/` and `DELETE /api/accounts/links/<provider>/`. The anonymous routes
      join the login-exemption allowlist.
  16. An Account with `is_active=False` is refused, with the same message as a password sign-in.
  17. Unlinking ends future provider sign-ins only. Refresh tokens already issued live until they
      expire, the same as after a password change.
  18. The login screen shows "Sign in with ..." buttons for configured providers only, and none on
      the Desktop App.
  19. ADR-0052 records the flow. The accounts CLAUDE.md line "deferred with OAuth" is retired, and
      GLOSSARY gains **Linked identity**.
  20. Signing up through a provider stays **invite-only**: account setup asks for an Invite code.
  21. A new `User.username`: optional in the model, unique regardless of case, 3 to 30 characters of
      `[A-Za-z0-9_-]`, and never used to sign in. The header shows it in place of the email when it
      is set. Existing Accounts keep `NULL`. New GLOSSARY term: **Username**.
  22. Password registration (`/register`) asks for a username too. A new **Account** screen at
      `/account` shows Username (editable) and Linked accounts. This replaces decision 10's
      `/account/links`. Change password stays at `/account/password`.
  23. Account setup asks for an email and requires one. It is prefilled from the provider (Google,
      or Discord when verified). An email that already belongs to an Account is refused with "An
      Account with this email already exists. Sign in with it and link <Provider> under Account."
  24. An Account created through a provider has no usable password. Its Account screen offers
      **Set a password** (new and confirm, no old password) in place of Change password.
  25. Unlinking is refused when it would leave no way to sign in, that is no usable password and no
      other Linked identity: "Set a password or link another account before unlinking <Provider>."
  26. Sign-up writes nothing to the database until it completes. A signed, 15-minute httpOnly
      **pending sign-up** cookie carries `provider`, `uid`, `display_name` and `email`, followed by
      a `302` to `/signup/complete`. That screen posts to `POST /api/accounts/oauth/complete/`,
      which creates the Account and its Linked identity in one transaction and sets the refresh
      cookie. A race is caught by the unique `(provider, uid)` and gets decision 5's message.
  27. The complete endpoint binds a `ProviderSignupForm` (username, email, invite) that reuses
      RegisterForm's Invite and email checks (ADR-0039).

  Not touched: ownership (a Linked identity belongs to its own Account and is reached only through
  `request.user`, with no `manager` column), the simulation, and HTML views (this is API and SPA
  only).
- **Host upload and per-player history:** the `fps_sm5` host sends its own log, and each linked player
  sees every game they played in. Needs a player identity in the `.tdf` (`fps_sm5` FPS-081 and
  FPS-091) and changes who may see a Round.

**Follow-ups from the runthrough of merged IMPORT-01..04 (owner, 2026-12-21).** Found by importing
three `fps_sm5` logs (two greybox rounds, one San Marcos game) on a fresh database and walking every
round screen. Upload, Playback, the round page, charts, logs and access all worked; these are the
rough edges, most visible first:

- **IMPORT-05 · Heatmap for imported rounds.** The Movement heatmap says "No map — heatmap
  unavailable." for an imported Round, though Playback draws its arena map and tracks. IMPORT-03 left
  this screen alone on purpose; build the heatmap from the recorded positions on the arena map.
  Spec: #636 (one ticket). Grill (owner, 2026-12-22):
  1. Each recorded position sample (one a tick, after IMPORT-03's clean-up) counts as one tick in
     the World-grid Cell it falls in, the same Cells Playback draws on. Gaps and jumps add nothing.
  2. With no usable map, the heatmap shows Playback's own `map_notice` text in place of "No map —
     heatmap unavailable.". Simulated Rounds keep that text.
  3. The occupancy is computed from the kept file on each request, like Playback's tracks
     (ADR-0051): no column, no migration, no backfill.
  4. Out of scope: the map editor's multi-round heatmap (`/api/maps/<id>/heatmap/`). Imports join it
     later as IMPORT-12.
- **IMPORT-12 · Imported rounds in the map editor's heatmap.** Later, its own feature (owner,
  2026-12-22). The editor's multi-round heatmap sums the stored `cell_occupancy_json` only, so
  imported Rounds on that map are left out. Decide whether it reads each kept `.tdf` or stores the
  occupancy at import.
- **IMPORT-06 · Keep imported players off the Teams page.** Every import adds its players to one
  shared "Red Team" and "Blue Team" (17 bench players each after three imports), and both carry the
  "Incomplete" badge of a broken sandbox Team. Decide whether imports get their own Teams, hidden
  Teams, or none on that list. Spec: #637
  **Grill (owner, 2026-12-22):** (1) Hide, don't restructure: imports keep sharing one Imported Team
  per side name (`Team.is_imported`, so players still match across imports); `GET /api/teams/` leaves
  them out, as it does the Free Agents pools. Their detail and history pages stay reachable from the
  round page. (2) `GET /api/players/` leaves out players on Imported Teams too (the Players tab).
  (3) The pickers that read those lists (New Match setup, Batch Simulate, Tournament create) lose them
  with no change of their own; the Team and Player head-to-head pickers keep them by sending a new
  opt-in `?include_imported=true` on each list. (4) GLOSSARY gets **Imported Team**. (5) Out of
  scope: renaming or labelling imported Teams (IMPORT-07), deleting old imported players, `fps_sm5`.
- **IMPORT-07 · Tell imports apart in Match History.** Every import reads "Red Team vs Blue Team",
  with no map name and no imported label, and the two rounds of one `fps_sm5` match show as two
  separate Single Rounds. Show the map and an imported tag, and group the rounds of one match.
  Spec: #641 (one ticket).
  **Grill (owner, 2026-12-23), all accepted as recommended:**
  1. A new **Imported Games** section on Match History, between Matches and Single Rounds: one row
     per **Imported game** with its map, an `Imported` tag, a link per round (its score and winner)
     and the date. Imported rounds leave Single Rounds. The server pages by game. The section is
     hidden while the Account has none. No `Match` row: colour-named Teams make a Match winner
     meaningless (and IMPORT-06 owns Teams).
  2. Two logs are one game when: the same Account imported both, both are `fps_sm5` logs (centre
     `0-0`), their mission lines say `round n` and `round n+1`, their map names match, and round n+1
     starts 0 to 5 minutes after round n's recorded end (10 s slack for whole-second start times).
     Upload order does not matter; a round that joins two games merges them. A game never holds two
     rounds with the same number. A match id written by `fps_sm5` is a later `fps_sm5` task.
  3. A real arena log is a game of one round, map `—`, still tagged `Imported`; its mission name is
     never shown as a map.
  4. Storage (departure, 2026-12-23): instead of an `ImportedGame` model with `manager`, which would
     be a sixth Ownership root against ADR-0038's five, each `ActualGameLog` gains `game_key` (shared
     by the rounds of one game), `map_name` and `round_in_game` (the mission line's `n`, or null).
     Ownership stays on the `GameRound`. One data migration fills them for logs already imported by
     reading the kept file again.
  5. Single Rounds and Matches keep their columns; only the new section shows a map.
  6. Out: `fps_sm5` changes, Teams and players (IMPORT-06), Compare Rounds (IMPORT-08), merging or
     splitting games by hand, a game detail page, Team match history and head-to-head, the engine.
  7. GLOSSARY gains **Imported game**; **Imported round** becomes "never part of a Match; part of one
     Imported game".
- **IMPORT-08 · Match bots across rounds in Compare Rounds.** `fps_sm5` puts the team colour in a
  bot's name ("Blue Ammo 11" becomes "Red Ammo 11" after the side swap), so only humans line up and
  each bot shows "—" on one side. The fix likely belongs in `fps_sm5`'s bot naming; decide which
  side owns it.

  Spec: #640

  **Grill (owner, 2026-12-22).** Facts: since FPS-120 `fps_sm5` writes a bot by its bare callsign
  ("Hawk"), the same in both rounds; "Blue Ammo 11" is the scorecard name of a slot with no callsign
  (`<colour> <role> <player id>`). The entity id `#P<n>` is the same in both rounds of one match but not
  across matches, so laserforce matches every `fps_sm5` player by callsign (`ids_are_stable` is false
  for centre `0-0`). Decisions:
  1. Both sides own a part. `fps_sm5` writes a player id in its `.tdf`; laserforce reads it at import.
  2. The id goes in the `3` entity-start row's `memberId` column (empty in `fps_sm5` logs today).
  3. It names one person across matches. The owner's plan is that exporting and viewing replays needs
     an `fps_sm5` account, so a human's id is their account id. A bot has a fixed id per bot name; an
     unnamed slot has none.
  4. laserforce: an `fps_sm5` player with a memberId is matched to a Player by it, stored in
     `Player.laserforce_id` as `fps_sm5:<memberId>`; without one, by callsign as today. Real Laserforce
     logs are unchanged (matched by entity id; their memberId is not read).
  5. An `fps_sm5` log in which two players share a memberId is refused: "Two players in this log share
     a member id."
  6. A memberId longer than 42 characters (50 with the prefix) is refused: "A member id is longer than
     42 characters." No migration.
  7. Only the exact `fps_sm5` form `<Red|Blue> <Role> <n>` counts as colour-named; `fps_sm5` stops
     writing the colour there (its task, below). laserforce does not rename.
  8. Rounds imported before this are left as they are; re-upload to match (ADR-0004).
  9. Out: any change to Compare Rounds itself, the API, the models, a migration.
- **IMPORT-09 · Scoring Burst counts the base awards at a wipe.** The event-log highlight "Scoring
  Burst 10:38 Red 12,312 pts in 30s" was read as including the +10,000 elimination bonus.
  Spec: #639 (one ticket).

  Grill (2026-12-22). The probe on the San Marcos bot game settled the cause: the 10,000 bonus is on
  the Match and never on an event; the extra 12,012 are 12 **Base awards** (6 red survivors x
  neutral + opposing, 1,001 each) at 10:45, just after the wipe. Simulated Rounds do the same
  (`award_bases` at the wipe tick), so any early wipe can put the burst there. Owner's rulings:
  1. Keep the awards in the burst (window choice and `points` unchanged, gross) and label them:
     `Red scoring burst: 12,312 pts in 30s (12,012 from base awards)`. The note appears only when
     the window holds awards. Thousands separators in the burst label.
  2. An award is marked by event metadata `"awarded": true`, written by the sim's `award_bases` and
     by the import's `0B03` rows; the builder reads that, never the description.
  3. No backfill: stored Rounds keep their old `highlights_json` (ADR-0004). An Imported Round is
     refreshed by deleting it and uploading it again.
  4. No new key on the Highlight record, no API shape change, no frontend change.
  5. GLOSSARY gets **Base award**; **Scoring burst** says awards count and are labelled.
  Out of scope: the 10,000 bonus in an Imported Round's points; commas in other labels.
- **IMPORT-10 · Say why a player has no marker.** Older logs record positions for only some players
  (2 of 12 in the 2026-11-23 greybox logs), so the map shows 2 markers while the scoreboard lists 12,
  and nothing explains the gap. Add a Playback note naming the players with no recorded positions.
- **IMPORT-11 · Bigger markers at tablet width.** At 768 px the Playback map fits but its markers are
  small. Minor.

  **IMPORT-10 and IMPORT-11 grill (owner, 2026-12-22), one feature.** Spec: #638 (one ticket). No
  ownership, model, migration or engine change.
  1. The note is a scoreboard tag, not a sentence: a muted grey `NO MAP` pill after the name, styled
     like `OUT`, labelled "No recorded positions: not shown on the map" (title and screen reader). It
     shows whether the map panel is open or closed.
  2. The API sends `map.untracked`, the ids of the Imported round's players with no usable recorded
     position, in an Imported round's `map` only. The page names nobody: the tag goes on those rows.
  3. Tags show only when the map is drawn (`map` not null). With no map, the `No map: ...` notice is
     the explanation and no player is tagged.
  4. Markers get a minimum size on screen: when CSS scales the image down far enough that a marker
     would draw below that size, it draws at that size. The minimum sits below what 1280 px draws, so
     desktop is unchanged: 14 CSS px (measured at 1280: fun_warehouse 14.8, Syracuse 15.7, San
     Marcos-test 16.0; at 768 San Marcos-test draws 7.5).
  5. That applies to every Playback map, Imported and simulated.
  6. Out: the heatmap (IMPORT-05), phone widths, a sentence on the map panel.

**Later, in the `fps_sm5` repo:** its host saves a match file after a game, and a TDF appears only when
`match_tdf.py` is run by hand. Writing the TDF by itself at match end belongs to that repo.

**Later, in the `fps_sm5` repo: a player id in the `.tdf` (from IMPORT-08, owner 2026-12-22).**
laserforce matches `fps_sm5` players across rounds and games by callsign, so a slot named by its colour
("Blue Ammo 11" in round 1, "Red Ammo 11" in round 2) becomes two players, and Compare Rounds shows
"—" on one side. laserforce (IMPORT-08) now reads the `3` entity-start row's `memberId` column. For
`fps_sm5`:
- Write `memberId` for every player whose identity lasts across matches: a human's account id, and a
  fixed id per bot name. At most 42 characters, and no two players of one log share one (laserforce
  refuses such a file).
- **Owner's plan: exporting and viewing replays needs an `fps_sm5` account.** Carry this note into
  every related `fps_sm5` ticket (FPS-081, FPS-091 and the export task).
- Name a slot with no callsign without its colour ("Ammo 11", not "Blue Ammo 11"), so its name reads
  the same in both rounds of a match.

### LG-06 · Phased Season lifecycle (off-season / regular / tournament)

**Merged into LG-02-Part2.** The **LG-02-Part2 grill (2026-06-04)** resolved
that this phased lifecycle **is the same capability** as LG-02-Part2's
season-structure model — off-season / regular / tournament are **phase types**
on the shared `SeasonPhase` model, not a parallel abstraction. Building two
season-structure models would be a mistake. The `SeasonPhase` foundation ships
in **LG-02-Part2a** (done); alternative regular-season formats land per-phase in
**Part2b**; the tournament/playoff phase (subsuming the LG-02 double-elim as the
canonical end-of-Season closer, seeded from regular-season **Standings**) lands
in **Part2c**. See
[ADR-0023](docs/adr/0023-season-phase-composable-structure.md). The remaining
LG-06-specific scope below (the off-season free-agent/roster-clamp behaviour and
the per-phase dashboard branches) is folded into the Part2b/Part2c work.

Replace the current flat `draft → active → completed` Season state machine with a phased
lifecycle that mirrors a sports-league cadence:

1. **Off-season / pre-season** — Free Agents pool open for recruitment; teams may carry a
   variable roster (any size). Roster is **clamped to 10** on the press of the "Start Regular
   Season" button before round play begins.
2. **Regular season** — round-robin (today's `active` behaviour). PLAN backlog: add **alternative
   regular-season formats** beyond single-round-robin (double-round-robin, split-conference,
   stage-based, etc.) — owner picks per Season.
3. **Tournament (playoffs)** — best-of, double-elimination bracket between seeded teams,
   ending with a single champion. Tournament feeds from regular-season Standings. Subsumes
   the LG-02 double-elim format as the canonical end-of-Season closer.

**Dashboard implications (consumes by LG-01c re-visit):** during off-season the dashboard
renders an *unpopulated* preview (teams + players sorted by name); during regular season the
dashboard is fully populated as today; during tournament the dashboard mixes fixed regular-season
stats with live tournament-stats panels; post-tournament shows end-of-tournament stats until the
next off-season starts.

**Out of LG-01c scope** (LG-01c is read-only dashboard against the current 3-state model).
Touches: `Season.state` enum + migration, free-agent ↔ Team move flows, roster-size cap toggle,
tournament bracket model (LG-02 overlap), simulator's `simulate_scheduled_round` phase guard,
dashboard branches per phase.

### LG-07b · Member-nights player-stat filter (DEFERRED follow-up to LG-07a)

**[NOT STARTED — the remaining LG-07 follow-up.]** The per-Season player-stat
**include / exclude / only** member-nights selector — over **Player Stats**, **League
Leaders**, **Statistical Feats**, and the **Team-History Players** tab — was **DEFERRED
out of the LG-07a core slice** (ADR-0033 §"per-Season player-stat screens gain a
member-nights filter"; seam contract §8 scope-out). LG-07a excludes member-night
Matches from **Standings only**; member-night `PlayerRoundState` rows currently flow
into the player-stat screens **unfiltered**. LG-07b adds the include/exclude/only
selector (the LG-06d `?provenance=` filter precedent) so the viewer chooses whether
casual games appear; the global all-time career page (HX-01) stays unaffected
(league-agnostic). No model change is anticipated (the discriminator is the
member-night `season_phase` already stamped on the Match).

### SIM-04 · Simulation confidence display

when we import real data we want to have a confidence level and "elo" skill rating of actual players using all imported games
Per-player data source label ("40 games" vs "Role defaults — no history") on simulation summary. 
Team-level confidence badge: Low (<5 games), Medium (5–20), High (>20). Link to edit stats from confidence panel.

### STAT-03 career stat additions

add mvp and elo over time to career stats

### STAT-PROXY-01 · Rating proxies — MMR, Rank tier, Potential

The LG-01z league screens (Player Ratings, Free Agents, Team Roster, and — once
unblocked — Hall of Fame) reserve columns for three LoL-GM rating concepts we don't yet
model: **MMR**, **Rank tier**, and **Potential**. They currently render a literal `-`
placeholder (see `stats.md`). This task replaces the placeholders with real values:

1. **MMR** — a per-player skill rating. Likely an Elo-style number seeded from
   `overall_rating` and updated from game results (ties into SIM-04's "elo skill rating
   of actual players using all imported games" and STAT-03's "elo over time"). Decide:
   stored field vs. derived; per-Season vs. career.
2. **Rank tier** — a **letter tier** (e.g. S / A / B / C / D, or named bands) derived
   from MMR or `overall_rating` bands. Cosmetic label; thresholds are tunable.
3. **Potential** — a ceiling rating (0–100) per player, paired with `overall_rating`.
   Likely a stored field set at generation / import; drives prospect scouting later.

**Implementation surface:** add the field(s) / derivation, then replace the `-`
placeholder cells on the Player Ratings, Free Agents, and Team Roster templates with the
real values (and make them sortable where it makes sense). Unblocks the **Hall of Fame**
screen's Peak MMR / Peak Overall columns (`stats.md` §11). No simulator-mechanic change;
no Score Calibration re-baseline. Coordinate with SIM-04 (import-driven Elo) so MMR has a
single source of truth.

---

---

## Parked — deferred compute-tier work

Deprioritised to the bottom of the plan (2026-06-26 grill). Pushed below all other
planned work — no easy build path, two hard blockers.

### GEN-02 · [DEFERRED — needs its own grill + resolution of the two blockers below] Three compute tiers mirroring the persistence tiers

**Why deferred (2026-06-26 grill).** Two blockers, neither easy:

1. **The compute-tier "upgrade" is NOT the GEN-01 `ensure_fidelity` pattern.** GEN-01's
   lazy upgrade is faithful *because the re-sim reproduces the identical game* — so
   backfilling detail rows onto the existing scoreboard is coherent and the scoreboard
   is never rewritten ([ADR-0029](docs/adr/0029-persistence-fidelity-tiers-and-faithful-lazy-upgrade.md)
   decision 3 + the equivalence invariant). At GEN-02 a higher **compute** tier produces
   a **genuinely different game** (accepted up front — a `scores`-compute scoreboard
   will not byte-match a `full`-compute one). So an in-place compute upgrade is stuck:
   either **(i)** rewrite the scoreboard to match the new full-compute game →
   retroactively shifts completed-season Standings the instant an old game is clicked
   (the verify-then-degrade failure ADR-0029 rejected, "sharper here"); or **(ii)** keep
   the cheap scoreboard and only add detail rows → you then watch a `full` replay whose
   combat log + movement produce a *different* score than the scoreboard shown above it
   (an incoherent game). The PLAN's "reuse `ensure_fidelity` verbatim / upgrade re-runs a
   higher `compute_tier`" wording does **not** transfer. A candidate resolution (not yet
   accepted): make a cheap-compute season game **terminal for Standings** — its cheap
   scoreboard authoritative forever — and make "watching" a **transient, non-persisted
   `full`-compute re-sim** from the stored `(master_seed + roster_snapshot + map)`, the
   PR-03 fork-and-resim pattern, that never writes back. That sidesteps the hazard but
   abandons in-place compute upgrade and needs its own grill.
2. **The `scores`-compute statistical model is blocked on data that doesn't exist yet.**
   Fitting per-role closed-form distributions needs baseline `score_averages` output, the
   same dependency the deferred per-stat-per-role weight tuning has — and it's entangled
   with the still-pending **CAL-01** Score Calibration re-baseline (GEN-02 open question
   (e) DOES touch calibration, unlike GEN-01). The `combat`-compute tier (the existing
   3-zone fallback) is *largely already built and calibrated*; the `scores`-compute tier
   is a brand-new model that can't be fit until that baseline data lands.

**Likely re-slice when revived:** ship `combat`-compute first (reuse the already-built,
already-calibrated 3-zone fallback path — just the tier selector + skipping
event/movement collection), and defer `scores`-compute (the unbuilt statistical model)
until CAL-01 + baseline batch data exist. The original full write-up follows.

---

**Prio: High (when unblocked).** GEN-01 shipped **persistence** tiers (`scores` ⊂ `combat` ⊂ `full`)
where the tick loop **always runs in full** and the tiers differ only in what
`flush_to_db` writes — so the **same seed reproduces a byte-identical game at every
tier**, and the only saving is skipped DB writes / event-buffer collection.
[ADR-0029](docs/adr/0029-persistence-fidelity-tiers-and-faithful-lazy-upgrade.md)
**explicitly deferred** the genuinely-cheaper path — "a separate statistical model
that would *not* match full-fidelity scores… would break the same-seed-same-scores
guarantee and is a different piece of work." **GEN-02 is that piece of work:** three
**compute** tiers that actually do *less arithmetic* for a game nobody will watch, so
bulk season play (`play_season_task` simulating hundreds of rounds whose only consumer
is Standings) stops paying the full ~200 ms-per-round (no-map) / multiple-× (map) tick
cost when a closed-form scoreboard would do.

**Accepted up front (user decision):** because a cheaper *computation* produces a
*different* game, **the same seed cannot generate all three compute tiers** — a
`scores`-compute scoreboard will not byte-match a `full`-compute one. What GEN-02
guarantees instead is (a) **reproducibility within a tier** — `(seed + roster snapshot
+ map + tier)` deterministically regenerates *that tier's* result, so any cheap result
is auditable/replayable; and (b) **a documented deterministic mapping** from a stored
seed to a higher-tier regeneration of the same matchup (different exact scores, same
distribution — see the calibration anchor below).

**The three compute tiers (mirroring the persistence tiers):**

1. **`scores` compute — closed-form statistical model (no tick loop).** Draw each
   player's final line from per-role distributions parameterised by their boosted
   `roster_snapshot_json` stats + the opponent's relative strength; decide the round
   winner from the aggregate. Microseconds, no movement / no LOS / no A* / no events.
   Produces a scoreboard **only**.
2. **`combat` compute — abstract-zone reduced-spatial model.** The **existing 3-zone
   fallback** (`movement_ctx is None`): a per-tick loop with role-weighted actions +
   zone-adjacency combat but **no per-cell A* and no LOS scan** (the two dominant
   costs). Produces a scoreboard + a who-hit-who combat log, but **no movement trails**
   (there are no cells). **Largely already built and already calibrated** (see below).
3. **`full` compute — the current spatial engine** (MOVE-01..04 per-cell movement →
   LOS → combat). The canonical scoreboard + combat + movement. Unchanged.

**Big de-risk — the middle tier already exists and is the calibration baseline.** The
3-zone fallback is live today (the `movement_ctx is None` path), and the **Score
Calibration Targets** (Commander 9,952 / Heavy 6,482 / … — `docs/agents/matches/simulation-engine.md`) "were
tuned against the non-spatial 3-zone fallback model." So `combat`-compute is mostly
*deliberately reusing an already-calibrated path*, not new mechanics — the work there
is the tier selector + skipping the event/movement collection, not a new simulator.

**Mock concepts investigated (to land on the seed↔tier mapping):**

- **Mock A — independent per-tier seeds.** Each tier draws its own seed; a `scores`
  round and its `full` regeneration are unrelated games. Simplest, but an "upgrade"
  yields a totally different scoreboard — exactly the retroactive-Standings-shift
  failure ADR-0029 rejected for *verify-then-degrade*. **Rejected.**
- **Mock B — shared master seed, per-tier deterministic model.** Store ONE master
  seed; each tier is `Random(master_seed)` feeding *its* model. Same master seed ⇒ each
  tier deterministically reproduces its own result, and the tiers are *anchored*
  (correlated samples of one matchup, not identical games). The mapping is
  `master_seed → {scores_result | combat_result | full_result}`, one deterministic
  function per tier; "upgrade" = re-run a higher-tier model from the stored
  `(master_seed + roster_snapshot_json + arena_map)` — **the GEN-01 `ensure_fidelity`
  pattern, extended from a write-selector to a model-selector.** **Kept** — but see
  Blocker 1 above: this "upgrade" cannot keep the cheap scoreboard *and* show a faithful
  replay, so the in-place framing is unresolved.
- **Mock C — hierarchical conditioning (cheap tier constrains the expensive).** Make
  the spatial sim reproduce the `scores` tier's predetermined scoreboard while filling
  in detail. Recovers same-scores-across-tiers (the persistence-tier property) but needs
  rejection-sampling / biased simulation — *more* expensive than `full`, and it breaks
  calibration. **Rejected** (it re-derives the persistence-tier guarantee and defeats
  the whole compute-savings purpose).
- **Mock D — calibration-bridged tiers.** Independently calibrate **all three** tiers
  to the **same** Score Calibration Targets, so although a given seed differs across
  tiers, the *aggregate distributions agree* — a season simulated at `scores` produces
  Standings statistically indistinguishable from one at `full`. This is the property the
  real use case (bulk season play) actually needs: not per-game identity, but a faithful
  *sample of the same distribution*. **Kept, combined with B.**

**Landing (robust solution = B + D).** A **`compute_tier`** selector
(`scores`/`combat`/`full`) that picks the **model**, orthogonal to GEN-01's
**`fidelity`** selector that picks what gets **written** — the two compose
(bulk season = `compute=scores, persist=scores`; LG-01i live watch =
`compute=full, persist=full`; a lazy upgrade re-runs a higher `compute_tier` from the
stored seed). Reuse GEN-01's `rng_seed` + `roster_snapshot_json` + the
`@transaction.atomic` lazy-resim plumbing verbatim. **All three tiers stay pinned to
the same calibration targets**, so the cheap tiers are faithful samples, not a
different game.

**Open questions for its own grill (NOT pre-resolved here):** (a) the exact `scores`
statistical model + its fitting — **depends on baseline batch data** (`score_averages`
output) the same way the deferred per-stat-per-role weight tuning does (see Blocker 2);
(b) whether `combat`-compute persists at-all-without-movement or folds into GEN-01
`fidelity=combat` (the two axes overlap at that tier and the seam must disambiguate);
(c) the **surface→compute-tier mapping** (bulk season → `scores`; live watch / sandbox
create → `full`; the missile-log / events views trigger a `combat`/`full` *recompute*,
not just a persistence upgrade); (d) whether an "upgrade" stores the *new* tier's
scoreboard or keeps the cheap one and only adds detail — the retroactive-Standings-shift
hazard ADR-0029 names is sharper here because the scoreboards genuinely differ between
tiers (see Blocker 1 — likely resolved by making cheap-compute games terminal for
Standings + a transient full re-sim for watching); (e) a **dedicated re-baseline** of
each tier against the targets (this DOES touch Score Calibration, unlike GEN-01). Needs
a new ADR (the seed↔tier mapping + the two-axis `compute_tier` × `fidelity` model) and a
GLOSSARY.md **Compute tier** term.
