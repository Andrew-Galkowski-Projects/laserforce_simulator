# matches/sim_helpers

Helper modules for `BatchSimulator`, the sole engine. Mostly pure Python, Django-free;
`map_loader.py` alone lazy-imports the ORM. A module change keeps its section in
`docs/agents/matches/sim-helpers.md` true in the same commit.

This file is the **index**. Read the section a pointer names before touching that module.
Paths are relative to the repo root.

- GameEvent dict shape, the 16 event verbs, null-object log — `docs/agents/matches/sim-helpers.md#event_logpy`
- `RoundContext`, the per-round mutable bundle — `docs/agents/matches/sim-helpers.md#round_contextpy`
- life loss, `record_down`, medic-reset chain, nuke cancellation — `docs/agents/matches/sim-helpers.md#downpy`
- Follow rule: Trails, Chases, `may_tag` (MECH-10) — `docs/agents/matches/sim-helpers.md#follow_rulepy`
- Downed option: Stay hidden / Shuffle to cover / Make a trail, the tunable formula (MOVE-08), leaving a cell in view (`flee_cell`, MOVE-10) — `docs/agents/matches/sim-helpers.md#downed_optionpy`
- the walking hide: `hide_cell` (out of remembered enemies' sight, lowest `los_rank`, within 15 ft), `holds_in_place` (MECH-23) — `docs/agents/matches/sim-helpers.md#hidingpy`
- the Re-sighting: a Shot at a remembered enemy the tick it is back in sight (`sighting_attempts`, MECH-18) — `docs/agents/matches/sim-helpers.md#sightingpy`
- the Field of view: heading, sight cone, spotting, the Shot at an enemy who stays in the cone (`field_of_view.py`, MECH-27, MECH-22) — `docs/agents/matches/sim-helpers.md#field_of_viewpy`
- the Crossed shot: both players Down in the same instant (`shot.CROSSED_SHOT_CHANCE`, CAL-11) — `docs/agents/matches/sim-helpers.md#shotpy`
- whom a player Locks, and holding its fire until the Missile leaves (`locks.py`, MECH-28) — `docs/agents/matches/sim-helpers.md#lockspy`
- teammates look after each other: Status calls, Cover, the Ammo and the Heavy while the Commander is Down (`teammates.py`, MECH-14) — `docs/agents/matches/sim-helpers.md#teammatespy`
- how far forward a player plays by its own lives and shots, and going for enemies nearly out (`boldness.py`, SM5-03) — `docs/agents/matches/sim-helpers.md#boldnesspy`
- a player in their home arena has better awareness, decisions and positioning (`home_arena.py`, CAL-18) — `docs/agents/matches/sim-helpers.md#home_arenapy`
- a less adaptable player shoots and decides worse while its team is behind (`composure.py`, SM5-05) — `docs/agents/matches/sim-helpers.md#composurepy`
- what a player knows about its teammates: seen, remembered or heard, never their true cell (`knowledge.py`, MECH-13) — `docs/agents/matches/sim-helpers.md#knowledgepy`
- the Re-tag: watching a Downed enemy's cell (`retag_goal`), the Shot in its Reset window (`retag_attempts`), the Same-target rule (`mechanics.same_target_barred`) (MECH-09) — `docs/agents/matches/sim-helpers.md#retagpy`
- the Board flip: the Tag streak (`note_tag`), the flip cell, the safe crossing, the 120-tick stay, the endings (`end_flip`) (MECH-25); a streak may start a Base run instead (`base_run.streak_roll`) — `docs/agents/matches/sim-helpers.md#board_flippy`
- the Base run by the supports: the nuke and Tag-streak triggers (`start_on_nuke_fire`, `streak_roll`), `run_order`, staging, legs, the stay or return, the pair and its Resupply draws (`tick_draws`), the endings (`end_base_run`) (MECH-26) — `docs/agents/matches/sim-helpers.md#base_runpy`
- scored positioning-goal draw, held goals, the tunable formula (MOVE-06+07) — `docs/agents/matches/sim-helpers.md#goal_scoringpy`
- Player Modes: Mode state, switching triggers, goal rules, the teamwork closeness term, the weight nudge (MECH-07) — `docs/agents/matches/sim-helpers.md#modespy`
- Life loss in the opening (CAL-09): the opening Resupply visit (`support_survival.OPENING_DOUBLES`), the Medic taking cover (`combat._medic_takes_cover`) and being passed over (`mechanics.medic_passed_over`), sight when a Shot lands (`shot.SIGHT_WHEN_IT_LANDS`, MECH-30) — `docs/agents/matches/sim-helpers.md#resupply_visitpy`
- the Hunt: going after an enemy team's last two players on shared sightings (`hunt_goal`, CAL-10) — `docs/agents/matches/sim-helpers.md#huntpy`
- Pace: sprint or jog to the goal, the sprinter's missed sightings (SM5-08) — `docs/agents/matches/sim-helpers.md#pacepy`
- shot resolver, Early shot (MECH-08), hit roll, follow-ups, reactions, Overwatch shot — `docs/agents/matches/sim-helpers.md#shotpy`
- `PlayerState` fields, transient caches, uptime counters, baked stats — `docs/agents/matches/sim-helpers.md#player_statepy`
- action weights, weight layout, role baselines, weight-safety rules, the Dodge and locked-response shares (`apply_dodge_share`, `apply_boost_share`) — `docs/agents/matches/sim-helpers.md#weightspy`
- movement, A*, one player per cell (MOVE-05), path and goal commitment, goal selection, memory — `docs/agents/matches/sim-helpers.md#pathfindingpy`
- Support-survival switches: target priority, hidden support cells, the Medic holding position, the Ammo hiding freely, teamwork call-outs (2026-11-06); CAL-03's permanent support rules (doubles window, idle trade, Ammo anchor, Medic back, HOLD `hold_allows`, the support link `medic_with_ammo`); CAL-04's visit pacing constants, Join and the Ammo leash, `SUPPORT_ROLES` / `partner_role` / `own_teammate` — `docs/agents/matches/sim-helpers.md#support_survivalpy`
- CAL-03's Resupply visits (`visit_step`, the wait / go / at phases, the cooldown, partner follows), the 1-3 lives call-out, the backline position (#591); CAL-04's visit end reasons (`VisitEnd`), the Critical visit cooldown, Satisfied, the doubles counted on a visit, `is_critical`, `nearest_cell` / `manhattan` / `chebyshev` / `sees` — `docs/agents/matches/sim-helpers.md#resupply_visitpy`
- Nuke arming: the 20 SP gate, the Commander hides while the fuse runs, the distance and enemy-3-hit-down gates (switches, off), no resupply while arming, the per-nuke SP bank draw, the after-Down boost (CAL #558, 2026-11-06/07) — `docs/agents/matches/sim-helpers.md#nuke_armingpy`
- Engagement switches: call-outs of news and Focus fire (MECH-14), the defender learns the attacker at every Hit on a map (CAL-02 D4, 2026-11-08); the Attack table for every role and the Medic's tag weight are under `modes.py` and `weights.py` — `docs/agents/matches/sim-helpers.md#engagementpy`
- shot cooldown, tag / resupply target choice — `docs/agents/matches/sim-helpers.md#mechanicspy`
- `plan_action`, line of sight, windowed walls, base capture, missile lock, the Dodge (`resolve_dodge`) and a locked player's responses: shoot back, hide, leave the Hold (MECH-24) — `docs/agents/matches/sim-helpers.md#combatpy`
- role stats, max lives / shots, special cost — `docs/agents/matches/sim-helpers.md#role_constantspy`
- tick constants, respawn, endgame rush, staleness — `docs/agents/matches/sim-helpers.md#time_constantspy`
- MVP formula — `docs/agents/matches/sim-helpers.md#score_calculatorpy`
- Highlights — `docs/agents/matches/sim-helpers.md#highlightspy`
- round report PDF and charts — `docs/agents/matches/sim-helpers.md#pdf_reportpy--pdf_chartspy--round_seriespy`
- `MapContext` — `docs/agents/matches/sim-helpers.md#map_contextpy`
- pending missile / nuke / follow-up / reaction queues, their drain, parallel batch workers — `docs/agents/matches/sim-helpers.md#pending_eventspy`
- spawn cells — `docs/agents/matches/sim-helpers.md#spawn_assignerpy`
- resupply requests, Stress failure, combo resupply — `docs/agents/matches/sim-helpers.md#resupply_queuepy`
- map loading, reachable spawn pools, zone from cell — `docs/agents/matches/sim-helpers.md#map_loaderpy`
