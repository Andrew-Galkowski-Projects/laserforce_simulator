# matches: sim_helpers

Helper modules used by `BatchSimulator` (the sole simulator post-SIM-09; [ADR-0002](../../../docs/adr/0002-two-simulation-engines.md) superseded) in `matches/simulation.py`. Mostly pure Python — `map_loader.py` is the one exception, lazy-importing Django ORM models for its arena-map queries.

## event_log.py

The **single source of truth for the `GameEvent`-dict shape**. Lands as deepening candidate #2 — collapses the 23+ inline `event_log.append({...})` sites that were scattered across `simulation.py`, `shot.py`, `down.py`, `combat.py`, and `resupply_queue.py`. Pure Python, no Django imports. Pinned by the seam contract at [`.claude/worktrees/event-log-seam-contract.md`](../../../.claude/worktrees/event-log-seam-contract.md).

**`EventLog` class** — null-object-pattern event recorder. `__slots__` for per-round allocation cheapness.

| API | Purpose |
|-----|---------|
| `EventLog(*, persist=True, buffer=None)` | Constructor. `persist=False` ⇒ null-object (each verb early-returns). `buffer=<list>` is a transitional shim letting the caller's pre-existing list and the internal storage reference the same list (used by `simulation.py` during the candidate-#2 migration; removable once `_simulate_round` is refactored to read `events.entries` directly) |
| `events.entries` | The live `list[dict]` of recorded events (NOT a copy). Consumed by `BatchSimulator._flush_to_db` to construct `GameEvent` rows |
| `iter(events)` / `len(events)` | Convenience for iteration / length. A log is always true, also when empty (`events or EventLog(persist=False)` keeps a real log); test emptiness with `len` |
| `repr(events)` | Distinguishes `persist` vs `null` modes |

**16 per-event-type verbs** — each emits one entry into `self._entries` (or no-ops when `persist=False`). Verb signatures:

| Verb | Signature | event_type | points | Description (varies by kind) |
|---|---|---|---|---|
| `game_start` | `(player)` | `"game_start"` | 0 | `"X starts at cell (r, c)"` (`"X starts"` with no map): MECH-15, one per player at tick 0, before any other event; metadata adds `actor_missiles` and `cell_row` / `cell_col` (null with no map) |
| `tag` | `(attacker, defender, tick, *, kind="initial", chain_depth=0)` | `"tag"` | 100 | `"X tags Y"` / `"X follow-up tags Y"` / `"X reacts to Y"` (overwatch reuses initial wording) |
| `miss` | `(attacker, defender, tick, *, kind="initial", chain_depth=0, early=False)` | `"miss"` | 0 | `"X misses Y"` / `"X follow-up miss on Y"` / `"X reaction miss on Y"` (MECH-23 dropped `reason` and its `"(hiding)"` form); `"X fires too early at Y"` with `early`, which also sets `early=True` in the metadata (MECH-08) |
| `elimination` | `(attacker, defender, tick, *, action="tag")` | `"elimination"` | 0 | `"Y eliminated by X"` / `"X eliminates Y (follow-up)"` / `"X eliminates Y (reaction)"` / `"Y eliminated by missile from X"` / `"Y eliminated by nuke"` |
| `nuke_cancelled` | `(commander, tick)` | `"nuke_cancelled"` | 0 | `"X nuke cancelled"` |
| `medic_reset` | `(medic, tick)` | `"medic_reset"` | 0 | `"X medic reset (down-chain)"` |
| `special` | `(actor, tick, *, description, points=0, metadata_extras=None)` | `"special"` | per-arg | caller passes the description (nuke activation, detonation, rapid fire, team heal, team ammo) |
| `locking` | `(attacker, defender, tick)` | `"locking"` | 0 | `"X locks on Y"`: the Lock start, nothing spent; metadata carries `lock_ticks` (= `LOCK_TICKS`, MECH-21) |
| `missiled` | `(attacker, defender, tick, *, friendly_fire)` | `"missiled"` | 500 | `"X hits Y with missile"`: the launch, which always hits (MECH-21, ADR-0050); metadata `result="hit"` |
| `lock_cancelled` | `(locker, defender, tick, *, reason)` | `"lock_cancelled"` | 0 | `"X loses the lock on Y (<reason>)"`: a Lock that ended without a missile; metadata `reason` in `pending_events.LOCK_CANCEL_REASONS`, any other reason raises `ValueError` (MECH-21; replaces `missile_dodge`) |
| `board_flip` | `(medic, tick, target)` | `"board_flip"` | 0 | `"X flips across the arena"`: a Board flip started (MECH-25); no target player; metadata `target_row` / `target_col`, the flip cell |
| `base_run` | `(player, tick, phase, trigger, bases, reason=None, taken=None)` | `"base_run"` | 0 | `"X starts a base run"` / `"X ends a base run"` (MECH-26); actor the support, no target player; metadata `phase` (`"start"` / `"end"`), `trigger` (`"nuke"` / `"streak"`), `bases` (the planned order), and on `end` `reason` (`base_run.BASE_RUN_END_REASONS`) and `taken` |
| `resupply_lives` | `(supporter, requestor, tick, *, amount=None)` | `"resupply_lives"` | 0 | `"X heals Y"` |
| `resupply_ammo` | `(supporter, requestor, tick, *, amount=None)` | `"resupply_ammo"` | 0 | `"X resupplies Y"` |
| `combo_resupply` | `(requestor, medic, ammo, tick)` | `"combo_resupply"` | 0 | `"medic combo-resupplies requestor"` — actor=medic by convention, target=requestor, metadata extras = `medic_tag` / `ammo_tag` |
| `base_capture` | `(actor, tick, *, base_id, points=1001, description=None, metadata_extras=None)` | `"base_capture"` | per-arg | default `"X captures base neutral/opposing"`; caller passes custom description for end-of-round awarded variants |

**Private internals** (not exposed):
- `_actor_meta(actor)` — the 5-key RES-02b actor-snapshot block (`actor_role`, `actor_shots`, `actor_lives`, `actor_points`, `sp`)
- `_target_meta(target)` — the 4-key target-snapshot block (`target_role`, `target_shots`, `target_lives`, `target_points`)
- `_build_meta(actor, target=None, **extras)` — composes actor + optional target + extras
- `_kind_extras(kind, chain_depth)` — kind → metadata-flag translation for tag/miss verbs (`is_follow_up`/`chain`, `is_reaction`, `overwatch`)

These were duplicated three times pre-refactor (in `simulation.py`, `shot.py`, `down.py`, plus copies in `combat.py` and `resupply_queue.py`) — now one private set inside EventLog. No public re-export; if a future caller needs the metadata-block shape, that's a signal to add a new verb.

**Wire-format normalization.** Pre-refactor, resupply descriptions diverged by code path: `combat.py::attempt_resupply` produced `"X heals Y"` / `"X resupplies Y"`; the `resupply_queue.py` route went through `_resupply_event_dict` and ended up as `"resupply request: resupply_lives"`. EventLog standardizes on the combat.py wording for all paths.

**Movement events stay off the EventLog.** `event_type="movement"` rows are written directly to `GameEvent` at `_flush_to_db` time from `PlayerState.movement_trail` (MOVE-01 / RES-04). No `movement` verb.

**Behaviour-neutral.** Zero RNG consumed. Dict shape is byte-identical to pre-refactor literals. Seeded games byte-identical. **No new Score Calibration re-baseline.**

**Tests:** `matches/tests/test_event_log.py` — 64 pure-unit tests across 16 classes (per-verb output shape, null-log no-op, iteration/length contracts, RES-03 four-key missile metadata, the MECH-21 `lock_cancelled` verb and `locking` `lock_ticks`, combo_resupply tag-id metadata, three `base_capture` description variants, `TestNoDjangoImportsLeaked` defensive check).

## round_context.py

Pure Python, no Django imports (it imports `event_log` and `pending_events`). `RoundContext` is a `@dataclass` bundling the seven per-round mutable references the tick loop threads through:

| Field | Type | Purpose |
|-------|------|---------|
| `events` | `EventLog` | Per-round event recorder (single source of truth for the `GameEvent`-dict shape — see `event_log.py` above). Always non-None: `EventLog(persist=False)` is the null-object batch-path variant. `resolve_shot` calls `ctx.events.tag/.miss/.elimination`; `record_down` calls `ctx.events.medic_reset/.nuke_cancelled`. Field renamed from `event_log: Optional[list]` by the EventLog candidate; default is `EventLog(persist=False)` for test-factory simplicity |
| `pending_nukes` | `list[PendingNuke]` | Live nuke queue; read by `record_down` for the RV-02 nuke-cancellation emit |
| `pending_followups` | `list[PendingFollowup]` | Written by `resolve_shot` when a hit chains a deferred follow-up |
| `pending_reactions` | `list[PendingReaction]` | Written by `resolve_shot` when a tag/miss provokes a deferred reaction |
| `all_alive` | `list` | Live `PlayerState` list this tick. Consumed by the MECH-06 medic-under-fire alert + memory-broadcast side effects on a hit |
| `movement_ctx` | `Any` (`MapContext | None`) | Read by `resolve_shot` for elevation / LoS / base-in-range gates; `None` on the 3-zone fallback |
| `missile_locks` | `dict[int, PendingMissileLock]` | MECH-21: the round's Locks, keyed by the locker's `player_id` (the key is the one-lock rule). Insertion order is the resolution order; a retarget deletes the old key first, so the new lock goes to the end. Written by `combat.start_missile_lock` / `cancel_missile_lock`, advanced by `BatchSimulator._advance_missile_locks` |

Built once in `BatchSimulator._simulate_round` after the four pending-event queues are initialised; passed to `sim_helpers.down.record_down` and `sim_helpers.shot.resolve_shot`. Replaces the RV-02 static→instance self-stash on `BatchSimulator` (`self._event_log` / `self._pending_nukes`) that the chokepoint used to reach via `getattr(self, ...)`. The `movement_ctx` field is typed `Any` to keep the module Django-free without an import dependency on `MapContext`. See the shot-resolver consolidation in [`docs/agents/matches/simulation-engine.md`](../../../docs/agents/matches/simulation-engine.md) and the seam contract at [`.claude/worktrees/shot-resolver-seam-contract.md`](../../../.claude/worktrees/shot-resolver-seam-contract.md).

## down.py

`record_down(player, tick, ctx, *, tagger=None)` is the **single life-loss bookkeeping chokepoint**. **MOVE-08:** `tagger` (the Tag / Missile shooter, the Nuke's Commander) feeds the Downed option; `record_down` clears `is_hiding` and calls `downed_option.choose_downed_option` before the `last_downed_time` stamp. Pure free function; no Django imports; it imports `combat` (for `cancel_missile_locks_involving`), `downed_option`, `follow_rule`, `round_context` and `time_constants`. Lifted from `BatchSimulator._record_down` by the shot-resolver consolidation (May 2026) — the static→instance hack RV-02 introduced is structurally unnecessary now that `event_log` and `pending_nukes` ride on `ctx`.

**Eight behaviours, in evaluation order:**

1. **RV-02 medic-reset chain.** `player.is_active_at(tick)` True (fresh Down / fully recovered) ⇒ `down_chain_count = 1`; False (re-Down within the respawn cooldown) ⇒ `down_chain_count += 1`. A Medic at `chain == 2` emits one `medic_reset` event into `ctx.event_log`.
2. **Stamp `player.last_downed_time = tick`.**
3. **Clear `player._path_cache = None`** (MOVE-02 — knocked off committed route).
4. **Clear `player.is_holding = False` and `player.hold_until = None`** (MOVE-03, MECH-17 — Down ends Overwatch).
5. **Clear `player._committed_goal = None`** iff `_committed_goal[1]` (the `from_action_driven` flag) is True (MOVE-04 — positioning goals survive a Down).
6. **A Down ends the nuke (CAL #558, 2026-11-07).** Commander only: `special_active_until > tick` is zeroed, so the drain's `special_active_until >= complete_time` check skips it. The shot path and an enemy detonation already cleared it themselves; the missile path did not, so a missiled Commander's nuke still detonated, 1 to 3 a round on the Test set. A Scout's Rapid Fire is not a fuse and survives a Down.
7. **MECH-21 Lock cancel.** With a `ctx`, `combat.cancel_missile_locks_involving(ctx, player, tick)` ends the player's own Lock and every Lock on them, each with a `lock_cancelled` row at the Down tick: `reason="out"` when `final_lives <= 0` (the caller has already taken the lives), `"down"` otherwise. So every Down (Tag, Missile, Nuke) ends the locks; `tick_missile_lock` no longer reads lives.
8. **RV-02 nuke_cancelled.** Commander only: scan `ctx.pending_nukes`; for each nuke whose `player is` this Commander and `cancel_logged` is False, emit one `nuke_cancelled` event via `ctx.events.nuke_cancelled(commander, tick)` and set `cancel_logged = True`. The nuke is LEFT in the queue (MECH-05 — drain path is structurally unchanged).

**MECH-10 resupply death counts** (between 1 and 2): `downs_taken += 1` on every Down, and `downs_in_resupply_cooldown += 1` when `tick - last_resupplied_at < RESPAWN_TICKS` (the Down landed inside a Respawn cooldown a Resupply started). Read only by `score_averages`.

**Does NOT touch `final_lives` or `shields`** — those mutations happen at the caller (tag / follow-up / reaction / missile / nuke). Callers: `sim_helpers.shot.resolve_shot` (the primary site — every shot-driven life loss), `BatchSimulator._complete_missile`, `BatchSimulator._complete_nuke`. `ctx` is typed `Optional[RoundContext]` for compatibility with legacy/test callsites that exercise the resolver without a per-round context; `ctx is None` skips the verb emits and the nuke scan but still does the state mutations.

EventLog candidate: the medic_reset and nuke_cancelled emits route through `ctx.events.medic_reset(medic, tick)` / `ctx.events.nuke_cancelled(commander, tick)` verbs (the legacy `_actor_meta` helper here is gone — EventLog owns the metadata shape).

**Tests:** `matches/tests/test_record_down.py` — 34 pure-unit tests across 7 classes pinning the first six behaviours (as numbered before 2026-11-07) plus the MECH-10 counts, no DB required; the fuse clear and the missile path are `matches/tests/test_nuke.py::TestNukeArmingRules`.

## follow_rule.py

**MECH-10 Follow rule** (spec #534; GLOSSARY.md **Follow rule**, **Trail**, **Chase**). Pure, Django-free, no RNG. A Downed or Resupplied player leaves a **Trail**: their path from the Down / Resupply until Active again (`last_downed_time + RESPAWN_TICKS`), widened to every cell within `TRAIL_HALF_WIDTH_FEET` (6 ft) of walking over the 4-connected movement adjacency, so it never passes a wall. An enemy who advances `FOLLOW_LIMIT_FEET` (10 ft) along the path while inside the band is barred from Tagging that player until `FOLLOW_GRACE_TICKS` (4, 2 s) after they are Active. **MOVE-08:** the distances are feet, turned into squares by the round's map (`MapContext.squares`): on Syracuse (1 ft a square at 20 px) a Chase is 10 squares and the band 6 squares either side.

- `start_trail(player, tick, movement_ctx)` — from `record_down` (every Down) and `combat._reset_resupplied` (the receiver of either Resupply branch), **before** `last_downed_time` is stamped. Not yet Active: the open Trail is kept (it grows to the later Active tick; Chases and bans carry over). Otherwise a fresh `Trail(start_tick=tick)` at the player's cell, which ends every ban on the old one. No-op with no map (`movement_ctx is None`) or no cell.
- `record_step(player, step_cells, tick, all_alive, movement_ctx)` — from `BatchSimulator._advance_player` after `_move_player_in_memory`, only when the cell changed, with `[start, *player._last_step_cells]`. Grows the mover's own open Trail and, for each enemy with an open Trail, adds forward progress: 1 for each step between two cells inside the band whose nearest path cell is further along. A step is never worth more, because the nearest path cell can jump far ahead where a Trail bends back (counted as the whole jump until 2026-12-30, which gave 53 bans a Round instead of 23). A cell outside the band resets "previous", so distance outside never counts. Reaching `squares(FOLLOW_LIMIT_FEET)` sets `Chase.banned` / `banned_at`.
- `may_tag(attacker, target, tick) -> bool` — False while the attacker holds a ban on the target's **current** Trail and `tick < target.last_downed_time + RESPAWN_TICKS + FOLLOW_GRACE_TICKS`. Read by `choose_tag_target` (before the draw), the `resolve_shot` Phase 1 gate (all four kinds: no Shot at all, like a non-Taggable target), `_collect_overwatch_attempts` (a barred mover draws no Overwatch, so the holder keeps its one shot a tick for a legal mover), the Missile candidate list in `plan_action`, and the `_complete_missile` gate. Nukes are exempt. Duck-typed players without the state (`PlayerRoundState`) are never barred.
- `chased_tag_ids(attacker, all_alive, tick)` — the barred `tag_id_key`s, for goal selection: `_goal_from_action`'s `tag_player` / `missile_player` branch (`modes.attack_tag_goal(exclude=...)`, memory via `_known_enemies_from_memory(exclude=...)`; with no one left, the search toward the enemy base) and the Attack rule in `modes.mode_goal` skip them.
- `open_trail(player, tick) -> Trail | None` (MECH-07) — the player's Trail while it is open, else None, for `modes.trail_costs`. A read only: it changes no Chase or Tag behaviour.
- `round_map(ctx)` — the round's `MapContext` from a `RoundContext`, or None (no context / no map).

State is transient on `PlayerState` (`_trail`, `_chases`), never flushed. A `Trail`'s `band` maps each covered cell to a `BandCell(distance, path_index)`. A combo Resupply calls `attempt_resupply` twice on one tick; since CAL-03 the second lands through the double window (`support_survival.double_window_open`) with no `last_downed_time` restore, so the second call finds the first call's Trail open and extends it (same start tick, so Chases keyed on it are unaffected). **Found by the MECH-10 probe:** Downed players move in only about 5% of their Downed ticks (pre-Down hide / hold / capture_base carry over, or the goal is already reached), so Trails average 2-3 cells and the rule rarely fires; MOVE-08's Downed option (below) answers it.

**Tests:** `matches/tests/test_follow_rule.py` — hand-built grids at 1 ft a square (so the feet read as squares), a 5 ft-a-square `TestFeetScale`, the engine refusal at every gate and goal, and seeded 12x12 rounds (bans form; a spy on the tag / missiled emits finds no hit on a barred target).

## downed_option.py

**MOVE-08 Downed option** (spec #536, tickets #537 / #538; GLOSSARY.md **Downed option**). At every Down a player rolls one option and keeps to it until Active (`last_downed_time + RESPAWN_TICKS`); state is the transient `PlayerState.downed_plan` (`DownedPlan(option, spot, turn_cell, outbound, cover)`). Map-less rounds: inert.

- **Stay hidden** (`STAY_HIDDEN`): `is_hiding = True` for the whole Down (the action roll does not clear it while the plan is live). Since MECH-23 its hide is the walking hide (`hiding.py`, below): the player walks off the Down cell, out of the sight of the enemies it remembers. Hiding carries no miss chance.
- **Shuffle to cover** (`SHUFFLE_TO_COVER`): the nearest cell by walking, within `SHUFFLE_MAX_FEET` (5 ft), that no remembered enemy (`_known_enemies_from_memory`, tick domain) can see (`MapContext.can_see`); ties by (row, col). No remembered enemy, no such cell, or already in cover ⇒ Stay hidden. Re-picked from the current cell when a remembered enemy can now see the cover (none ⇒ Stay hidden there).
- **Make a trail** (`MAKE_A_TRAIL`): walk to a turn cell `TRAIL_FEET` (10 ft) away by walking (the farthest reachable within it when none is that far), then back to the spot, so a following enemy becomes a MECH-10 Chaser. Turn-cell tie-break: farthest from the tagger by walking, then straight line, then (row, col). Allowed only when the tagger is more than `TAGGER_MIN_FEET` (10 ft) away by walking (no tagger counts as allowed).

**In view (MOVE-10).** The option gives way to getting out of sight: a player with a live plan who is Taggable (or on Stay hidden, at any time) and stands where an enemy it takes to be Active can see it walks to `flee_cell`, re-chosen every tick. The plan then becomes the walk to that cover (`SHUFFLE_TO_COVER`, `plan.cover`), so out of sight the player holds it instead of trailing back to a spot in view.

- `flee_cell(player, tick, movement_ctx)`: None with no watcher. The watchers are the fresh remembered enemies whose remembered cell sees the player, less those last seen not Active under `RESPAWN_TICKS` ago. Of the cells within `FLEE_MAX_FEET` (40 ft) by walking that no remembered enemy sees, the minimum of `(closes on the nearest watcher, walk, -gap to it, cell)`; with none, the cell farthest from the nearest watcher, never the player's own, so a cornered player still moves. No RNG.
- `flee(player, tick, movement_ctx)`: `flee_cell` as the goal, writing the plan and dropping the hide. Callers: `downed_goal`; `BatchSimulator._hide_goal`, when the walking hide would keep a cell in view; and `choose_goal_cell` step 1 (through `downed_goal`), when a Downed visitor's goal is its own cell. A Resupply starts no plan, so a resupplied player is not covered unless it rolled a trail.
- The player only knows what it remembers: an enemy who steps into view after this tick's sightings is fled from the next tick.

### Downed option formula (tunable)

One `random.random()` draw at the Down over the normalised weights, in the order stay, shuffle, trail:

```
stay    = STAY_BASE_WEIGHT (20) x (1.5 - p) x (1.5 - (speed + stamina) / 200)   # 5 .. 45
shuffle = SHUFFLE_WEIGHT (50)
trail   = TRAIL_WEIGHT (30) if allowed else 0
```

`p` is the Down cell's sight-line rank, `MapContext.los_rank(cell)`: the share of the other cells with a lower `cell_los_counts` value (0 = most hidden, 1 = most open). A Shuffle that resolves to no cover becomes Stay hidden after the roll (no second draw). After a **Resupply**, `RESUPPLY_TRAIL_CHANCE` (0.25) to Make a trail, drawn only when no enemy is within `TAGGER_MIN_FEET` by walking (the trail runs away from the nearest enemy and returns to the resupply cell); a combo Resupply rolls once (`PlayerState.resupply_rolled_at`). Every constant lives at the top of `downed_option.py`; distances are feet, turned into squares by `MapContext.squares`.

- `choose_downed_option(player, tagger, tick, ctx)` — from `record_down` (which first clears `is_hiding`); `tagger` is the Tag / Missile shooter or the Nuke's Commander (`record_down(..., tagger=...)`). A Reset-window Down rolls afresh from the new cell.
- `choose_resupply_trail(player, tick, ctx)` — from `combat._reset_resupplied`, after the stamp; clears any stale plan first.
- `downed_goal(player, tick, movement_ctx)` — read by `choose_goal_cell` as step **1a** (after step 0's nuke reaction and step 1's Resupply visit goal, before 1b, the MOVE-04 commitment and steps 2-4). At Active it clears the plan and the commitment and returns None.
- `plan_is_live(player, tick)` / `active_before_nuke(player)` — step 0's nuke reaction overrides a live plan only when `last_downed_time + RESPAWN_TICKS <= nuke_detonates_at - 1` (`round_loop._apply_nuke_reaction_flags` stores the earliest detonation tick on each target player).
- **Stationary while Downed:** while the plan is live, hold / `capture_base` rolls do not freeze the player, Stay hidden's hide walks (MECH-23, `hiding.py`), and `BatchSimulator._apply_hide` does not set `is_hiding` for a moving option. **`overrides_stay_hidden(player, tick, all_alive)`** lets the nuke-cancel exception, or decision 14's critical-resource seek (a non-support at 30% lives or shots or fewer with that support alive), pull a Stay hidden player out. Since CAL-03c (#591) the walk is the player's Resupply visit goal, which goes on through a Down: `_advance_player` drops the hide and runs goal selection. A resupply trail also drops a pre-Resupply hide.
- **`ArenaMap` is registered in Django admin** (`core/admin.py`) so `feet_per_pixel` can be set.

Measured on Syracuse (4 seeded rounds, PLAN.md MOVE-08 round 5): Downs that move off 27% (from ~5%), options 73% Stay / 3% Shuffle / 23% Trail; cover within 5 ft is rare on Syracuse's long sight lines.

**Tests:** `matches/tests/test_downed_option.py` — the formula, each option, `TestInView` (MOVE-10), the overrides, the resupply roll, the Stationary rules, `TestFeetScale` at 5 ft a square, engine wiring, and seeded Syracuse rounds (more than 20% of Downs move off).

## hiding.py

**MECH-23 the walking hide** (spec #606, ticket #607; GLOSSARY.md **Hide**). Hiding is movement, not a frozen cell: a hiding player walks up to `HIDE_MAX_FEET` (15 ft, `MapContext.squares`) to a cell no enemy it remembers can see, preferring a cell few places can see, and holds it. When a remembered enemy can see that cell again, the next tick's goal is another cell and it walks again. The same hide runs for the Action `hide`, the Downed option Stay hidden and the arming Commander (`nuke_arming.HIDE_WHILE_ARMING`). Pure: no Django, no RNG.

- **`hide_cell(player, tick, movement_ctx) -> (row, col)`** — the watchers are the remembered enemies' cells, read as Shuffle to cover reads them (`downed_option.remembered_enemy_cells`, so `_known_enemies_from_memory` with the staleness table). No watchers: the own cell. Otherwise the candidates are every cell within the reach by `walk_distances` (own cell included), and the winner is the minimum of `(watchers that see it, los_rank, walking distance, (row, col))`: out of sight first, then the lowest `los_rank`, then the nearer; with none out of sight, the fewest watchers.
- **`holds_in_place(player, all_alive, movement_ctx) -> bool`** — True when the hider stays on its cell without searching: (a) its Resupply visit is in `wait` or `at`; or (b) it is a Medic or Ammo and a teammate's visit in `at` sees it (`resupply_visit.sees`). So CAL-04's visits still meet. `BatchSimulator._hide_goal` skips it while a Downed plan is live (decision 18a): a Downed Stay hidden player always walks out of sight.
- **`BatchSimulator._advance_player` / `_hide_goal`** — a hiding player (outside the `overrides_stay_hidden` pull-out) stays put when `holds_in_place`, else takes `hide_cell` as this tick's goal in place of `choose_goal_cell`, and Advances there at normal speed (an `only_move` roll does not double it). The goal is recomputed every tick, outside MOVE-04's Goal commitment. At Active it clears the Downed plan and the committed goal, as `downed_goal` does on the path it skips. `hold` and `capture_base` stay Stationary.

**Tests:** `matches/tests/test_hiding.py` — every `hide_cell` ordering rule, the 15 ft reach at 5 ft a square, staleness, one `holds_in_place` fixture per condition, and `_advance_player` (walks, holds, walks again when seen, normal speed, Stay hidden, the Active clear, the arming Commander). Serial == parallel on a walled map where players hide: `test_batch_sim.py::TestMech23HidingDeterminism`.

## sighting.py

**MECH-18 the Re-sighting** (GLOSSARY.md **Re-sighting**). `sighting_attempts(all_alive, tick, movement_ctx, busy) -> list[dict]` runs once a tick in `_simulate_round`, after the Advances and `_collect_overwatch_attempts`, and its attempts join `tag_attempts` as ordinary `initial` Shots (Reaction and Follow-up included). Map rounds only.

- **Trigger:** an enemy in the player's sight now and not after the last tick's Advances (`PlayerState.enemies_in_sight`), with a memory entry inside the staleness table. Someone never seen or called out is no Re-sighting.
- **Chance:** one `random.random() * 100 < player_awareness` roll per player with a target. `mechanics.choose_tag_target` picks among the enemies just back in sight, so the Taggable, Follow rule and target-priority rules hold. No target, no RNG.
- **Who:** Active, with Shots, not Holding (its Overwatch fires), and not in `busy`: a plan this tick in `entrypoints._BUSY_PLANS`, or a live Lock of its own, which a Shot would end.
- **Waiting:** a Re-sighting lasts its tick, fired or not, except that a player on shot cooldown, or whose sprint made it miss the sight (`pace.misses_sightings`), gets it again next tick if the enemy is still there.
- **The Medic is passed over (CAL-09):** `mechanics.medic_passed_over(player, enemies, target, second)` is True when *target* is a Medic and another Active enemy is in the player's sight. The Re-sighting then fires at nobody, and `retag_attempts` leaves that Medic too. A Medic alone in sight is shot at as before.
- `REENGAGE = False` turns it off and draws nothing.

**Tests:** `matches/tests/test_sighting.py`; the Medic rule in `test_life_loss.py`.

## field_of_view.py

**MECH-27 the Field of view** and **MECH-22** (GLOSSARY.md **Field of view**, **Heading**, **Spotting**). Map rounds only; `FIELD_OF_VIEW = False` turns all of it off and draws nothing. Line of sight (`can_see`, `_get_los_targets`) is unchanged: this module decides which of the enemies in sight a player has noticed.

- **State** on `PlayerState`: `heading` (whole degrees on the map's image, 0 right, 90 down; None until the first tick ends, which means all round), `facing_until`, `looked_from`, `spotted`, `in_view_ticks`, `heading_trail`. A person's slot (`is_live`) always sees all round.
- **`turn(player, tick, ctx)`**, once a tick after the Advances, no RNG: for `FACE_TICKS` (3) the enemy it shot at or was hit by (`face`, from `resolve_shot`); else the way it walked; standing still, the freshest remembered enemy, or `MapContext.open_side` of its cell.
- **`spot(player, in_sight, ctx)`**, in the memory update: teammates always; an enemy inside the `CONE_DEGREES` (110) cone, within `CLOSE_FEET` (3), already spotted, or caught by a glance (`GLANCE_CHANCE` 0.3 x player_awareness / 100 a tick, one roll per unnoticed enemy). Spotted lasts while the enemy is in sight.
- **What needs a spotted enemy**: memory, `choose_tag_target`, the missile, the Early shot, the idle trade (`combat._spotted_targets`), the Re-sighting and the Re-tag. A Holder's Overwatch needs the crossing inside its cone.
- **`reaction_share`**: an attacker the defender had not spotted gets 0.5 (Hit) or 0.25 (Miss) of the Reaction chance.
- **`trade_attempts`** (MECH-22), after the Re-tags: an Active player not already busy, holding or hiding shoots at an Active enemy in its cone with the chance `TRADE_RAMP` by ticks in a row in the cone (0.1, 0.3, then 0.5 a tick), times 1 - `skill.hesitation_chance`, and `IDLE_TRADE_RATE` for a support.
- **`heading_trail`** keeps turns of `TRAIL_STEP` (15) degrees or more; `flush_to_db` saves it as `GameRound.headings_json` at `full` fidelity, for the Playback map's cones.

**Tests:** `matches/tests/test_field_of_view.py`; serial == parallel: `test_batch_sim.py::TestMech27FieldOfViewDeterminism`.

## locks.py

**MECH-28 the locker** (GLOSSARY.md **Lock**, **Reset window**). Map rounds only; `LOCK_LIKE_PLAYERS = False` turns all of it off with no RNG drawn. A map-less round Locks as it did.

- **`lock_target(targets, tick, movement_ctx)`**, for a `missile_player` roll in `plan_action`: a random target in its Reset window; with only Active ones in sight, one of them with `ACTIVE_LOCK_CHANCE` (0.3), else nothing.
- **`keeps(locker, target, tick, movement_ctx)`** sets `PendingMissileLock.kept` at the start: the target is in its Reset window and the locker is no person (`is_live`).
- **`aims(player, ctx)`**: a player holding a kept Lock plans nothing else (unless it is Locked itself), skips its Advance and fires no Shot of any kind: `resolve_shot` and `resolve_early_shot` return before their first draw. The Lock still ends on a Down, a Dodge or lost sight.
- **`sight_step(player, target, reach, movement_ctx)`**: after the Advances, `BatchSimulator._follow_aim` walks a locker who lost sight of its target to the nearest cell within `FOLLOW_SECONDS` (0.5) that sees it again.
- The pull toward a Missile is `missile_gain` on a map (Commander 20, Heavy 5) and `map_less_missile_gain` (26, 14) without one (`weights._apply_missile_incentive`).

**Tests:** `matches/tests/test_locks.py`; serial == parallel: `test_batch_sim.py::TestMech28LocksDeterminism`.

## retag.py

**MECH-09 the Re-tag** (GLOSSARY.md **Re-tag**, **Same-target rule**). Map rounds only; `RETAG = False` turns both parts off and draws nothing. Both need a memory entry of the enemy no older than its current Down (`_saw_down`), `not mechanics.same_target_barred` and `follow_rule.may_tag`.

- **`retag_attempts(all_alive, tick, movement_ctx, busy) -> list[dict]`** runs once a tick in `_simulate_round`, right after `sighting_attempts`; `busy` also holds everyone already firing this tick. An Active player with Shots and an enemy in sight in its **Reset window** makes one `random.random() * 100 < player_awareness` roll per Down (`PlayerState.retag_rolls`), at the first tick its gun has cooled. Any Role, Holding players included. No target, no RNG.
- **`retag_goal(player, all_alive, movement_ctx, tick) -> cell | None`** is step **1b2** of `choose_goal_cell` (after the score broadcast, before the Base goal and the committed goal, which it clears). `GOAL_ROLES` (Commander, Heavy, Scout) only. The player stays when it sees the remembered cell, else walks to the nearest cell that sees it, if its speed gets it there before the enemy is Active. It gives up when it sees the cell empty, and past `MAX_RESETS = 1` Reset Down in a row (`down_chain_count`; 3 until CAL-11). **CAL-11:** each player decides once a Down whether it goes, with `GOAL_CHANCE` (0.5), one `random.random()` the first time that Down is a candidate (`_goes`, kept in `PlayerState.retag_goes`). With everybody going, whole teams stood guard over one Reset player and skirmishes were too one-sided.
- **The Same-target rule**, `mechanics.same_target_barred(player, target, tick)`: `player.last_tagged_id` is the target and `target.last_hit_by` is the player, while the target is not Active. A Tag, a missile and a Resupply set both fields; a Base capture sets the first. In 164 Internationals event logs 6 of 17,790 Reset Tags break it.

**Tests:** `matches/tests/test_retag.py`; serial == parallel: `test_batch_sim.py::TestMech09RetagDeterminism`.

## hunt.py

**CAL-10 the Hunt** (GLOSSARY.md **Hunt**). `hunt_goal(player, all_alive, movement_ctx, tick) -> cell | None` is step **1d** of `choose_goal_cell`: after the Commander's Base goal (1c), before the committed goal, which it clears. Tick-domain map rounds only; it sets only the goal, so Actions, visits, the Downed option and the Re-tag stay as they were.

- **When** (`hunting`): the enemy team has 1 to `HUNT_LEFT` (2) players left. `HUNT_ROLES` (Commander, Heavy, Scout) with Shots. `HUNT_LEFT = 0` turns it off and draws nothing.
- **Shared sightings** (`newest_sighting`): the newest memory entry of a living enemy that any living teammate holds, at most `HUNT_SIGHTING_TICKS` (60) old whatever the Role, so longer than the 30 a Commander or Scout entry lasts elsewhere. Enemies the player Chased are left out. The hunter walks to that cell.
- **The sweep** (`_sweep_cell`): a hunter who sees that cell without the enemy (`PlayerState.hunt_empty`) walks to random cells within `HUNT_SWEEP_FEET` (40) of it, until a newer sighting; with no sighting, to random cells anywhere on the floor. It keeps each cell (`PlayerState.hunt_cell`) until it gets there. One `random.choice` per cell, the only RNG.

**Tests:** `matches/tests/test_hunt.py`.

## board_flip.py

**MECH-25 the Board flip** (spec #617; GLOSSARY.md **Tag streak**, **Board flip**). A Medic Tagged three times in a row slips across the arena out of the remembered enemies' sight, stays a while, then the normal rules take it back. Its Ammo comes along on the existing Ammo leash; the Ammo never flips. MECH-26c: a streak may start a **Base run** instead (`base_run.streak_roll`, see `base_run.py` below), the one draw a flip start can make; otherwise pure: no Django. State on `PlayerState`: `tag_streak` (the streak's ticks), `flip` (a `Flip`: `from_cell`, `target` None while pending, `started`, `arrived`, `to_target` walk distances from the target) and `flips_started`.

- **`note_tag(defender, tick)`** — the Tag streak, called by `shot.resolve_shot` right after `times_tagged` goes up, before `record_down`. Counts only a Tag on the Medic while Active, with no flip pending and `flips_started < MAX_FLIPS_PER_ROUND` (3); hiding or pinned by a visit does not matter. The streak continues when the previous Tag is at most `TAG_STREAK_GAP_TICKS` (60) earlier, else restarts. The third Tag (`TAG_STREAK_LENGTH`) makes the flip pending when the Medic has no flip (a started one ends only through `end_flip`, so a streak completed during it waits); the streak is kept until the flip starts (or a streak Base run starts in its place, MECH-26c). With 1 shield, that Tag is also a Down, so the flip waits for the Medic's next Active tick.
- **`tick_flip(player, tick, ctx, events)`** — in `BatchSimulator._advance_player`, first, while the player is Active and placed. Pending: first `base_run.streak_roll` (MECH-26c): a live Base run blocks the flip (the pending flip clears), and a streak run started in its place clears the flip and the streak; otherwise `flip_cell`; None clears the flip and keeps the streak (the next Tag in the window retries); else it sets the target once, clears the streak, counts `flips_started` and writes `events.board_flip`. Started: standing on the target is the arrival; not arrived more than `FLIP_ARRIVE_TICKS` (60) after the start ends it (`not_arrived`); more than `FLIP_STAY_TICKS` (120) after arriving ends it (`stayed`). While crossing and no Downed plan is live, `_advance_player` clears `is_hiding` and `is_holding`, so the Medic walks (and `holds_in_place` does not pin it); after arrival the normal hide and Hold rules apply at the new spot.
- **`flip_cell(player, tick, ctx, from_cell)`** — cells at least `FLIP_MIN_SQUARES` (40) walk away, not in the enemy base's zone (`map_context.zone_from_cell`), seen by no watcher; the minimum of `(-Manhattan to the nearest watcher, los_rank, walk, cell)`. Watchers are `remembered_enemy_cells`, or `[from_cell]` with none.
- **`flip_goal(player, tick, ctx)`** — `choose_goal_cell` returns it for a started flip right after the Join rule (so a live Downed plan and Join beat it; it beats link return, call-outs, the commitment and the Mode goal, the Medic's back included; a pending flip changes nothing). Crossing with remembered enemies: among the cells within `FLIP_CROSS_FEET` (15 ft) walk no remembered enemy sees, the minimum of `(to_target, walk, cell)`; the target itself after arrival, with no remembered enemy, or when no cell beats the Medic's own.
- **`end_on_down(player, tick)`** — from `record_down`, before the Downed option: an Elimination ends any flip (`eliminated`), another Down a started one (`down`); a pending flip survives a Down. **`end_flip(player, tick, reason)`** is the one ending path (`FLIP_END_REASONS`; anything else raises `ValueError`), which `round_probe` wraps. A flip open at round end just ends with the Round.

**Tests:** `matches/tests/test_board_flip.py` — one `note_tag` fixture per condition, every ending and its off-by-one, `flip_cell`'s rules, `flip_goal`, the `choose_goal_cell` order, `_advance_player`, the event row, and seeded Syracuse rounds (flips happen, at most 3 per Medic, a Down ends one, the same seed twice, serial == parallel).

## base_run.py

**MECH-26 the Base run by the supports** (spec #623, tickets #624-#626; GLOSSARY.md **Base run**, **Mutual resupply**, **Tag streak**). A Medic or Ammo leaves its place to **Capture** every Base it has not taken, the farther first and the nearer on the way back, crossing out of the remembered enemies' sight as a Board flip does; then the Medic stays over there as a Board flip or the runner walks back to where it last saw its Heavy. Two triggers: the team's Commander fires a nuke, or a Medic **Tag streak**. Pure and Django-free; every roll draws from the module-level `random` the engine seeds per round. State: `PlayerState.base_run` (a `BaseRun`, None without one, per Round): `trigger` (`"nuke"` / `"streak"`), `bases` (the planned order), `started`, `stays`, `leg` / `leg_started` / `leg_target`, `taken`, `returning_to` / `return_started`, `nuker` / `detonation` / `cancelled`, the pair's `partner` (on the Medic) and `follow` / `lead` / `found_at` (on the Ammo), `pre_draw_at` / `return_draw`, `staging` / `staged_at`, `to_target`, `events` (the log the start row went to) and `ended`.

- **`run_order(player, ctx, window_ticks, start=None) -> list[str]`** — the bases the player has not destroyed that have range cells (the first neutral with a range, then the opposing base), farther first by walk from `start` (default its cell) to the nearest range cell. With a window and two bases the order flips when the farther range is more than `window_ticks x squares_per_tick` away. A Medic plans `max(1, final_shots // BASE_CAPTURE_SHOTS)` bases, none under 3 Shots. Empty unplaced or with no `base_sight_data`.
- **`start_on_nuke_fire(nuker, teammates, tick, detonation, ctx)`** — from the tick loop's dispatch as it schedules the `PendingNuke` (`ctx` the `RoundContext`). Eligible: the team's Medic and Ammo alive, placed, with no run, no started flip and a non-empty `run_order` (Downed or not). One team roll at `NUKE_RUN_CHANCE` (0.39) x the eligible's mean `game_awareness / 50`; with two eligible `BOTH_RUN_CHANCE` (0.8) sends both, else one 50/50; then one `stays` roll (`RUN_STAY_CHANCE` 0.5) shared by the run(s); a pair then draws `pre_draw_at` (`PRE_DRAW_MIN_TICKS`-`PRE_DRAW_MAX_TICKS`, 4-8 ticks before detonation). The leader (the Medic when it goes, else the lone Ammo, which never stays) plans a **staging cell** out of the remembered enemies' sight it can reach by detonation, with the least walk to the first leg; its legs start at detonation. A pair's Ammo gets a follower run. Starting a run clears `is_hiding`, `is_holding`, `hold_until` and the committed goal, and writes the start row.
- **`roll_own_start(player, tick, ctx, events, all_alive)`** (CAL-06) — in `BatchSimulator._advance_player`, once a tick: an Active placed player with a Base left sets out for it with chance `OWN_START_CHANCE[role]` a tick. The chance starts at `OWN_START_FIRST_SHARE[role]` of itself (CAL-15: all of it for a Commander, three quarters for a Scout, a twentieth for the others) and grows to its full value at `OWN_START_FULL_TICK` (1200, ten minutes; 480 until CAL-15). It is then multiplied by `score_push(player)` (CAL-15), from the last score broadcast the player heard: up to `1 + BEHIND_GAIN` (7 times; 5 until CAL-16) for the team behind and down to `1 - AHEAD_COST` (0.15; 0.3 until CAL-16) for the team ahead, in full from `SCORE_FULL_MARGIN` (5,000) points, 1.0 before the first broadcast or when tied. Both constants at 0 turn the score part off. A team with fewer players left than the enemy goes at least at `SHORT_GAIN` (15) times the full chance, whatever the score or the time (`players_push`, CAL-16). A Medic or Ammo starts an `"own"` run (no window, pair, staging or stay); a Commander (CAL-11), Heavy or Scout gets `PlayerState.base_trip`, read by `modes.base_goal`. No draw for anyone who cannot go.
- **`streak_roll(player, tick, ctx, events) -> bool`** (MECH-26c) — called by `board_flip._start_flip` before the flip cell is chosen. A live run blocks the flip (the pending flip clears; no draw). Otherwise one draw: under `STREAK_RUN_CHANCE` (0.07) with a non-empty `run_order(player, ctx, None)` it starts a `"streak"` run (its own `stays` roll; no window, no pair, no staging; legs from now; the Ammo comes on its existing leash), clears the flip and the streak and returns True, so no flip starts; else False and the flip goes on. A streak run started at tick T's Advance makes that Medic ineligible for a later nuke (the nuke dispatch of T runs before the Advance, so a nuke run started at T blocks a streak run in T's Advance instead).
- **`tick_base_run(player, tick, ctx, all_alive, events)`** — in `_advance_player`, after `tick_flip`, for a placed runner, Downed or not, from the tick after the start; while a run lives `_advance_player` clears `is_hiding` and `is_holding`. A nuke run in the fuse sets `cancelled` and starts the return when the nuker is eliminated or its nuke is no longer pending. Every planned base now destroyed moves the legs on (a capture mid-route counts; a leg's clock never starts before detonation); more than `RUN_LEG_ARRIVE_TICKS` (60) on one leg ends `not_arrived`. After the last leg a stays Medic with flips left, Active, with a `flip_cell` hands over to a started Board flip (`flips_started` up, a `board_flip` row) and ends `stayed`; otherwise `return_draw` is set and the return starts, to the cell in its memory for its own Heavy however stale, eliminated or not (an eliminated Heavy is read by its engine tag id `<team>_heavy`; none: it ends at once). Back within `RETURN_NEAR_SQUARES` (3, Manhattan) ends `returned`; more than `RETURN_ARRIVE_TICKS` (120) ends `not_arrived`; a cancelled run ends `nuke_cancelled` either way. The paired Ammo (follower) has no legs: it has found the Medic once within `PAIR_SQUARES` (4, Chebyshev) and in sight; the Medic's run ended by a Down or an Elimination ends it `partner_down`, by a stay `stayed`; the Medic's return (or another ending) starts its own return.
- **`base_run_goal(player, ctx, tick)`** — the follower: the Medic's cell until found, then the cell within `PAIR_SQUARES` of the Medic that sees it nearest the Medic's target. The leader: the staging cell in the fuse, then the current leg's nearest range cell, then the return cell, crossing as `flip_goal` does (within `RUN_CROSS_FEET`, 15 ft, the unseen cell with the least `(walk to target, walk, cell)`).
- **`tick_draws(tick, players, rctx)`** — once a tick after the Advance: a pair's pre-run draw at `pre_draw_at` and, with `return_draw`, its return draw. In reach (both Active and placed, the Ammo within `PAIR_SQUARES` of the Medic and seeing it), `_pair_draw` makes one draw: under `DRAW_AMMO_TO_MEDIC` (0.6) the Ammo Resupplies the Medic; under `+ DRAW_MUTUAL` (0.2) a **Mutual resupply**, both halves in the tick; else nothing; out of reach it is skipped. Each draw is spent either way. `_pair_draw` returns the outcome (`PAIR_DRAW_OUTCOMES`), which `round_probe` reads.
- **`end_base_run(player, tick, reason)`** — the one ending path (`BASE_RUN_END_REASONS`: `down`, `eliminated`, `not_arrived`, `nuke_cancelled`, `partner_down`, `stayed`, `returned`; anything else raises `ValueError`); it writes the end row, and `round_probe` wraps it. **`end_on_down(player, tick)`** — from `record_down`, after `board_flip.end_on_down`: an Elimination ends the run (`eliminated`), another Down too (`down`), except a Down in the start tick of a run started while Downed. **`is_running(player)`**.
- **Hooks.** `choose_goal_cell`: a runner skips the Ammo leash and CAL-03 rule 3 (a low Ammo walks to its Medic); a Downed or reset runner takes `base_run_goal` ahead of its Downed option, an Active one right after the flip rule; the enemy's nuke reaction still comes first. `plan_action`: an Active runner on a range cell of a base it can take, with `BASE_CAPTURE_SHOTS` Shots or as the Ammo, plans `capture_base`; a runner skips the Hold roll.

**Tests:** `matches/tests/test_base_run.py` — `run_order`'s rules, one eligibility fixture per condition, the team roll and the pick, staging, every ending and its off-by-one, the legs, the same tick (a run first ticked at T+1; a streak run makes the Medic ineligible for a nuke later in the tick), the goals and their order, the forced capture, the Hold skip, the pair (follower, reach, the draw split, the return draw), the streak (0.069 runs and 0.07 flips, the stays roll, no base left flips, a live run blocks a flip, the roll before the flip cell), and seeded Syracuse rounds (runs start as the Commander fires, the same seed twice, serial == parallel).

## shot.py

`resolve_shot(attacker, defender, tick, *, kind, ctx, chain_depth=0, aimed=False, crossed=False) -> ShotOutcome` is the **wide Shot resolver** — the single Shot → Hit → Tag → Down → Elimination ladder consumed by all four call-site `kind` s. Pure free function; sim_helpers imports only (`combat._elevation_hit_modifier`, `down.record_down`, `mechanics.cooldown_ticks`, `pending_events`, `round_context`); the MECH-06 side-effect helpers (`_check_medic_under_fire`, `_update_player_memory`, `_broadcast_communication`) are **lazy-imported** from `matches.simulation` at the hit-emit site to avoid a circular import. EventLog candidate retired the local `_actor_meta` / `_target_meta` / `_build_meta` / `_kind_extras` / `_emit_*` helpers — emits now route through `ctx.events.tag(...)` / `.miss(...)` / `.elimination(...)`; only the shot-specific `_elimination_action(kind)` (kind → action-string translation) and `_cooldown_ticks(player, tick)` (the seconds→ticks helper) remain private to shot.py.

**Public surface:**
- `SHOT_KIND_INITIAL = "initial"`, `SHOT_KIND_FOLLOW_UP = "follow_up"`, `SHOT_KIND_REACTION = "reaction"`, `SHOT_KIND_OVERWATCH = "overwatch"` — the four call-site kinds.
- `_VALID_KINDS = frozenset({...})` — module-private; asserted in `resolve_shot`.
- `_MAX_CHAIN_DEPTH = 2` — module-private; the follow-up chain cap.
- `ShotOutcome(hit: bool, downed: bool, eliminated: bool)` — `frozen=True` dataclass; returned by `resolve_shot`. `invalid` / `miss` both surface as `(False, False, False)`.
- `HIT_BASE = 61` — the hit roll's base (CAL-08; 49 from MECH-23 until then).
- `ROLE_HIT_BONUS` — CAL-14: what the defender's Role adds to the hit roll on a map (Commander +20, Ammo -12, Medic -8), read through `role_hit_bonus(defender, movement_ctx) -> int`: 0 without a map and for a person playing (`is_live`). No RNG.

**Replaces** the five inline copies of shot resolution that previously lived in `BatchSimulator._resolve_tag_attempts` (initial-tag + immediate-reaction + immediate-follow-up branches) and `_simulate_round` (queued `due_rx` + `due_fu` drains). Each call site now dispatches one line to `resolve_shot`; the immediate-vs-deferred distinction is handled by the resolver via shot-cooldown gating (`cd_ticks == 0` ⇒ recursive `resolve_shot` call; otherwise defer to `ctx.pending_followups` / `ctx.pending_reactions`).

**CAL-02a bug A (2026-11-08).** The deferred queues now fire: `_simulate_round` drains `ctx.pending_reactions` / `ctx.pending_followups` by filtering those same lists in place, so a Reaction due at tick T resolves at the first tick at or after T and a Follow-up carries its chain depth (`test_batch_sim.TestQueuedShotsFire`). Until then the loop rebound its own copies and only a rapid-fire Scout, whose cooldown rounds to 0 ticks, ever made a deferred shot; a Reaction still never re-reacts and a Follow-up never chains past depth 2.

**10 phases** (per the seam contract):
1. **Validity gate.** `attacker.is_active_at(tick)` (**SM5-02**: a Downed pack fires nothing); `attacker.final_shots > 0 or role == "ammo"`; `defender.final_lives > 0` and `defender.is_taggable_at(tick)` (SM5-02: no Shot at a player in the **Not-targetable window**); `follow_rule.may_tag(attacker, defender, tick)` (**MECH-10**: no Shot by a Chaser at the player they Chased); and, for every kind but INITIAL, `not mechanics.same_target_barred(...)` (**MECH-09**; an INITIAL Shot against the rule is spent and always misses). **MECH-30** (`SIGHT_WHEN_IT_LANDS`): on a map round every kind but Overwatch also needs the target in sight when the Shot lands, because it was planned before the Advance; Overwatch checks its own sight. Else early return: no Shot consumed, no event, no counter. The gate sits here, not only in planning, so a queued Follow-up / Reaction, or a holder / target Downed earlier in the tick, is caught too. **MECH-21:** once the gate passes, every kind calls `combat.cancel_missile_lock(ctx, attacker, tick, "shot")`, so a trigger pull ends the shooter's own Lock with a `lock_cancelled` row before the Shot's `tag` / `miss` row. A refused Shot holds the Lock.
2. **(Retired by MECH-23.)** The flat 50% miss on a hider (`defender.is_hiding and random.random() > 0.5`) is gone with its `miss` row: a hider is shot like anyone else and is protected only by being out of sight. A Shot at a hider draws the same RNG as one at a non-hider.
3. **Hit roll.** `random.randint(1, 100) < clamp(int((HIT_BASE + acc - surv + skill_edge + role_hit_bonus) * elev_mod * stamina_modifier), 10, 95)` (CAL-07: `skill.skill_edge(attacker, defender)`, see `skill.py`), `HIT_BASE` = 61 (CAL-08; 49 from MECH-23 decisions 13 and 16; was 70 while the 50% miss on a hider supplied most misses).
4. **Kind-specific counter.** FOLLOW_UP ⇒ `follow_up_shots += 1`; REACTION ⇒ `reaction_shots += 1`; INITIAL / OVERWATCH ⇒ no counter.
5. **`final_shots` decrement** — uniform across all kinds; skipped for Ammo (behaviour change — pre-refactor the initial-tag hit/miss branches decremented even for Ammo).
6. **Stamp `last_shot_time = tick`.**
7. **On hit.** Counter cascade (`tags_made`, `medic_hits` if defender is Medic, `final_special += 1` if attacker isn't Heavy, `+100`/`−20` points, `last_tagged_id`, `times_tagged`, `times_tagged_in_reset_window`, `shields -= shot_power`). On Down (`shields == 0`): if defender is a Commander mid-fuse clear `special_active_until`, decrement `final_lives`, call `record_down`, reset shields to `max_shields`, and on Elimination (`final_lives == 0`) stamp `was_eliminated_at` + emit `elimination` event with `elimination_action ∈ {"tag", "follow_up_tag", "reaction"}` (OVERWATCH maps to `"tag"`). Emit `tag` event with kind metadata flags (`is_follow_up` + `chain` / `is_reaction` / `overwatch` / no extra for INITIAL). MECH-06 side effects on hit: medic-under-fire alert if defender is Medic, memory update + communication broadcast.
8. **On miss.** `shots_missed += 1`; emit `miss` event with kind metadata flags.
9. **Schedule reaction** (Phase 9). Only fired for INITIAL / OVERWATCH (`SHOT_KIND_REACTION` never re-reacts; FOLLOW_UP doesn't provoke reactions per the pre-refactor behaviour). `defender.player_awareness >= random.randint(0, 100)` ⇒ react. `cd_ticks == 0` ⇒ recursive `resolve_shot(..., kind=SHOT_KIND_REACTION)`; else defer via `PendingReaction`.
10. **Schedule follow-up** (Phase 10). Fired on a non-downing hit, when `kind != SHOT_KIND_REACTION`, and when `chain_depth < _MAX_CHAIN_DEPTH`. `defender.player_awareness < random.randint(0, 100)` ⇒ chain. `cd_ticks == 0` ⇒ recursive `resolve_shot(..., kind=SHOT_KIND_FOLLOW_UP, chain_depth=next)`; else defer via `PendingFollowup`.

**The Crossed shot (CAL-11, GLOSSARY.md).** After phase 10, a player this Shot just Downed fires back in the same tick with `CROSSED_SHOT_CHANCE` (0.3): `resolve_shot(defender, attacker, kind=SHOT_KIND_REACTION, crossed=True)`, which skips the Active test only and is never crossed itself. `_can_cross` reads the defender before the Hit: a map round, Active, its gun ready, Shots left (or an Ammo), the attacker spotted, and not a person (`is_live`). In the real logs 7% of Downs are answered by the Downed player within 0.15 s. Tests: `matches/tests/test_crossed_shot.py`.

**`resolve_early_shot(attacker, defender, tick, ctx) -> bool` (MECH-08).** An **Early shot** (GLOSSARY.md): it spends a Shot (not an Ammo's), stamps `last_shot_time`, adds one to `shots_missed`, ends the shooter's own Lock and writes a `miss` row with `early=True`. No hit roll, Reaction or Follow-up. False, and nothing spent, when the shooter is not Active or has no Shots, or the defender is out. `combat._early_shot_target` picks the target; the constants are in `engagement.py`.

**Overwatch attempts (SM5-02).** `BatchSimulator._collect_overwatch_attempts` already kept only Active, Taggable holders; it now also skips a mover that is not Taggable, so a Downed enemy crossing a holder's Line of sight draws no attempt. The Phase 1 gate still catches a holder Downed earlier in the same tick (the holder pool is built once per tick). **MECH-10:** it also skips a mover the holder Chased (`follow_rule.may_tag`), before the one-shot-a-tick dedupe, so that mover does not use up the holder's shot for a legal one.

**Behaviour changes folded into the pending re-baseline.** The two uniform-policy changes above (hide roll, Ammo decrement) plus the one-pass-per-shot RNG interleaving deliberately shift seeded outcomes. Internal SIM-07 / SIM-08 contract (same seed + Orientation + rosters + map ⇒ identical game, serial == parallel, faithful Replay) holds in form. Drift folds into the **already-pending post-MOVE-01 Score Calibration re-baseline** — no new obligation. One calibration-sensitive test (`test_strong_team_winpct_not_diluted_by_alternation` in `test_batch_sim.py`) had its strong-team-win% threshold dropped from 58% to 55% to absorb the drift.

**Private helpers.** `_actor_meta` / `_target_meta` / `_build_meta` (event-metadata builders, mirror `simulation` byte-for-byte; consolidation pending in the EventLog candidate); `_kind_extras(kind, chain_depth)` (kind metadata flags); `_elimination_action(kind)` (the `elimination_action` string); `_emit_tag` / `_emit_miss` / `_emit_elimination` (event-dict appenders); `_cooldown_ticks` (an alias of `mechanics.cooldown_ticks`, the one seconds → ticks conversion shared with `plan_action` and the Overwatch gate since the CAL-02 review); `_maybe_schedule_reaction` / `_maybe_schedule_followup` (Phases 9–10).

**Tests:** `matches/tests/test_shot_resolver.py` — pure-unit tests across 9 classes (`TestResolveShotInitial`, `TestResolveShotActiveGate` (SM5-02), `TestResolveShotAmmoUniformity`, `TestResolveShotHideUniformity`, `TestResolveShotFollowUp`, `TestResolveShotReaction`, `TestResolveShotOverwatch`, `TestResolveShotDownChain`, `TestResolveShotSpecialPoints`) covering every phase × every kind. RNG patched via `matches.sim_helpers.shot.random.randint` / `.random` for deterministic control. No DB required.

## skill.py

**CAL-07 Skill rating** ([ADR-0053](../../adr/0053-every-skill-area-counts-in-the-hit-roll.md)). Pure, Django-free.

- `SKILL_AREAS`: each skill area's share and stats, from Kodama's talk (`docs/lfstats-import.md`): awareness 0.35, positioning 0.25, physical 0.15, adaptability 0.10, communication 0.10, mechanical 0.05.
- `skill_rating(player) -> float`: the area averages weighted by those shares, 0-100. A stat the player does not carry counts as 50.
- `skill_edge(attacker, defender) -> float`: `SKILL_WEIGHT` x the rating gap, added to the hit chance in `shot.py`. Equal ratings add nothing. No RNG.

**CAL-08: better players do more** ([ADR-0054](../../adr/0054-better-players-do-more.md)). At a rating of 50 each gives its base value.

- `hesitates(player) -> bool`: one draw against `hesitation_chance` (per Role in `HESITATION`, 0 to `HESITATION_MAX`). A player who hesitates plans no Tag this roll: `combat.plan_action`'s `tag_player` branch and `_idle_trade`. Early, Reaction, Follow-up and Overwatch Shots are not affected.
- `missile_weight(player, base) -> int`: the Commander's and Heavy's `missile_gain` (20 and 5 on a map, 26 and 14 without one), doubled for each `MISSILE_DOUBLING` (7) points of rating above 50 and halved for each 7 below.
- `medic_hunt_chance(player) -> float`: with an Active enemy Medic in sight, the chance `mechanics.choose_tag_target` picks it over everyone else. The draw is made only when such a Medic is in sight.

**Tests:** `matches/tests/test_skill.py`; the hit roll in `test_shot_resolver.py::TestHitBase`.

## player_state.py

`PlayerState` is an in-memory dataclass that mirrors the `PlayerRoundState` ORM model. `BatchSimulator` uses it instead of DB objects so the tick loop never touches the ORM (round runs in ~200 ms with the current MOVE-01..04 / MECH-01..06 mechanics, BS-1).

### Key fields

| Field | Purpose |
|-------|---------|
| `tag_id` | Unique string per player per round (`"red_commander"`, `"blue_scout_1"`) |
| `final_lives / final_shots / final_special / final_missiles` | Current resource levels (decremented during simulation) |
| `shields` | Current shield count; hits decrement this; reaching 0 costs a life and resets to `max_shields` |
| `last_downed_time` | Tick at which the player last lost a life; drives the `RESPAWN_TICKS=16` respawn cooldown |
| `was_eliminated_at` | Tick of final elimination; `1801` (`SURVIVED_SENTINEL`) means survived the round (was `901` pre-TIME-01) |
| `special_active_until` | Tick until which the scout's rapid-fire (or commander's shield) special is active |
| `nuke_sp_threshold` | **CAL #558 (2026-11-07)** transient `int \| None`, **no DB column**: the SP threshold drawn for the Commander's next nuke by `nuke_arming.banked_enough` (20 plus a bank from the real SP-at-activation table); `None` until drawn and again once the nuke fires (`nuke_arming.fuse_lit`, from `_use_special`) |
| `nuke_resupplyable` | **CAL #558 (2026-11-07)** transient `bool`, **no DB column**: this nuke's slip roll, made by `nuke_arming.fuse_lit` with `RESUPPLY_WHILE_ARMING_CHANCE`; True means the Commander's supports may still resupply it while the fuse runs |
| `link_left_at` | **CAL-03 (#588) rule 9** transient `int \| None`, **no DB column**: the tick the Ammo left its Medic (`support_survival.medic_with_ammo` turned False), None while with it; set and cleared by `combat._support_link`, read by `pathfinding._link_return_goal` |
| `leash_far_since` | **CAL-04c (#601)** transient `int \| None`, **no DB column**: the first plan the Ammo was more than `LEASH_SQUARES` from its memory's cell for its Medic, None within reach or with no remembered cell; set and cleared by `combat._support_link`, read by `pathfinding._leash_goal` |
| `visit` | **CAL-03 (#588) rule 6** transient `support_survival.Visit \| None` (frozen: `phase`, `started`, `arrived`, `goal`, `backline_done`), **no DB column**: the current Resupply visit, set by `resupply_visit.visit_step`; read by `support_survival.hold_allows`, `pathfinding.choose_goal_cell` and `combat._partner_follows` |
| `visit_next_tick` | **CAL-03 (#591) rule 6** transient `int`, default 0, **no DB column**: the earliest tick a new visit may start (`resupply_visit.end_visit` sets it `VISIT_COOLDOWN_TICKS` after a visit ends) |
| `backline_cell` | **CAL-03 (#591) rule 10** transient `tuple[int, int] \| None`, **no DB column**: a Commander's or Scout's last known backline position (`resupply_visit.update_backline`), the first leg of a visit's `go` phase |
| `support_callouts` | **CAL-03 (#591) rule 7** transient `list[support_survival.Callout]`, **no DB column**: a support's call-outs from teammates at 1-3 lives, freshest first |
| `status_calls`, `status_called`, `cover` | **MECH-14** transient, **no DB column**, managed by `teammates`: the last Status call heard from each teammate, the tick of the player's own last call, and the Cover it chose |
| `last_single` | **CAL-03 (#588)** transient `support_survival.LastSingle \| None`, **no DB column**: the kind (`lives` / `shots`), tick and supporter `tag_id_key` of the last Resupply received, `paired=True` once the other kind landed inside the double window; written by `combat.attempt_resupply`, read by `support_survival.double_window_open` |
| `last_shot_time` | Transient; set every time the player fires; used by `_shot_cooldown` to enforce shot-speed limits |
| `last_chosen_action` | Action chosen on the previous tick (`"tag_player"`, `"hide"`, etc.); read by `choose_goal_cell` to make movement action-aware (MAP-05) |
| `movement_trail` | **MOVE-01** transient list of compact `(start_cell, end_cell, timestamp)` Advance steps, appended by `_move_player_in_memory` only when the cell actually changed; **no DB column / no migration** — flushed to compact `GameEvent(event_type="movement")` rows by `_flush_to_db` only when a round is saved. Reconstructs the player's **Movement trail** (GLOSSARY.md); the per-Advance route is also persisted (see `movement_routes` below), while RES-04 occupancy still recomputes it at replay via deterministic A* `start → end` |
| `movement_routes` | Transient list appended **in lockstep** with `movement_trail` (one entry per Advance) holding the **exact cells the player walked** that Advance — `_last_step_cells`, i.e. the committed-route slice `astar_advance_cached` popped (excludes the start, ends at the end cell). **No DB column / no migration**; `_flush_to_db` writes it to each movement `GameEvent`'s `metadata["route"]` so the round-playback **map overlay** (see [`docs/agents/matches/round-views-and-analytics.md`](../../../docs/agents/matches/round-views-and-analytics.md) **M-1**) draws the TRUE path instead of re-deriving it with an independent per-Advance A* (which zig-zags). RES-04's `reconstruct_cell_occupancy` still reads the 3-tuple `movement_trail`, so it is unaffected |
| `_committed_goal` | **MOVE-04** transient steady-state Goal cell commitment ([ADR-0010](../../../docs/adr/0010-goal-commitment-via-tick-cadence-throttling.md), GLOSSARY.md **Goal commitment**). `Optional[tuple[tuple[int,int], bool, int]]`, **default `None`** — either `None` or a `(cell, from_action_driven, expires_at_tick)` 3-tuple: `cell` is the committed Goal cell, `from_action_driven` is `True` when the cell came from `_goal_from_action` (tag/missile/resupply target — clear on Down; MECH-23 removed its hide target) and `False` when it came from `_goal_from_role` / enemy-base default / `only_move`-driven (positioning intent — survives Down because the player keeps **Advancing** through the **Respawn cooldown**), `expires_at_tick` is `tick + GOAL_RECOMPUTE_PERIOD_TICKS` set per-player at recompute time (expiry-based phase staggers naturally — **not** a global `tick % N == 0`). **No DB column / no migration** (mirrors `_path_cache` / `movement_trail`); default `None` so it is never a required ctor arg and never crosses the parallel-worker process boundary. A fresh per-round `PlayerState` starts uncommitted. Only the steady-state positioning layer of `choose_goal_cell` (steps 2/3/4 — `_goal_from_action`, `_goal_from_role`, enemy-base default) reads/writes this slot; the reactive overrides (step 0 nuke-reaction, step 1 a Resupply visit's goal (CAL-03; was the critical-resource lives/shots ≤ 30% seek), step 1b score-broadcast `seek_medic`) bypass it and continue to fire every tick. **Force-recompute triggers** beyond cadence expiry: no prior commitment, Goal cell reached, leaving a hide or a hold (hide → not / hold → not), a reactive override firing this tick, **Down**/respawn iff `from_action_driven`. Parallels `_path_cache` (separate slot, separate invalidation policy: the route cache invalidates **iff a Goal commitment recompute changes the Goal cell** — re-picking the same cell leaves `_path_cache` untouched) |
| `_path_cache` | **MOVE-02** transient goal-keyed A* route cache ([ADR-0008](../../../docs/adr/0008-path-commitment-via-goal-keyed-cache.md), GLOSSARY.md **Path commitment**). `Optional[tuple]`, **default `None`** — either `None` or a `(cached_goal, remaining_cells, anchor)` 3-tuple: `remaining_cells` is the route still to walk, `anchor` is the cell the previous re-step left the player on (used to detect off-route displacement; a legacy 2-tuple with no anchor is tolerated for hand-built test caches). **No DB column / no migration** (mirrors `movement_trail`); default `None` so it is never a required ctor arg and never crosses the parallel-worker process boundary. A fresh per-round `PlayerState` starts uncached (effectively "cleared at round start"); cleared back to `None` at every tag / follow-up / reaction / missile / nuke life-loss site via the shared `BatchSimulator._record_down(player, second)` helper (knocked off-path → recompute). Managed by `pathfinding.astar_advance_cached` |
| `is_holding` | **MOVE-03** transient bool, **default `False`** (mirrors `is_hiding`; **no DB column / no migration**). Set `True` on a `hold` Action roll — the player is in **Overwatch** (GLOSSARY.md) and **Stationary** (joins `capture_base` in the `_advance_player` predicate, no **Advance**; a hider walks since MECH-23). On a map round it lasts until `hold_until` or an early end (**MECH-17**, under `plan_action`). On a map-less round it **carries over**: stays `True` until a non-`hold` Action is rolled. Either way a Down/respawn force-clears it via `down.record_down` (same hook that drops `_path_cache`, so every life-loss site is covered structurally). [ADR-0009](../../../docs/adr/0009-hold-overwatch.md) |
| `hold_until` | **MECH-17** transient `int \| None`, **default `None`**: the tick a map-round Hold ends (roll + `HOLD_TICKS`). Never set on a map-less round |
| `_last_step_cells` | **MOVE-03** transient `list[tuple[int,int]]` (default empty), **no DB column / no migration**. Populated each move tick by `pathfinding.astar_advance_cached` with the committed-route cells it popped this tick (the player's traversed cells this Advance); consumed by the `BatchSimulator` Overwatch resolution step to test whether a mover's traversal crossed any **Hold**ing player's **Line of sight** (the "moved *through* LoS in one Advance" guarantee — the exact intermediate route is otherwise discarded by MOVE-01). Read-only signal; consuming it uses **no RNG**. [ADR-0009](../../../docs/adr/0009-hold-overwatch.md) / [ADR-0008](../../../docs/adr/0008-path-commitment-via-goal-keyed-cache.md) |
| `down_chain_count` | **RV-02** transient `int`, **default `0`**, **no DB column / no migration** — the **Medic reset chain** counter (GLOSSARY.md). Incremented in `BatchSimulator._record_down` (the static→instance chokepoint) **before** stamping `last_downed_time` when `not is_active_at(second)` (i.e. the player is re-**Down**ed before recovery); fires a one-shot `medic_reset` `GameEvent` when it reaches 2 for a `medic`; reset to `0` in the per-tick active-accounting branch (player recovered). Consumed only for the `medic_reset` highlight — no RNG, no mechanics effect |

### Uptime breakdown fields

Accumulated each tick by the simulation loop (not stored in the DB):

- `ticks_active` — player is alive and fully active
- `ticks_reset_window` — taggable-but-not-"active" portion of the respawn cooldown after a life loss
- `ticks_not_targetable` — untargetable (in-transit) portion immediately after a life loss

(TIME-01 rename from `seconds_*`; values are now ticks.) Dead time (after elimination) is derived at report time as `1800 - was_eliminated_at`. The four together (`ticks_active + ticks_reset_window + ticks_not_targetable + dead-time`) reconcile to exactly 1800 ticks per player.

### Player stat fields

Baked from `Player.stat_for_simulation(<stat>, role)` at construction (no per-tick ORM): `accuracy`, `survival`, `player_awareness`, `game_awareness`, `resource_awareness`, `decision_making`, `stamina`, `special_usage`, `resupply_efficiency`, `resupply_synergy`, `teamwork`, `communication`, **`speed`** (default 50; top speed `pathfinding.feet_per_second` = 5-10 ft/s, turned into squares a tick by the map's scale — MOVE-08, replacing STAT-03's cells per tick), **`flexibility`** (default 50; MECH-24, the Dodge chance `flexibility / 2`%, read by `combat.resolve_dodge`). The full set is enumerated in `simulation._SIMULATION_STATS`, which the parallel `_precompute_roster` path must keep in sync with every stat `_make_players` reads (a missing entry → worker `KeyError` only under `--workers > 1`; regression: `test_batch_sim.py::TestPrecomputeRosterParity`).

### Aggregate stat fields

`points_scored`, `tags_made`, `times_tagged`, `shots_missed`, `times_missiled`, `resupplies_given`, `specials_used`, `times_tagged_in_reset_window`, `missile_points`, `follow_up_shots`, `reaction_shots`, `combo_resupply_count` (number of times this player received a combo resupply — both lives and shots in the same tick, counted only when both landed (CAL-03); default 0). `lives_lost_to_nukes` (the lives every nuke took, a Downed player's included; CAL-03).

### MECH-06 transient fields (no DB columns)

| Field | Type | Purpose |
|-------|------|---------|
| `player_memory` | `dict[str, dict]` | `{tag_id_key: entry}`, an entry made by `knowledge.sighting` (`cell`, `timestamp`, `role`, `status`, `zone`): the last-known cell per player from LOS observations and broadcasts. A teammate's `cell` is None once the player saw that cell empty (MECH-13) |
| `medic_hit_times` | `list[float]` | Tick timestamps of the two most recent hits received (medic-under-fire alert — 2 hits within `MEDIC_ALERT_WINDOW_TICKS`, 12 s) |
| `score_broadcast_state` | `dict` | The last score broadcast, `{"winning_team": "red" \| "blue" \| "tied", "timestamp": tick}`; `{}` before the first one |
| `score_broadcast_next` | `float` | Simulation tick at which the next score broadcast fires (first at `SCORE_BROADCAST_PERIOD_TICKS = 360`, i.e. 180 s) |

### MECH-10 transient fields (no DB columns)

| Field | Type | Purpose |
|-------|------|---------|
| `last_resupplied_at` | `int \| None` | Tick this player last received a Resupply; stamped by `combat.attempt_resupply` on the receiver (Ammo and Medic branches) |
| `downs_taken` | `int` | Downs this round, counted in `record_down` |
| `downs_in_resupply_cooldown` | `int` | Downs within `RESPAWN_TICKS` of `last_resupplied_at` (the resupply death % numerator in `score_averages`) |
| `_trail` / `_chases` | `Trail \| None` / `dict` | The Follow rule's open Trail and, as attacker, Chase progress per enemy (`follow_rule`) |
| `tag_streak` / `flip` / `flips_started` | `list[int]` / `Flip \| None` / `int` | MECH-25: the Tag streak's ticks, the pending or started Board flip, and the flips started this Round (`board_flip`) |
| `base_run` | `BaseRun \| None` | MECH-26: the live Base run (`base_run`), None without one |

### MOVE-08 transient fields (no DB columns)

| Field | Type | Purpose |
|-------|------|---------|
| `downed_plan` | `DownedPlan \| None` | The Downed option rolled at the last Down / Resupply (`downed_option`); live while not Active |
| `nuke_detonates_at` | `int \| None` | Earliest detonation tick of a pending Nuke aimed at this player's team, set each tick by `_apply_nuke_reaction_flags` |
| `resupply_rolled_at` | `float \| None` | Tick of the last resupply-trail roll (a combo Resupply rolls once) |
| `move_carry` | `float` | Fraction of a square carried to the next tick's Advance (`squares_this_tick`); negative while the player owes squares walked past a blocked cell (MOVE-05) |

### SM5-08 transient fields (no DB columns)

Managed by `pace` on map rounds only.

| Field | Type | Purpose |
|-------|------|---------|
| `is_jogging` | `bool` | The current goal's Pace: a jog, or a sprint when False |
| `_pace_goal` / `_pace_until` | `tuple \| None` / `int` | The goal the Pace was rolled for, and the earliest tick of the next roll |
| `_sprinted_at` | `int` | The last tick this player moved at a sprint; the next tick's sighting roll reads it |

### MECH-07 transient fields (no DB columns)

Managed by `modes` on map rounds only.

| Field | Type | Purpose |
|-------|------|---------|
| `mode` | `Mode` | The player's Mode; `__post_init__` sets it to `default_mode(role)` |
| `mode_since` | `int` | Tick of the last switch (0 at the start); the dwell counts from it |
| `mode_next_check` | `int` | Earliest tick of the next switch check |
| `mode_ticks` | `dict[Mode, int]` | Ticks spent in each Mode; empty on a no-map round |
| `mode_hold_until` | `int \| None` | Deadline of a Control hold on a reached goal; a Mode switch clears it |
| `base_in_reach` | `bool \| None` | MECH-17: set by `combat.plan_action` on map rounds, whether a capture can happen on this cell now. None on map-less rounds |
| `known_threats` | `int \| None` | MECH-17: set by `combat.plan_action` on map rounds, `modes.known_threats`. None on map-less rounds, which is how the weights tell the two apart |

### Role stat lookups

`_ROLE_STATS`, `_MAX_LIVES`, `_MAX_SHOTS`, `_SPECIAL_COST` are imported from `matches.sim_helpers.role_constants` (with `_`-prefixed aliases to preserve existing callsites). `role_constants` has no Django imports so the zero-dependency guarantee is maintained.

### Duck-type interface helpers

`tag_id_key` — `@property` returning `self.tag_id` (the string tag identity). Exists so `choose_tag_target` in `mechanics.py` can access this attribute the same way on both `PlayerState` and `PlayerRoundState` (the duck-typed interface long predates SIM-09 — `PlayerRoundState` retains its forwarding shims because the saved-round serializers and `score_calculator.calculate_mvp` still operate on ORM instances).

---

## weights.py

One function per role: `_get_medic_weights`, `_get_ammo_weights`, `_get_scout_weights`, `_get_heavy_weights`, `_get_commander_weights`. Each mutates the `weights` list in-place and returns it.

### Weight array layout

Index 0–9 map to: `tag_player`, **`only_move`**, `hide`, `capture_base`, `use_special`, `resupply_ally`, `missile_player`, `request_resupply`, **`hold`**, **`dodge`**. **MECH-24:** index 9 **`dodge`** is appended last, weight 0 in the baseline and in every role function; only `plan_action` gives it a weight, for the target of a live Lock (`apply_dodge_share` below), so an unlocked player draws exactly what the 9-slot vector drew. **MOVE-01:** index 1 was renamed `change_zone` → **`only_move`** (same slot, per-role weight tuning preserved). It no longer gates movement — every non-**Stationary** player **Advances** every tick regardless of the chosen Action; the `only_move` Action merely *doubles* that tick's Advance. See [ADR-0007](../../../docs/adr/0007-movement-decoupled-from-action.md) and GLOSSARY.md. **MOVE-03:** index 8 **`hold`** is the new 9th slot — a `hold` roll puts the player in **Overwatch** (GLOSSARY.md). See [ADR-0009](../../../docs/adr/0009-hold-overwatch.md) and GLOSSARY.md (**Hold**, **Overwatch**, **Overwatch shot**).

The caller (`combat.plan_action`) starts each player's tick from the baseline `[70, 30, 0, 0, 0, 0, 0, 0, 0, 0]` (**MOVE-03:** widened from 8 to 9 slots, index 8 `hold`; **MECH-24:** to 10, the trailing `0` is index 9 `dodge`). Role functions apply deltas from there. Individual buckets may go negative in the raw role output (Heavy/Commander `only_move` while missiles remain, −10 each; Heavy/Commander `only_move` while capturing, −5; Scout `tag_player` when shots-critical, −10; Commander `use_special` with > 5 enemies in zone on the 3-zone fallback). **SIM-12 / UXP-23:** as the last step before `random.choices`, `plan_action` passes the vector through the pure **`finalize_action_weights(weights: list[int]) -> list[int]`** (`weights.py`): every slot is clamped to ≥ 0, then an all-zero vector becomes hide-only (`hide = 1`, all else 0). CPython's `random.choices` rejects only a non-positive *total*; a negative slot is unreachable in the cumulative-weight bisect and silently skews its neighbours, which is why the clamp sits at the one site every role branch passes through. A vector that is positive after the clamp comes back value-for-value identical, so ticks with no negative slot replay unchanged. The test twin `_plan_action_internal_weights` in `test_weights.py` ends with the same helper, so it cannot drift. `_HIDE_IDX = 2` mirrors `combat._ACTION_IDX["hide"]` (weights.py does not import combat; pinned by `test_finalize_action_weights_hide_index_matches_combat_layout`).

**MECH-24 — the Dodge share.** For a player with live Locks on it (`plan_action`'s `lockers` non-empty), after `finalize_action_weights` and before the draw, **`apply_dodge_share(weights, share) -> list[float]`** sets the `dodge` slot to `S * share / (1 - share)`, `S` the total of the other slots, so the Dodge is picked with probability `share` whatever the role weights; the other slots are unchanged. The shares are module constants: **`DODGE_SHARE_RESET = 0.40`** for a target not Active (a Lock needs a Taggable target, so it is in the Reset window) and **`DODGE_SHARE_ACTIVE = 0.13`** for an Active one (prototype values, spec #611). `_DODGE_IDX = 9` mirrors `combat._ACTION_IDX["dodge"]`. Tests: `matches/tests/test_dodge.py`.

**MECH-24b — the response boosts.** Before the Dodge share, **`apply_boost_share(weights, idx, boost) -> list[float]`** raises slot `idx`'s share of the non-dodge vector from `p` to `p + boost * (1 - p)`: the other non-dodge slots keep their weights (so their proportions), and a slot that already holds the whole non-dodge vector is left alone. `apply_dodge_share` runs after it, so the Dodge share still holds exactly. The boosts are module constants beside the Dodge shares: **`SHOOT_BACK_SHARE = 0.50`** (`tag_player`, an Active target whose Shot is ready) and **`LOCKED_HIDE_SHARE = 0.35`** (`hide`, a Reset-window target on a map round); see `plan_action` below. Tests: `matches/tests/test_locked_responses.py`.

**SIM-01 — `BASELINE_ACTION_WEIGHTS`.** The baseline array is the documented public module constant `BASELINE_ACTION_WEIGHTS` in `weights.py` (the trailing stranded magic literal that previously lived at `combat.py:~293` inside `plan_action`); `combat.plan_action` now imports it and does `weights = list(BASELINE_ACTION_WEIGHTS)` (copy, never mutate the constant). This is the SIM-01 "adjustable without touching logic code" deliverable — the **constant dict** the PLAN text asks for is the existing per-role const dicts (`_MEDIC` / `_AMMO` / `_SCOUT` / `_HEAVY` / `_COMMANDER`, which postdate the SIM-01 plan and already carry per-key inline comments) **plus** this baseline constant, which was the one remaining tunable still embedded in logic code. All five role weight functions (`_get_medic_weights`, `_get_ammo_weights`, `_get_scout_weights`, `_get_heavy_weights`, `_get_commander_weights`) are now docstring-documented (baseline totals, situational-block order, the non-negative invariant). **No behavioural / formula / value change** (the literal was already 9-slot — hold redistribution is zero-sum and `request_resupply` is 0 at baseline), no migration, no Score Calibration re-baseline.

### Critical weight-safety rules

- Before subtracting from a weight, check that the result can't go below zero given the baseline.
- The not-active blocks zero out `tag_player` and/or `resupply_ally` and redistribute to `hide`/`only_move` (index 1, formerly `change_zone`). They must not push any other weight negative. **SM5-02:** `_apply_not_active` drains the **whole** `tag_player` weight (it was a fixed `not_active_tag_cost` of 70 that left the Commander 10 and the Medic 5); the Medic and Ammo pool `tag_player` + `resupply_ally` (`also_drain_resupply=True`, the Medic's fixed 60 off `resupply_ally` is gone). Each drained slot counts at no less than 0, so a negative `tag_player` moves nothing and takes nothing from the pool. Because the losing-side score broadcast (+10 `tag_player`) runs after the drain, `plan_action` zeroes `tag_player` and `resupply_ally` again for a player that is not Active, beside the shot-cooldown zeroing.
- Tests in `matches/tests/test_weights.py::TestWeightFunctions` cover representative state combinations for each role. Run these whenever changing weights.
- **SIM-01:** `test_weights.py` now uses a **single fixture sourced from `BASELINE_ACTION_WEIGHTS`** (9 slots then, 10 since MECH-24, whose trailing zero `dodge` slot changed no vector value) (the legacy mixed 7-slot `_BASE` / `_ACTION_IDX` fixtures were deleted); the existing sum / vector assertions are widened to 9 elements with **no value change** (hold redistribution is zero-sum and `request_resupply` is 0 at baseline). The regression tests `test_plan_action_total_weight_is_positive` (SIM-01) and `test_plan_action_every_weight_is_non_negative` (SIM-12) build in-memory `PlayerState` objects (no DB) and assert the vector `plan_action` hands to `random.choices` across all 5 roles × the `_EDGE_STATES` grid (total > 0, and since SIM-12 every slot ≥ 0). SIM-12 also pins the four negative-emitting branches at both layers (raw role slot negative, finalized slot 0: Heavy missile, Commander missile, Heavy capture, Scout shots-critical) and replaced the Scout runtime xfail with that real assertion. The medic-`+5`-capture case is kept as-is (the known pre-existing failure noted below).

### Role baselines (after role-adjustment, before situational modifiers)

| Role | tag_player | only_move | hide | resupply_ally | hold (idx 8), map | hold, map-less |
|------|-----------|-----------|------|---------------|------|------|
| Medic | 15 | 0 | 30 | 65 | 0 | 0 |
| Ammo | 42 map, 25 map-less | 0 | 0 | 55 | 3 | 20 |
| Scout | 40 | 57 map, 50 map-less | 0 | 0 | 3 | 10 |
| Heavy | 70 | 21 map, 5 map-less | 5 | 0 | 4 | 20 |
| Commander | 80 | 12 map, 5 map-less | 0 | 0 | 3 | 10 |

**CAL-02 D6 (spec #563):** the Medic's opening `tag_player` is 15 (`_MEDIC["baseline_tag"]` -55; it was 5, -65), so it shoots back at an enemy that walks into its view: the real Medic lands 8.6 Tags a round, the sim's landed 2.1 (4.9 on the shipped tree). The resupply, hide and low-lives rules around it and the support-survival switches are unchanged; the low-lives dump and the not-Active drain now move 15 instead of 5, so those vectors sum to 110.

**MOVE-01:** the `only_move` (index 1, formerly `change_zone`) column is preserved unchanged — a `0` baseline (Medic/Ammo/Commander-at-baseline) no longer means "never moves". Movement is decoupled from this weight: every non-**Stationary** player **Advances** toward their **Goal cell** every tick; `only_move` now only *doubles* that tick's Advance. The baseline `0` roles still traverse the map.

**MOVE-03:** the `hold` (index 8) columns are the **Overwatch** weight ([ADR-0009](../../../docs/adr/0009-hold-overwatch.md), GLOSSARY.md). Sources of the redistributed weight: **Medic 0** (no source — Medic stays support-focused, never holds at baseline); **Ammo** from `tag_player`; **Scout**, **Heavy**, **Commander** from `only_move`. All weights stay **≥ 0** (the `random.choices` non-negative invariant — Medic/Ammo `only_move` is `0` so their hold weight is sourced from `tag_player` instead). Numbers are tunable; calibration is deferred (folds into the single pending post-MOVE-01 re-baseline).

**MECH-17:** a map-round Hold lasts `HOLD_TICKS` (see `combat.py`), so the role's `baseline_hold` (Commander 3, Heavy 4, Scout 3, Ammo 3; the spec's 2, 4, 2, 4 retuned by `round_probe`, see #550) keeps time in Hold in its 5-11% target, with the difference left in the source slot. A small slot is coarse: `apply_decision_making_spread` truncates to an int, so at the default `decision_making` a weight of 2 becomes 1. `_apply_hold_baseline` reads it when `player.known_threats` is not None. A map-less round, which has no commitment and replays as it did, reads `map_less_baseline_hold` (10, 20, 10, 20). Both may be tuned independently; only `baseline_hold` moves the `round_probe` numbers.

**MECH-17, nuke check:** the Commander's `use_special` weight subtracts `special_per_enemy` per `player.known_threats` when it is not None, else per enemy in the zone.

### Stat wiring in weights.py

`resupply_efficiency` scales the `request_resupply` weight (index 7) for all roles — the weight is only non-zero when the player needs resources (has room to receive lives or shots). `resupply_synergy` scales the `resupply_ally` weight (index 5) for Medic and Ammo players — higher synergy pushes support players toward fulfilling requests. Both stats are fully wired as of MECH-01; the former TODO/skeleton blocks have been removed.

`teamwork` and `communication` are fully wired as of MECH-06 — former skeleton TODO blocks removed. `teamwork`'s only effect on goals is the Defense closeness term (see `modes.py`); `communication` is a per-tick broadcast probability handled in the simulator tick loop, not in `weights.py` directly.

**`_apply_score_broadcast_weights(player, weights)`** (MECH-06) — adjusts the weight vector based on the player's current `score_broadcast_state`: `"losing"` → `tag_player` weight +10; `"hide"` → `hide` weight +20; `"seek_medic"` → movement override handled in `pathfinding.choose_goal_cell` (no weight change here). Called from each role's weight function when `score_broadcast_state` is set.

**TIME-01:** the endgame-rush trigger (`ENDGAME_RUSH_TICKS`, was `second >= 840`) and the score-broadcast period (`SCORE_BROADCAST_PERIOD_TICKS`) are imported from `time_constants.py` and compared against the tick cursor — no inline second literals remain in `weights.py`.

**MECH-07:** on map rounds `plan_action` passes the role weights through `modes.apply_mode_weights` before the stamina penalty and cooldown zeroing (see `modes.py`).

`_commander_nuke_gate(sp, ga)` gates the Commander `use_special` weight: open at 20 SP or more for every Commander (CAL #558, 2026-11-06; the floor moved from `> 20` to `>= 20` on 2026-11-07, when the per-nuke SP bank draw in `nuke_arming.banked_enough` took over how much a Commander banks above the cost, and `nuke_arming.just_back_from_down` began multiplying the open weight by `AFTER_DOWN_BOOST` in the window after the Commander reactivates). It replaced the MECH-03 awareness-tier table (ga<50 waited for 40 SP, ga<70 for 60, higher for 80, so a high-awareness Commander could stack for back-to-back nukes): on the Test set every Commander had 48 to 64 awareness, the gate was open on 0.2% of the ticks a Commander held 20+ SP, 45 SP a round went unspent and 0.55 nukes a game detonated against a real 2.79. `ga` stays in the signature. When the gate is closed, weight stays 0. While the fuse runs, `nuke_arming` (below) replaces the whole vector with `hide`.

### Known pre-existing test failure

`test_medic_can_capture_base_prioritises_capture` expects `capture_base == 50` but the medic weight code only adds +5. This predates current work and is not a regression.

---

## pace.py

**Pace (SM5-08; GLOSSARY.md).** Whether a player sprints or jogs to its goal cell, on map rounds. Pure Python; `PACE` is read at call time, and off, every Advance is at full speed, sees everything and draws nothing.

- **`choose_pace(player, goal, tick)`** — called by `_advance_player` with this tick's goal. A committed goal gets one roll, at most one every `GOAL_RECOMPUTE_PERIOD_TICKS`: with chance `game_awareness`% the player reads it right (a jog when `known_threats` is above 0, a sprint otherwise), else it picks the other. An override goal (nothing committed: a visit, a nuke reaction, a Downed option, a Base run, a Board flip) is a sprint with no roll. A hider walks at normal speed and is neither.
- **`JOG_SPEED`** (0.6) multiplies the Advance, on top of `only_move`'s 2x.
- **`misses_sightings(player, tick)`** — in the tick loop's memory update: a player that sprinted last tick takes in nothing it sees with chance `SPRINT_BLIND_CHANCE` (0.5).

**Tests:** `matches/tests/test_open_mechanics.py::TestPace`.

---

## pathfinding.py

Cell-aware movement helpers used by `BatchSimulator` (the sole simulator post-SIM-09). Used when `arena_map` is provided; 3-zone fallback is used otherwise.

**MOVE-04 — Goal commitment ([ADR-0010](../../../docs/adr/0010-goal-commitment-via-tick-cadence-throttling.md), GLOSSARY.md).** With MOVE-02's route cache in place, the residual per-tick map-mode cost is the goal-selection cascade itself (no A*, but `_goal_from_action` / `_goal_from_role` / memory / LOS-count scans run for every non-**Stationary** player every tick). MOVE-04 throttles only the **steady-state positioning** layer of `choose_goal_cell` (cascade steps 2/3/4 — `_goal_from_action`, `_goal_from_role`, enemy-base default) to a per-player `GOAL_RECOMPUTE_PERIOD_TICKS = 4` ticks (2 s) cadence; the **reactive** layer (step 0 MECH-04 nuke-reaction, step 1 a Resupply visit's goal (CAL-03; was the critical-resource lives/shots ≤ 30% seek), step 1b score-broadcast `seek_medic`) **still fires every tick** so time-sensitive overrides are never delayed. The committed cell lives on the transient `PlayerState._committed_goal: Optional[tuple[(int,int), bool, int]] = None` (`(cell, from_action_driven, expires_at_tick)` — see player_state.py table above). **Force-recompute triggers** beyond cadence expiry: no prior commitment, Goal cell reached, exiting **Stationary** (hide/hold → not), a reactive override firing this tick, **Down**/respawn iff `from_action_driven` (positioning goals survive a Down because the player keeps **Advancing** through the **Respawn cooldown**). Phase is **expiry-based** per-player (`expires_at_tick = tick + N`), **not** a global `tick % N == 0` — load staggers naturally across the window without hashing. The route cache (**Path commitment**, MOVE-02) invalidates **iff** a Goal commitment recompute changes the Goal cell — re-picking the same cell leaves `_path_cache` untouched. Cadence + source marker consume **no RNG**, so the SIM-07/SIM-08 *internal* contract holds in form (same seed + Orientation + rosters + map ⇒ identical game, serial == parallel, faithful **Replay**); seeded games **differ from pre-MOVE-04** (staler goals deliberately shift pursuit/positioning) and the delta folds into the already-pending post-MOVE-01 Score Calibration re-baseline (no new obligation). See [ADR-0010](../../../docs/adr/0010-goal-commitment-via-tick-cadence-throttling.md), GLOSSARY.md (**Goal commitment**, and the superseded "Goal cell is recomputed every tick" ambiguity).

**MOVE-01 — movement decoupled from the weighted Action ([ADR-0007](../../../docs/adr/0007-movement-decoupled-from-action.md), GLOSSARY.md).** On the map path, every non-**Stationary** player **Advances** toward their **Goal cell** **every tick**, regardless of which Action the weighted roll picked — so `choose_goal_cell` is now consulted every tick (previously only on the `change_zone` roll, which left zero-weight Commander/Medic/Ammo frozen on spawn). **Stationary** = no Advance = `is_holding` True OR chosen Action == `capture_base` (MECH-23 took `is_hiding` out: a hider walks to `hiding.hide_cell`). The renamed **`only_move`** Action (was `change_zone`) no longer gates movement — it devotes the tick entirely to repositioning by **doubling** that tick's Advance (`squares_this_tick(..., multiplier=2)` squares in one advance). Advance and A* consume **no RNG** (SIM-07/SIM-08 contract preserved in form).

**MOVE-02 — Path commitment: goal-keyed A* route cache ([ADR-0008](../../../docs/adr/0008-path-commitment-via-goal-keyed-cache.md), GLOSSARY.md).** MOVE-01's per-tick from-scratch A* over the ~3,700-cell graph (~8× slower with a map) is replaced by re-stepping a cached route via `astar_advance_cached` (below). The player follows the single route computed when its **Goal cell** was set; `choose_goal_cell` still runs **every tick** (it does no A* — only the route is cached, not goal selection). Recompute triggers: cache `None`/empty, live goal ≠ cached goal, next cached cell ∉ `adj`; the route is also cleared on Down/respawn (knocked off-path) by the BatchSim caller. The `only_move` 2× multiplier consumes `2×steps` along the **same** committed route — **not** a recompute trigger. Re-stepping consumes **no RNG** (serial == parallel, faithful Replay still hold), but the cache deliberately changes which equal-cost route is walked, so seeded games **differ from pre-MOVE-02** — the contract is *internal* determinism, **not** identity to pre-MOVE-02 (the PLAN.md "no behavioural change" wording was contradictory, superseded by ADR-0008). The seeded delta is folded into the already-pending post-MOVE-01 Score Calibration re-baseline.

### Functions

**`build_movement_adjacency(zone_data)`** — builds a 4-connected adjacency dict `{cell: [neighbor, ...]}` for every movement-passable cell. Uses module constant `_MOVEMENT_PASSABLE = {1, 2, 3}` (floor + legacy red/blue zones). High wall (0), low wall (4), and windowed wall (5) all block movement and are excluded entirely, so `cell in adj` doubles as a passability check.

**`astar_path(start, goal, adj, elevation_data=None, route_seed=None, extra_costs=None)`** — core A* (Manhattan heuristic, optional elevation cost). Returns the ordered list of cells from `start` to `goal` **excluding `start`** (last element is `goal`); `[]` when `start == goal`, no path exists, or `start` is not in the adjacency graph. `astar_next_step` and `astar_advance` are thin wrappers over it. **MOVE-07 route noise:** with a `route_seed`, each step into a cell costs `ROUTE_NOISE_MAX` (0.5) x `route_noise(seed, cell)` more, where `route_noise` is a deterministic integer hash in [0, 1). So routes are near-shortest (every step costs at least 1; the heuristic stays admissible) and particular to each player. No RNG is drawn in A*. `BatchSimulator._simulate_round` gives every player on a map round one `PlayerState.route_seed = random.getrandbits(32)` at round start (red then blue), and `astar_advance_cached` passes it, so the goal-keyed cache stays valid. **MECH-07 extra costs:** `extra_costs` (a `Mapping[Cell, float]`) adds its cost to each step into a listed cell. It is a cost and never a block: with a parallel route the path takes it, and when those cells are the only way through the path still crosses. Omitted or empty, routes are unchanged for the same seed. Only `astar_advance_cached` passes it; `MapContext.walk_distances`, and so goal scoring's walk distances, ignore it.

**`astar_next_step(start, goal, adj, elevation_data=None)`** — `astar_path(...)[0]` (or `start` when the path is empty). Behaviour unchanged from the pre-refactor implementation (regression-guarded by `test_map.py::TestAstarPathAndAdvance` + the legacy `TestMap02CellMovement` astar tests).

**`astar_advance(start, goal, adj, steps, elevation_data=None)`** — returns the cell reached after walking up to `steps` cells along the A* path (stops at `goal`, no overshoot). Returns `start` when `steps <= 0`, no path, or non-navigable start. **Recomputes A* from `start` every call** (no caching). Retained alongside `astar_advance_cached` as the uncached primitive — used by `test_map.py::TestAstarPathAndAdvance` and the legacy `TestMap02CellMovement` astar tests; BatchSim itself uses `astar_advance_cached`.

**MOVE-05: one player per cell.** `_move_player_in_memory` passes the cells of every other living player, of both teams, as `astar_advance_cached`'s `occupied`; an Advance may walk through one but never ends on it. `_free_take` picks where it ends: the reach, else the farthest free cell short of it, else the first free one up to `MAX_STEP_PAST` (2) beyond it, else the player waits. Squares walked past the reach are taken off `move_carry`, so nobody gains speed. Players move one after another in the tick's shuffled order, and each sees where the earlier ones ended. A player that cannot get closer because someone stands on its goal has arrived (`_settle_beside_goal` moves the commitment to its own cell). At the start `spawn_assigner.spread_shared_cells` separates shared spawn cells. No RNG.

**`astar_advance_cached(player, current, goal, adj, steps, elevation_data=None, all_alive=None, tick=0.0, occupied=None)` (MOVE-02, [ADR-0008](../../../docs/adr/0008-path-commitment-via-goal-keyed-cache.md))** — the path-commitment variant used by `BatchSimulator`. Manages `player._path_cache` (transient `Optional[tuple]` — a `(cached_goal, remaining_cells, anchor)` 3-tuple, where `remaining_cells` is the route still to walk, same shape `astar_path` returns: excludes `current`, ends at `goal`; `anchor` is the cell the previous re-step left the player on). Runs a full `astar_path` recompute **iff** any of: cache `None`/empty, live `goal` ≠ cached goal, live `current` ≠ `anchor` (off-route displacement — *enforces* the off-path invariant rather than relying on it; no mechanic does this today), or `remaining[0] ∉ adj` (next cell blocked — map adjacency is immutable per round so this never fires in production); the BatchSim caller separately clears `_path_cache = None` at every tag / follow-up / reaction / missile / nuke life-loss site via the shared `BatchSimulator._record_down(player, second)` helper (knocked off-path → falls into the "cache None" recompute branch). A legacy 2-tuple cache (no anchor) is tolerated for hand-built test caches (the anchor check is skipped). Otherwise it **re-steps the committed route**: pops up to `steps` cells, stops at `goal` (no overshoot — identical traversal semantics to `astar_advance`), and clears the cache to `None` once the route is consumed (player has reached `goal`; next tick's fresh `choose_goal_cell` drives recompute-or-idle). Cache exhaustion and an `only_move` 2× `steps` are **not** recompute triggers. Consumes **no RNG**, so the SIM-07/SIM-08 serial == parallel / faithful Replay contract still holds (the transient cache never crosses the parallel-worker process boundary; the round is re-simulated in-worker). Called by `BatchSimulator._move_player_in_memory` in place of `astar_advance`. **MOVE-03 ([ADR-0009](../../../docs/adr/0009-hold-overwatch.md)):** the cells popped this tick (the player's traversed cells for this Advance, between the start and end cell) are also recorded on the transient `player._last_step_cells` so the `BatchSimulator` Overwatch resolution step can test whether the traversal crossed any **Hold**ing player's **Line of sight** — MOVE-01 otherwise discards the intermediate route (`movement_trail` keeps only `(start, end, tick)`), so this committed-route exposure is what makes the "moved *through* LoS in one Advance" guarantee resolvable. Recording it is pure bookkeeping — still **no RNG**, contract unchanged. **MECH-07 Trail avoidance:** a recompute passes `modes.trail_costs(player, all_alive, tick)` as `extra_costs`. A re-step never calls it, because this runs per tick per player. A Trail is not a recompute trigger: a route committed before the player saw the Down keeps going through the band. `BatchSimulator._advance_player` passes `all_alive` through `_move_player_in_memory`; with `all_alive=None` (hand-built tests) the route ignores Trails.

**Player speed in feet (MOVE-08, replaces STAT-03's `max_movement_for_map` / `cells_to_move`).** `MAX_PLAYER_FEET_PER_SECOND = 10`. **`feet_per_second(player)`** — `10 x (0.5 + 0.5 x speed / 100)`: 5 ft/s at speed 0, 10 at 100 (5-10 squares a second on Syracuse's 1 ft squares; the old formula moved 1-10 squares a **tick**). **`squares_this_tick(player, movement_ctx, multiplier=1)`** — `feet_per_second x TICK_SECONDS / movement_ctx.feet_per_square x multiplier + player.move_carry`; the whole part moves and the fraction carries (`PlayerState.move_carry`), so a 1.5 squares-a-second player moves 0, 1, 1, 1 over four ticks, and a finer grid moves proportionally more squares. A 0-square tick skips the Advance. Called by `BatchSimulator._move_player_in_memory`. **MOVE-01:** an `only_move` tick passes `multiplier=2` (one single 2× step); every other non-**Stationary** Action Advances the normal distance. **MOVE-02:** the doubled `steps` is consumed along the **same** committed route via `astar_advance_cached` (the 2× is not a recompute trigger).

**`_find_role(all_alive, team_color, role) -> Any`** — returns the first alive player on `team_color` with the given `role`, or `None`. Return type is `Any` (not `object`) because callers access duck-typed attributes (`cell_row`, `cell_col`, etc.).

**`_goal_from_action(player, all_alive, enemy_color, cell_row, cell_col, intended_action, movement_ctx) -> tuple[int,int] | None`** — returns a goal cell driven by the player's previously chosen action, or `None`:
- `tag_player` / `missile_player`: the target is, in Attack, `modes.attack_tag_goal` first (the nearest remembered enemy of any role that is not Downed; until CAL-02 D5 only a Medic or Ammo); then the nearest remembered enemy. A Commander in Control starts at the nearest remembered enemy. **MECH-17:** the goal is `_goal_seeing(target)`, a `draw_goal` over `cells_visible_from(target)` with value 1.0, falling back to the target's cell when none is reachable (or the map has no sight data). With no remembered enemy it is a `draw_goal` over `goal_scoring.enemy_base_cells`, value 1.0: the search. No true enemy cell is read. An empty Action (no target in sight) still sets these goals.
- `resupply_ally`: the target is the neediest ally by lives (Medic) or shots (Ammo) ratio among those the support sees or heard from (`teammates.needs`, MECH-14; the Medic since MECH-13). **MECH-17:** the goal is `_goal_seeing(target)`, as above. **Support survival:** under `support_survival.MEDIC_HOLDS_POSITION` (on by default) a Medic gets `None` here, so it never walks to resupply (the low ally walks to it); under `AMMO_HIDES_FREELY` (on) the draw values a seeing cell by `1 - los_rank` (`_goal_seeing(..., value_of=hidden)`) instead of 1.0. **CAL-03 (#588):** the walk skips any ally a fresh remembered enemy can see (rule 4), and the Ammo's walk skips any ally `support_survival.hold_allows` would not let it Resupply (rule 8); with none left, `None`. **MECH-07:** in Defense, only when that ratio is at or below `modes.DEFENSE_RESUPPLY_SHARE` (75%). Above it this returns `None`, so `mode_goal` runs (or a held goal is kept). Other Modes go to the neediest ally at any ratio. Only the walk changes: rolling the `resupply_ally` Action plans a Resupply as before.
- `hide`: adjacent cell with lowest LOS count.

**`_goal_from_role(player, all_alive, enemy_color, movement_ctx, second, time_domain) -> tuple[int,int] | None`** — returns the positioning goal, or `None` for the enemy-base default, by calling `modes.mode_goal` (see `modes.py` below). Its draws are `goal_scoring.draw_goal` (see `goal_scoring.py` below), held until reached.

**`_stale_table(time_domain)`** — lives in `time_constants.py` (MECH-07, so `modes` need not import this module); `pathfinding` and `modes` read it through `support_survival.stale_table`, which shortens the support rows under `TEAMWORK_CALLOUTS` (off). The role-to-threshold table for the caller's time domain. Ticks (`_STALE_THRESHOLD_TICKS`): `Heavy/Medic/Ammo → 120` (60 s), `Scout/Commander → 30` (15 s). Seconds (`_STALE_THRESHOLD`): `60` and `15`.

**`_cell_from_memory(player, tag_id, movement_ctx) -> tuple[int,int] | None`** — looks up `tag_id` in `player.player_memory`; returns the stored cell if the entry is fresh (within the role's staleness threshold), `None` if stale or absent. Stale slow-role entries (Heavy/Medic/Ammo) return the last-known cell anyway; stale fast-role entries return `None` to let callers fall through to role defaults.

**`_known_enemies_from_memory(player, all_alive, movement_ctx) -> list`** — returns all enemy `PlayerState` objects whose last-known cell is fresh enough to use, substituting the memory cell for the player's actual cell in a lightweight proxy so callers don't need to distinguish real vs remembered positions. **MECH-10:** an `exclude` set of tag ids (the players this one Chased) is skipped.

**`_goal_from_action(player, all_alive, enemy_color, cell_row, cell_col, intended_action, movement_ctx) -> tuple[int,int] | None`** — unchanged signature; now uses `_known_enemies_from_memory` instead of direct `all_alive` iteration when selecting a tag/missile target so goal selection uses memory rather than perfect knowledge. **MECH-10:** the `tag_player` / `missile_player` branch skips every player in `follow_rule.chased_tag_ids(player, all_alive, second)`.

**`choose_goal_cell(player, all_alive, spawn_cells, movement_ctx=None, intended_action="")`** — duck-typed goal selector consumed by `BatchSimulator` (MAP-05). **MOVE-01: now consulted every tick** a player is not **Stationary** (was only reached from the old `change_zone` branch), so the nuke / Resupply visit / score-broadcast overrides below are live for all roles every tick. Priority order, first match wins (the code's `# ──` step comments carry the same order; a spec for a new goal names each rule here it must beat or yield to, MECH-26 retro):
0. **CAL-04c (#601) Ammo leash** (first on a map round, with a player cell): when `_leash_goal(player, all_alive, movement_ctx, second)` returns a cell, a live Downed option's goal (`downed_goal`) wins, else the leash cell; either way `_committed_goal` is cleared, ahead of the nuke reaction. A Base runner skips it (MECH-26). `_leash_goal` is the Ammo only, strictly more than `LEASH_TICKS` (10) after its `leash_far_since` stamp (`combat._support_link`), with a cell, a living Medic and a memory of it with a cell no older than `LINK_STALE_TICKS`: the nearest cell (Manhattan, ties on the cell) of `cells_visible_from` the remembered cell that lies within `LEASH_SQUARES` (10, Chebyshev) of it, else that cell. It sets only the goal (decision 27): an Ammo that rolled a hold or a hide stays still (`BatchSimulator._advance_player`'s Stationary rule is unchanged). No RNG.
1. **MECH-04 nuke-reaction override** (highest priority after the leash), when `player.reacting_to_nuke`. Only a Downed player runs (MECH-29, the owner's rule of 2026-11-13): a Medic or Ammo toward the neediest ally it sees or heard from (`teammates.needs`), another player with lives ≤ 30% of max to where it thinks the allied Medic is (`_own_medic_cell`, MECH-13). Everyone else but the supports goes for the enemy Commander's last-known cell in `player_memory`, if fresh, to attempt a tag-cancel. An Active player fights on, whatever its lives: no Action weight changes for a Nuke (the MECH-04 shift from Tag to Resupply is gone). Falls through to step 2 otherwise.
2. **Resupply visit goal** (non-support, CAL-03 rule 6): a Commander, Heavy or Scout on a visit walks to `player.visit.goal` (`resupply_visit.visit_step` sets it each plan). It replaced the critical-resource walk to a support's true cell at 30% lives or shots (decision 51): a visit starts there instead, even inside the visit cooldown. **CAL-03 (#588) rule 3:** an Ammo at `AMMO_SEEK_MEDIC_LIVES` (6) lives or fewer, not on a Base run, walks to where it thinks its Medic is (`_own_medic_cell`, MECH-13). Map-less rounds stop here and take the enemy base.
3. **The Downed option** (MOVE-08, `downed_goal`): a Downed or reset **Base runner** (MECH-26, `_base_run_goal`) walks its route first; otherwise a live Downed option's goal.
4. **CAL-04c (#601) Join** (`_join_goal(player, all_alive, movement_ctx, second)`): an Active Medic or Ammo with a cell, whose living partner support (`support_survival.own_teammate` of `partner_role`) has a cell, takes as its goal the nearest cell (Manhattan, ties on the cell) of `cells_visible_from` the nearest teammate on a visit (living, with a cell, Manhattan then `tag_id`) that the partner sees (`can_see(visitor, partner)`, true LOS; MECH-13: the partner has to be within comms range to say so) and it does not (the visitor's cell when none is visible); it clears `_committed_goal`, draws no RNG, and a Downed support (not Active) never joins.
5. **MECH-25 Board flip**: a started flip's `board_flip.flip_goal` (a pending one changes nothing).
6. **MECH-26 Base run**, an Active runner: `_base_run_goal` (the leg's staging or Base cell, then the return).
7. **CAL-03 rule 9 link return** (`_link_return_goal`): an Ammo `LINK_RETURN_TICKS` (60) after leaving its Medic walks to the nearest cell that sees the Medic's remembered cell.
8. **MECH-06 score-broadcast seek-medic override** (non-support): winning, lives at 30% or less and enough time left, where the player thinks the allied Medic is (`_own_medic_cell`).
9. **MECH-17 Base goal** (tick domain): `modes.base_goal`, committed as a held goal (`(goal, False, HELD_GOAL_EXPIRY)`); then the MOVE-04 commitment (a held positioning goal yields to an action goal). Between the two, the Hunt (`hunt.hunt_goal`, CAL-10) and then Cover (`teammates.cover_goal`, MECH-14).
10. Action-driven movement via `_goal_from_action` (uses `intended_action`, which is the action chosen on the previous tick).
11. Positioning via `_goal_from_role`: `modes.mode_goal`.
12. Default: a drawn floor cell near the enemy base, then the enemy base cell from `spawn_cells`.

### Elevation model (stub)

**`_elevation_at(r, c, elevation_data=None)`** — returns 0 for all cells until MAP-09 populates real elevation data.

**`_movement_cost(from_cell, to_cell, elevation_data=None)`** — uphill costs 1.5×, flat/downhill costs 1.0. Wired into the A* edge cost.

### Tests

`matches/tests/test_map.py::TestMap02CellMovement` covers adjacency building, A* correctness, elevation stubs, movement cost, goal-cell selection, and the batch-simulator code path.

---

## goal_scoring.py

**MOVE-06+07 scored positioning goals** (spec #540). The step-3 positioning goals (`modes.mode_goal`'s rules; candidates from a sight set come through `MapContext.cells_visible_from`, which sorts the `frozenset` keys for serial == parallel) and the step-4 enemy-base default (`enemy_base_cells`: floor cells within `BASE_RADIUS_FEET` walk of the enemy base, see below) are a **scored draw** instead of "the nearest best cell". A drawn goal sets `PlayerState._goal_was_drawn`, and `choose_goal_cell` commits it with expiry `time_constants.HELD_GOAL_EXPIRY` (`TICKS_PER_ROUND + 1`): **held until reached**. While it is held, step 2 still runs each tick: **an action goal (chase, resupply, hide) interrupts it** (owner decision 10) and is committed on the 4-tick cadence, after which a fresh positioning goal is drawn. Reactive overrides, Stationary exits and the Downed option still clear it too. A low-health Heavy's remembered support is not drawn. **MECH-17:** tag, missile and resupply goals are draws too, over the cells that see the target or the enemy-base set when no enemy is remembered, but they stay action goals on the cadence.

### Goal scoring formula (tunable)

```
score = VALUE_WEIGHT (1.0) x value
        - DISTANCE_WEIGHT (0.5) x walk_ft / 100
        - CROWDING_WEIGHT (0.5) x crowding
T     = T_MIN (0.05) + T_SPAN (0.45) x (1 - positioning / 100)
```

- `value` (0..1): from the caller's rule. `modes.mode_goal`'s values (see `modes.py` below); 1 for the enemy-base set.
- `walk_ft`: breadth-first walking distance x `feet_per_square`. Unreachable cells are dropped. With no movement graph at the player's cell (hand-built contexts), Manhattan squares are used instead. MECH-07's Trail costs (`modes.trail_costs`) change routes only, so this distance ignores them.
- `crowding`: teammates (not the player, not enemies) whose current cell or **live** committed goal (not expired at the current tick) is within `squares(CROWD_RADIUS_FEET)` (15 ft, Chebyshev) of the candidate. A teammate counts once.
- **The draw:** the `TOP_K` (8) best, ties by (row, col), drawn with weights `exp((score - best) / T)` from one `random.random()`. High positioning gives a sharp draw (near the best); low positioning gives a loose one.

`score_candidates(player, candidates, value_of, all_alive, movement_ctx, tick=None)` returns `(score, cell)` best first; `draw_goal(...)` (same arguments) returns the drawn cell or None; `temperature(player)`; `enemy_base_cells(enemy_color, movement_ctx)` walks from `MapContext.on_main_floor(base)`: the base cell, or when it is in a wall or on a cut-off pocket (both of Syracuse's are off the floor) the main-floor cell nearest it, by Manhattan, then row, then column (MECH-17). All constants sit at the top of `goal_scoring.py`. The `positioning` stat joined `_SIMULATION_STATS` for this (`PlayerState.positioning`, default 50). `_roster_from_snapshot` fills a stat missing from an older roster snapshot with 50, so pre-MOVE-06 rounds still re-simulate (on today's engine, so not identically).

Measured on Syracuse (2 seeded rounds, before → after): team-ticks with 2+ teammates on one goal red 57% / blue 29% → 9% / 11%; distinct goals per player per round Scout 33 → 120, Heavy 44 → 138; mean distance to teammates 8-9 → 12-15 squares.

**Tests:** `matches/tests/test_goal_scoring.py` (scoring, crowding, top 8, temperature, the enemy-base set, held goals, route noise, the positioning stat and old snapshots, seeded Syracuse rounds with shared goals below 15%).

## modes.py

**MECH-07 Player Modes** (spec #542, GLOSSARY.md **Mode**). Pure and Django-free, in the style of `goal_scoring.py`. `pathfinding` imports it, so it must never import `pathfinding`: it reads staleness from `time_constants._stale_table`, sight sets from `MapContext.cells_visible_from` and Trails from `follow_rule.open_trail`. Map rounds only; a no-map round never calls `update_mode` or `apply_mode_weights`, and `mode_ticks` stays empty. Mode is not persisted and adds no `GameEvent`. All constants sit at the top of the module.

`Mode` is a `StrEnum`: `ATTACK`, `DEFENSE`, `CONTROL`.

**`default_mode(role)`** (Attack for an unknown role, as `PlayerState` tolerates one):

| Role | Default | Alternative |
|---|---|---|
| Commander | Attack | Control |
| Scout | Attack | Control |
| Heavy | Control | Attack |
| Medic | Defense | Control |
| Ammo | Defense | Control |

**`update_mode(player, tick)`** runs once per tick per alive player on map rounds, in `_simulate_round` straight after `random.shuffle(all_alive)` and before any `plan_action`:

1. Add one to `mode_ticks[mode]`, so the Mode held when the tick began gets the tick.
2. Return if `tick < mode_since + MODE_DWELL_TICKS` (60) or `tick < mode_next_check`. Otherwise set `mode_next_check = tick + MODE_CHECK_PERIOD_TICKS` (10).
3. Work out the wanted Mode, first match wins:
   1. Own lives or shots at or below `LOW_RESOURCE_SHARE` (50%) of max: Commander and Scout want Control.
   2. A memory entry for the own team's Heavy (`{team}_heavy`), at most `HEAVY_DOWN_WINDOW_TICKS` (16, the length of a Down) old, shows it Downed: Commander wants Control, Scout wants Attack, Ammo wants Control. The Medic stays in Defense (CAL-09): Control walked it toward the fight just as its cover went down.
   3. `score_broadcast_state["winning_team"]` is neither the own team nor `"tied"`, and a broadcast has happened: Heavy wants Attack.
   4. Otherwise the role default.
4. If the wanted Mode differs, draw one `random.random()` and switch when it is below `game_awareness / 100`. No draw when it matches, so this is the only new RNG and it runs in the seeded shuffle order.
5. On a switch, set `mode_since = tick`, end any Control hold (`mode_hold_until = None`) and clear `_committed_goal` unless it is an action goal (`committed[1]` true).

**Reading memory.** An entry counts while fresh, by the same role table and `age > threshold` test as `_cell_from_memory`; only the Heavy trigger uses its shorter window instead. A missing `status` (nuke and medic-alert entries) counts as `active`. The Heavy trigger reads both `downed` and `reset_window` as Downed. Goal rules drop any enemy or teammate who is not in `all_alive` or is on 0 lives, since memory has no eliminated status and `all_alive` is built at tick start. Attack targets exclude only `downed`, and only within `RESPAWN_TICKS` (16) of the entry's timestamp, since after that the Down is over; a Medic in `reset_window` can still be hunted. Enemies are read in tag-id order, so the result does not depend on memory order. Scouts are `red_scout_1`, others `red_medic`: targets match on the entry's `role` field.

**`mode_goal(player, all_alive, enemy_color, movement_ctx, tick, time_domain="ticks")`** replaces the role branch of `pathfinding._goal_from_role`, so the nuke, critical, Downed and score-broadcast overrides and action goals stay above it, and the enemy-base default stays below it (it returns None for that). Draws go through `goal_scoring.draw_goal`, the only RNG here. It sets `player._goal_was_drawn`, so a drawn goal is held until reached; a non-drawn one keeps the 4-tick cadence. First match wins:

1. **Low-health Heavy, every Mode:** at or below `LOW_RESOURCE_SHARE` (50%) of lives or shots, the fresh remembered cell of the own Medic, then the own Ammo (not drawn; true cells are never read), passing over an eliminated one. With neither, the Mode rule below.
2. **Attack:** targets per *Reading memory*, minus `follow_rule.chased_tag_ids`. Candidates are the union of `cells_visible_from(target cell)`, each worth the best target it sees by `_ATTACK_TARGET_VALUES`. **CAL-02 D5 (spec #563):** one table for every attacker, every role a target: Commander 1.0, Heavy 0.8, Scout 0.6, Ammo 0.55, Medic 0.3, proportional to how real Commanders spread their zaps per enemy player (28 / 22.5 / 17.4 each / 15.9 / 7.7 over the Test games); until CAL-02 only the Medic (1.0) and Ammo (0.7) were hunted. The Downed skip (below) and the `attack_tag_goal` fallbacks are unchanged. With no target, or no reachable candidate, draw `get_high_los_cells()` by `los_rank`.
3. **Defense:** with the own Heavy's fresh remembered cell (the Heavy not eliminated), candidates are `cells_visible_from(it)`, widened under `support_survival.HIDDEN_SUPPORT_CELLS` (on by default) to every cell within `SUPPORT_CELL_REACH` (2) steps of one of them (`_within_reach`). **CAL-03 (#588):** the Medic's candidates reach `MEDIC_BACK_REACH` (3) steps and are valued by `_back_value` (rule 5), and an Ammo at `AMMO_ANCHOR_LIVES` (15) or fewer anchors on its Medic's fresh remembered cell first (rule 3; see `support_survival.py`). With no such cell, or no reachable candidate, the Control rule below, Holding included. The Heavy's true cell is never read, and teamwork has no other effect on goals. No hold on the Defense rule itself: a player who reaches its goal draws again.

```
value = DEFENSE_BASE_WEIGHT (0.7) x base
        + DEFENSE_CLOSENESS_WEIGHT (0.3) x (teamwork / 100) x closeness
base      = 1 - los_rank for an Ammo under HIDDEN_SUPPORT_CELLS (hidden is
            good); los_rank with it off (open is good)
(the Ammo's rule above 15 lives; a Medic and a low Ammo use _back_value)
closeness = max(0, 1 - feet to the Heavy / DEFENSE_CLOSENESS_FEET (30))
```

`feet to the Heavy` is Chebyshev squares x `feet_per_square`.

4. **Control:** candidates are `get_high_los_cells()`, or `get_strong_spots()` for a Heavy, falling back to high-LOS cells when the map has none. See **Holding** below.

```
value = min(CONTROL_VALUE_CAP (1.0),
            los_rank
            + CONTROL_BONUS (0.25) if the cell is in base_sight_data[enemy_color]
                                   and not player.opposing_base_destroyed
            + CONTROL_BONUS (0.25) if the cell is in a neutral base's base_sight_data
                                   and not player.neutral_base_destroyed
            + CONTROL_BONUS (0.25) if can_see(cell, c) for any fresh enemy cell c)
```

`base_in_range` must not be used for the base bonus: it returns 14 for either team's base, so it would reward a player's own base. The rule reads only the player's own capture flags.

**`base_goal(player, all_alive, enemy_color, movement_ctx, tick) -> Cell | None`** (MECH-17) is the goal of a Commander, Heavy or Scout on a `base_trip` (CAL-06, `base_run.roll_own_start`; until CAL-11 a Commander always had it), while it has `BASE_CAPTURE_SHOTS` (3) or more Shots and a Base left: a `draw_goal` over the range cells of its uncaptured neutral and enemy Bases, value 1.0. A held goal already on one of those cells stays until reached, with no new draw, so it ends when that Base is captured on the way. None for any other role (a Medic, Ammo, Heavy or Scout may still capture when in range), or with nothing reachable. `choose_goal_cell` runs it above the commitment and action goals; it does not stop the Commander shooting.

**`known_threats(player, all_alive, movement_ctx, tick, time_domain) -> int`** (MECH-17): the fresh remembered enemies (`_fresh_enemies`, so eliminated ones are dropped and they are read in tag-id order) whose remembered cell can see the player's cell (`MapContext.can_see`, in that direction). Memory only, no RNG.

**`hide_allowed(player, all_alive, movement_ctx, tick, time_domain) -> bool`** (MECH-17), for an Active Medic or Ammo, whom the caller checks. **Support survival:** it is True at once when `support_survival.hide_gate_open(role)` holds (`MEDIC_HOLDS_POSITION` for the Medic, `AMMO_HIDES_FREELY` for the Ammo, both on by default), so the rules below are the engine as it was: `not needed and (threatened or settled)`. **Needed:** another alive ally at or below `HIDE_NEEDED_SHARE` (50%, lower than the Defense line of 75%, at which a Medic could almost never hide) of what this support restores (`_resupply_share`: Medic lives, Ammo shots), read as they really are (behind the switches, so MECH-13 left it). **Threatened:** `known_threats > 0`. **Settled:** `_committed_goal` is None or on the player's cell. No RNG. Read by `combat.plan_action`.

**Holding.** A player on the Control rule who reaches a drawn goal returns their current cell from `mode_goal` for `CONTROL_HOLD_TICKS` (20), then draws again, which may pick the same cell. `choose_goal_cell` clears a reached goal and runs steps 2-4 again each tick, with action goals checked first, so reaching a goal is read from the commitment: `_committed_goal` on the player's cell, not an action goal, with expiry `HELD_GOAL_EXPIRY` (now in `time_constants`, because `modes` cannot import `pathfinding`). That starts `mode_hold_until = tick + 20`. The returned cell is not drawn, so it commits on the cadence and no full-map draw runs during the hold. The hold stands only while the commitment stays on the player's cell and is not an action goal, so an override or action goal ends it for good and the player is not frozen wherever that goal stopped. A Mode switch, a low-health Heavy's support seek and a Defense player's draw around a Heavy it now remembers end it too.

**`attack_tag_goal(player, all_alive, enemy_color, tick, time_domain="ticks", exclude=None)`** returns the nearest Attack target's remembered cell (Manhattan, ties by (row, col)) or None, for `_goal_from_action`'s `tag_player` / `missile_player` branch when the player is in Attack, which then draws a cell that sees it. Since CAL-02 D5 a target is a remembered enemy of any role that is not Downed inside its window, so the nearest one comes first whatever its role. `exclude` takes the Follow rule's `chased`. It replaces `_enemy_medic_goal`.

**`apply_mode_weights(player, weights)`** multiplies in place by `MODE_WEIGHT_MULTIPLIER` (1.25), rounded to int: Attack `tag_player`, Defense `resupply_ally`, Control `hold` and `capture_base`. A zero stays zero and a negative raw slot is left for `finalize_action_weights`. No RNG. `combat.plan_action` calls it straight after the role weight functions, before the stamina penalty and cooldown zeroing, only when `movement_ctx` is not None. The slot numbers mirror `combat._ACTION_IDX`, as `weights._HIDE_IDX` does.

**`trail_costs(player, all_alive, tick, time_domain="ticks") -> dict[Cell, float]`** gives `TRAIL_COST` (+3.0) for each cell in the `band` of an open Trail (`follow_rule.open_trail`) whose owner is an enemy in `all_alive` with a fresh memory entry (keyed by the enemy's `tag_id_key`) showing `downed` or `reset_window`, at most `RESPAWN_TICKS` (16) old. An unseen enemy, a stale or older entry, an entry with no `status` and a teammate's Trail give nothing. Trails that overlap cost the same as one, so the seeded shuffle of `all_alive` cannot change the result. No RNG. Every player avoids equally. Its callers and the cache rule are under `astar_advance_cached` above. **Tests:** `matches/tests/test_mode_trail_costs.py` (the A* cost, each `trail_costs` filter, the cache rule, scoring ignoring the overlay, seeded Syracuse rounds).

**Tests:** `matches/tests/test_modes.py` (defaults, dwell and cadence, each trigger row, the roll, commitments, the weight nudge and its place in `plan_action`, the tick-loop wiring on seeded Syracuse rounds, no-map rounds, each goal rule and fallback, Holding, `attack_tag_goal`, the Defense `resupply_ally` boundary, and `choose_goal_cell` with Modes). `matches/tests/test_live_captures.py` (MECH-17: `base_in_reach`, the capture weight on and off a map, `base_goal`, its place in `choose_goal_cell`, the neutral Control bonus, the unchanged capture rules, map-less rounds, live captures on Syracuse, serial == parallel). `matches/tests/test_hide_and_hold.py` (MECH-17: `known_threats`, the nuke weight, `hide_allowed`, the hide slot, leaving a hide, the Hold commitment and each way it ends, the hold baselines, seeded map-less rounds pinned from the commit before, a seeded Syracuse round).

## support_survival.py

**Support-survival switches (2026-11-06).** The LFS-01 Test set had the sim Medic eliminated in 99% of games (real 66%) and shot twice as often as real, and the Ammo eliminated in 87% (real 45%). Five switches, each a module constant, change one piece of how supports are targeted, positioned, hidden or remembered; the calibration sweep ran all 31 combinations on the Test set (1 round each, the best four at 3 rounds; results in `docs/lfstats-import.md`). Pure Python, imports only `time_constants`, so `modes`, `pathfinding`, `mechanics` and `round_loop` can all read it. Off, a switch leaves the engine exactly as it was.

| Switch | Default | Seam | Effect |
|---|---|---|---|
| `TARGET_PRIORITY` (T) | on | `mechanics.choose_tag_target` | `_priority_targets`: an enemy Medic is a target only while no other enemy in sight is Active, and then it is preferred. Weights `_PRIORITY_ROLE_WEIGHTS` (Commander / Heavy / Medic 10, Scout 6, Ammo 3) x `PRIORITY_ACTIVE_MULTIPLIER` (3) for an Active target. A hider in sight is a target like any other (MECH-23 removed the pass-over). |
| `HIDDEN_SUPPORT_CELLS` (H) | on | `modes._defense_goal` / `_defense_value` | Defense candidates are every cell within `SUPPORT_CELL_REACH` (2) steps of a cell that sees the remembered Heavy (`_within_reach`, a BFS over `get_adjacency()`), and both roles value a cell by `1 - los_rank` (hidden is good; the Ammo no longer prefers open cells). Since CAL-03 rule 5 the Medic's cells follow `_back_value` instead, so this switch is the Ammo's. |
| `MEDIC_HOLDS_POSITION` (M) | on | `modes.hide_allowed`, `pathfinding._goal_from_action` | `hide_gate_open("medic")`: the Medic may hide whatever its allies need and is never pulled out of a hide; `resupply_ally` sets it no walking goal. A low ally walks to the Medic on a Resupply visit (CAL-03 rule 6); a call-out (rule 7) still walks it. |
| `AMMO_HIDES_FREELY` (A) | on | `modes.hide_allowed`, `pathfinding._goal_from_action` | `hide_gate_open("ammo")`: the same gate for the Ammo, and the resupply walk of either role (`_goal_seeing(..., value_of=hidden)`) values a cell that sees the ally by `1 - los_rank`. |
| `TEAMWORK_CALLOUTS` (C) | off | `round_loop._broadcast_communication`, `stale_table` | `callout_chance`: the share chance is `communication x teamwork / 100`; `stale_table("ticks")` shortens the Medic and Ammo rows to `SUPPORT_STALENESS_TICKS` (30). Changed no cell once M + A were on. |

**Why THMA.** M + A together are what moves the supports (3-round Test run: Medic eliminated 1.00 -> 0.83 against a real 0.66, Medic uptime 0.45 -> 0.63 against 0.77, Ammo eliminated 0.89 -> 0.80 against 0.45; 15/36 cells, objective 0.144, the best run on the branch); neither alone does. T adds a little Medic hit diff and resupplies and never hurts; H alone was the one switch that made no cell worse. The cost is a quieter game: Ammo resupplies given 36 -> 30, Ammo times hit 26 -> 18, Heavy eliminated 0.48 -> 0.35, nukes 0.78 -> 0.59.

**CAL-03 (#588) doubles, known cost (2026-11-10).** On the default-stat rosters (Syracuse) the doubles window takes the Scout's planned Shots from 49.2 +/- 5.3 to 31.6 +/- 5.5 on seeds 1-4 (42.7 to 36.6 on seeds 1-12): each landed second Resupply restarts the receiver's reset. The empty-roll bug the engagement guard exists for reads 41.1 +/- 2.0 (37.3 on 1-12), so no floor separated it. CAL-03c (#591) re-measured with the Resupply visits: 58.4 +/- 13.0 as built on seeds 1-4 (58.8 +/- 5.8 on 1-12) and 91.8 +/- 10.6 with the bug (74.2 +/- 6.1): the bug now raises the Scouts' planned Shots, so `test_action_goals.py::TestEngagementGuard` keeps its floor of 40 as a plain engagement floor (no longer an expected failure), and `test_an_empty_tag_roll_sets_an_action_goal` catches the bug.

**CAL-03 (#588) HOLD and goal sharing (2026-11-10).** With HOLD and no Resupply visits (CAL-03b alone), a Commander, Heavy or Scout on step 1's low-resource walk stood on its support's true cell until the other support saw it too: 41.0% of team-ticks on the 12 seeded Syracuse rounds of `test_goal_scoring.py::TestSeededRoundsSpread` had two or more teammates on one goal. CAL-03c (#591) replaced the walk with visits (`resupply_visit.py`) and the test passes again under its 15% limit.

**CAL-03 (#588) doubles, permanent (no switch).** `DOUBLE_WINDOW_TICKS` (1) and `RESUPPLY_KIND` (Medic `lives`, Ammo `shots`). `double_window_open(teammate, supporter, tick) -> bool` is True when the receiver's `last_single` (a frozen `LastSingle(kind, tick, supporter, paired)`) is the other kind, from another supporter, unpaired, at most `DOUBLE_WINDOW_TICKS` old, and no Down came after it (`last_downed_time` is still the single's tick; the prototype's check, kept). `resupply_landed(teammate, supporter, tick, in_window)` is the record after a landed Resupply. Read by `combat.attempt_resupply` and `mechanics.choose_resupply_target`; the Resupply queue's combo now relies on it. Before, the receiver's reset blocked the second kind for 16 ticks, so doubles were 0.5% of Resupplies against a real 32.1%.

**CAL-03 (#588) supports stay on the floor, permanent (no switch).** The rules below have no on/off; their values are module constants.
- **Rule 2, idle trade** (`combat._idle_trade`, `IDLE_TRADE_RATE` 0.4): an Active Medic or Ammo on a map whose roll plans nothing (a `hide`, or a `resupply_ally` with no target) and whose gun is off cooldown Tags `choose_tag_target`'s pick with probability 0.4; a hiding support stops hiding. The rate draw comes only after a target is found.
- **Rule 3, Ammo anchor and seek** (`AMMO_ANCHOR_LIVES` 15, `AMMO_SEEK_MEDIC_LIVES` 6): at 15 lives or fewer the Ammo's Defense goal is `modes._back_goal` around its Medic's fresh remembered cell (before the Heavy rule); at 6 or fewer `choose_goal_cell` step 1 walks it to the Medic's true cell (not while it is on a Base run, MECH-26).
- **Rule 4, behind the front** (`pathfinding._goal_from_action`, `resupply_ally`): a support's Resupply walk skips every teammate a fresh remembered enemy can see; with none left it does not walk.
- **Rule 5, Medic back** (`modes._back_goal` / `_back_value`; `MEDIC_BACK_REACH` 3, `MEDIC_BACK_HIDDEN_WEIGHT` 0.5, `MEDIC_BACK_DEPTH_WEIGHT` 0.5): the Medic's Defense candidates are the cells within 3 steps of one that sees the Heavy, valued `0.5 x (1 - los_rank) + 0.5 x depth`, depth being the Chebyshev squares from the enemy Base scaled 0..1 over the candidates. No pull toward the Heavy, whatever `HIDDEN_SUPPORT_CELLS` says; `_defense_value` is now the Ammo's.
- **Rule 6, Resupply visits** (`resupply_visit.py`, below; `visit_share`, the `VISIT_*` constants).
- **CAL-04b (#600) visit pacing** (read by `resupply_visit.py`, below): `CRITICAL_COOLDOWN_TICKS` (80), a Critical visit's own cooldown after the last visit ended; `SATISFIED_SHARE` (2/3) and `SATISFIED_DOUBLES` (2), when a visit ends Satisfied. `Visit.doubles` counts the doubles received on the visit: `combat.attempt_resupply` adds one for each window Resupply (`in_window`, the second of a pair) to a player on a visit, so a double counts once whichever path delivered it (the queue's combo, partner follows, or two plans in one tick).
- **CAL-04c (#601) the Ammo leash** (`LEASH_SQUARES` 10, `LEASH_TICKS` 10): `combat._support_link` stamps the Ammo's `leash_far_since` the first plan it is more than 10 squares (Chebyshev) from its memory's cell for its Medic, and clears it within reach or with no remembered cell; `pathfinding._leash_goal` walks it back once the stamp is more than 10 ticks old (the first rule of `choose_goal_cell`, only a live Downed option before it; a hold or hide roll stays still). `round_probe`'s supports-apart and Medic-Ammo distance measures read `LEASH_SQUARES` too.
- **CAL-04c (#601) Join** (`pathfinding._join_goal`, no constant): an Active Medic or Ammo walks to see a visitor its partner sees and it does not; see `choose_goal_cell` under `pathfinding.py`.
- **Rule 7, call-out** (`resupply_visit.call_out` / `freshest_callout`, `CALLOUT_LIVES` 3, `CALLOUT_TICKS` 40).
- **Rule 10, backline position** (`resupply_visit.update_backline`).
- **Rule 8, HOLD** (`hold_allows(support, teammate, all_alive, second, movement_ctx) -> bool`, `CALLOUT_LIVES` 3): a support Resupplies a non-support only when the teammate is on a visit (`PlayerState.visit`, rule 6), has 3 lives or fewer, or the other living support is Active and sees it; and the Ammo also when its Medic is Eliminated, or not with it and the Ammo's memory of the Medic is missing or older than `LINK_STALE_TICKS`. Read by `mechanics.choose_resupply_target`, the Resupply queue's single fallback (the double is always allowed) and the Ammo's Resupply walk. With no Ammo alive, a Medic gives singles only at 3 lives or fewer.
- **Rule 9, support link** (`combat._support_link`, `pathfinding._link_return_goal`; `LINK_SQUARES` 6, `LINK_RETURN_TICKS` 60, `LINK_STALE_TICKS` 60): each plan (before a standing Hold returns, no RNG) a Medic or Ammo writes its partner's true cell into memory while within half the map diagonal (`map_context.comms_reach`). `medic_with_ammo(ammo, medic, movement_ctx) -> bool` is True with the Medic in the Ammo's sight or within 6 squares (Chebyshev); when it turns False the Ammo stamps `link_left_at`, cleared once it is True again (CAL-04c: the same plan stamps or clears the leash's `leash_far_since`, above). 60 ticks after leaving, the Ammo's goal is the nearest cell that sees the Medic's remembered cell (after the Downed option and CAL-04c's Join, ahead of the commitment; see `choose_goal_cell` under `pathfinding.py`).

**Helpers:** `stale_table(time_domain)` (the flag-aware `time_constants._stale_table`, read by `modes._fresh_entry`, `pathfinding._cell_from_memory` and `_known_enemies_from_memory`), `callout_chance(actor)`, `hide_gate_open(role)`. CAL-04d (#602): `SUPPORT_ROLES` (`("medic", "ammo")`, the one copy, read by `combat`, `pathfinding`, `resupply_visit` and `round_probe`), `partner_role(role) -> str` (the other support role: `ammo` for a Medic, else `medic`) and `own_teammate(player, role, all_alive)` (*player*'s living teammate in *role*, not itself, or None; read by `combat._support_link` / `_partner_follows`, `hold_allows`, `pathfinding._join_goal` / `_leash_goal`, `resupply_visit._own_supports` and `round_probe`).

**Tests:** `matches/tests/test_support_survival.py` (each switch on and off at its seam; the `on` / `off` fixtures monkeypatch the constants). Tests of the engine as it was turn the switches off: the `test_off_*` tests by name, and the MECH-07 / MECH-17 rule classes (`test_modes.py::TestDefenseGoal`, `TestDefenseResupplyGoal`, `TestDefenseFallsBackToControl`, `TestSupportsThroughChooseGoalCell`; `test_hide_and_hold.py::TestHideAllowed`, `TestHideSlot`, `TestLeavingAHide`; one `test_goal_selection.py` test) through the `switches_off` fixture in `matches/tests/conftest.py`. Turning the defaults on re-pinned `test_hide_and_hold.py::TestMapLessRoundsAreUnchanged` (target priority changes map-less draws) and the Scout floor in `test_action_goals.py::TestEngagementGuard` (70 -> 50, re-measured with `scripts/mutate.py --measure` at the 1 ft scale).

---

## resupply_visit.py

**CAL-03 rules 6, 7 and 10 (#588, #591), permanent (no switch).** Map rounds only; no rule here draws RNG. Pure Python: imports `support_survival` at module level and `resupply_queue._is_in_los` / `_is_available` when called. The constants live in `support_survival.py`.

**Rule 6, the Resupply visit** (`visit_step(player, all_alive, movement_ctx, tick) -> "hide" | "move" | "request" | None`, called by `combat.plan_action` once per plan of a Commander, Heavy or Scout, after a standing Hold returns). The state is `PlayerState.visit`, a frozen `support_survival.Visit(phase, started, arrived, goal, backline_done, doubles)` (plus `opening`, CAL-09; `phase` a `VisitPhase`: `"wait" | "go" | "at"`; CAL-04d types `LastSingle.kind` and `RESUPPLY_KIND`'s values as `ResupplyKind`, `"lives" | "shots"`), `visit_next_tick` (the cooldown) and `critical_visit_next_tick` (a Critical visit's cooldown, CAL-04b).
- **Start:** Active, and lives at `visit_lives_share(player)` or shots at `visit_share(player)` of the cap or less (CAL-13: `visit_lives_share` is `visit_share`, or the Role's `VISIT_LIVES_SHARE` when higher: Scout 0.65), with `tick >= visit_next_tick`. At `VISIT_SEEK_SHARE` (0.3) or less (`is_critical(player) -> bool`, also read by `round_probe`) it is a **Critical visit**, which ignores `visit_next_tick` and needs only `tick >= critical_visit_next_tick` (CAL-04b, #600: `CRITICAL_COOLDOWN_TICKS` 80 after the last visit ended; before CAL-04b it had no cooldown at all). This replaced `choose_goal_cell`'s step-1 walk to a support's true cell (decision 51). `visit_share` is `VISIT_BASE_SHARE (1/3) + VISIT_SPREAD (0.1) x (decision_making - 50) / 50`, clamped to [`VISIT_SHARE_MIN` 0.15, `VISIT_SHARE_MAX` 0.5].
- **Opening visit (CAL-09, `OPENING_DOUBLES`):** at tick 0 every Commander (1), Heavy (2) and Scout (1) starts a visit (`Visit.opening`) whatever its Lives and Shots, since real teams resupply beside their supports before going out. It ends after that many Combo resupplies, or `OPENING_MAX_TICKS[role]` after the start (CAL-16: 14 for a Commander or Scout, 30 for a Heavy; 60 for everyone before), and starts neither cooldown. An empty `OPENING_DOUBLES` turns it off.
- **Enough lives (CAL-13, `ENOUGH_LIVES_SHARE` 0.67):** `has_enough_lives(teammate, supporter, movement_ctx)` is True for a Medic and a teammate above that share of its lives cap, on a map. That teammate gets no lives from the Medic's own pick (`choose_resupply_target`), from a request (`resupply_queue`), or as the Medic's half of a double (`combat._partner_follows`); an Ammo's shots still come. A person playing (`is_live`) is always served. No RNG. Tests: `test_lives_where_needed.py`.
- **`wait`:** before arrival, while a living support is not Active, the player hides.
- **`go`:** to its `backline_cell` first (Commander and Scouts; `backline_done` once reached), then `visit_goal`: the nearest cell (Manhattan, then the cell) that sees both supports' cells, remembered else true (decision 28), else one that sees the Medic's, else that cell. Every roll but a Tag becomes `only_move`. **Unstick:** on that goal with no support in sight it forgets their remembered cells and its `backline_cell`, and draws the goal again.
- **`at`:** a support sees the player (`arrived` is stamped once). In every support's sight its goal is its own cell; else the cell that sees both (unstick on it forgets only the unseen support's cell, and the `backline_cell`). It requests (`request_resupply`, while it can be resupplied) when every living support is Active and sees it, or `VISIT_WAIT_TICKS` (20) after arrival with a seeing support Active (a single, decision 45); otherwise it holds, hidden.
- **End** (`end_visit(player, tick, reason)`: `visit = None`, `visit_next_tick = tick + VISIT_COOLDOWN_TICKS` 160 and `critical_visit_next_tick = tick + CRITICAL_COOLDOWN_TICKS` 80, whatever the reason). Every caller names the reason, a `VisitEnd` (CAL-04a, #599; the reason changes nothing in the engine, `round_probe` reads it): `"satisfied"`, `satisfied(player, visit) -> bool` (CAL-04b, #600: Lives and Shots each at least `SATISFIED_SHARE` (2/3) of the cap, or `visit.doubles >= SATISFIED_DOUBLES` (2); no RNG); `"timeout"`, `VISIT_TIMEOUT_TICKS` (60) after arrival; `"max"`, `VISIT_MAX_TICKS` (120) after the start (these three from `_over`, which returns the first that holds in that order, else None); `"no_support"`, no living support left (with one left the visit goes on; from `visit_step`); `"eliminated"`, an Elimination (`down.record_down`, calling through the module; a Down does not end a visit, a departure on #588); `"round_end"`, the round's end (`end_open_visits`, called by `BatchSimulator._simulate_round`). A full pack is Satisfied (CAL-04b); before, `_over` ended a visit only on a full pack, which a shots-started visit almost never reached.
- **Request weight:** on a map a non-support's `request_resupply` weight is 0 outside a visit.
- **The roll** (`combat._visit_choice`): a Tag roll stands; a `request` that can be resupplied becomes `request_resupply`; any other roll goes through `combat._VISIT_ROLLS` (one key per `VisitAction`: `hide` -> `hide`, `move` -> `only_move`, `request` -> `hide`; CAL-04d).
- **The Medic takes cover (CAL-09, `MEDIC_TAKES_COVER`):** `combat._medic_takes_cover(player, choice, tick)` turns, from `MEDIC_COVER_FROM_TICK` on (CAL-16: 240, two minutes), an Active Medic's `resupply_ally` or `tag_player` into `hide` while a remembered enemy can see its cell (`known_threats`). A visitor that sees it is still resupplied. No RNG.
- **Partner follows** (`combat._partner_follows`, decision 43): a single to a visiting player is followed in the same tick by the other support's, when that support is available (`resupply_queue._is_available`: Active, Shots, off cooldown, sees the player); the double window lets it land, and it adds one to `visit.doubles` (CAL-04b).
- `choose_goal_cell` returns `visit.goal` ahead of step 1 (after the nuke reaction).

**`nearest_cell(cells, here) -> Cell | None`** (CAL-04d, #602): the cell of *cells* nearest *here*, Manhattan then the cell, or None with no cells. The one copy of that key: `visit_goal`, `modes.attack_tag_goal` and `pathfinding._link_return_goal` / `_leash_goal` / `_join_goal` (each with `or <its fallback cell>`) call it. No RNG. Beside it, `manhattan(a, b) -> int` (its key, and `_join_goal`'s nearest-visitor key, ties on `tag_id`) and `chebyshev(a, b) -> int` (the leash's squares: `combat._support_link`'s `leash_far_since` stamp, `_leash_goal`'s within-reach filter, `round_probe`'s supports-apart and Medic-Ammo distance), and `sees(player, support, movement_ctx) -> bool` (the true-LOS test the visit, the call-out and `round_probe._readiness` share).

**Rule 7, call-out** (`call_out(player, all_alive, movement_ctx, tick) -> bool`, `freshest_callout(support, all_alive, tick)`): an Active player at `CALLOUT_LIVES` (3) or fewer with a living own support, none of which sees it, turns every non-Tag roll into `hide` and puts a frozen `support_survival.Callout(caller, cell, tick)` at the front of each support's `support_callouts`. A support's `resupply_ally` walk (`pathfinding._goal_from_action`) goes first to a cell that sees the freshest call-out from a teammate still at 1-3 lives and at most `CALLOUT_TICKS` (40) old, unless a remembered enemy sees that cell (rule 4); this walks the Medic too, whatever `MEDIC_HOLDS_POSITION` says. The walk is the scored `_goal_seeing` draw, as the Resupply walk is.

**Rule 10, backline position** (`update_backline(player, all_alive, movement_ctx)`, each plan of a Commander or Scout, before a standing Hold returns): `backline_cell` becomes its Medic's cell when it sees the Medic, else the cell of the seen Heavy / Ammo / Medic nearest the centroid of those it sees; seeing none it keeps the old one. A Heavy is part of the backline and keeps none.

**Tests:** `matches/tests/test_resupply_visit.py` (each start condition, the Critical visit's cooldown (`TestTheCriticalCooldown`), `is_critical` (`TestIsCritical`), the cell distances (`TestCellDistances`), each Satisfied condition (`TestSatisfied`), the doubles count (`TestDoubleCounting`), each exit with its one cooldown, each end reason passed to `end_visit` and `_over`'s order (`TestVisitEndReasons`), the phases, the goal and its fallbacks, unstick, the `plan_action` choice and the request weight, the step-1 walk gone, partner follows, the backline, the call-out and its walk, a seeded round ending with no visit open); `visit_share` in `test_support_survival.py::TestVisitShare`.

---

## nuke_calls.py

**Who knows a Nuke is coming (SM5-07).** `spread(pending_nukes, all_alive, tick, movement_ctx)` runs
once a tick just before `round_loop._apply_nuke_reaction_flags`, which gives no reaction roll to a
player in `nuke.unaware`.

- At the first tick after the activation every enemy draws how long it takes to notice:
  `DELAY_TICKS` (2 to 6) from the activation, kept in `PendingNuke.noticed_at` by `tag_id_key`.
- An enemy with the Commander in sight (`enemies_in_sight`) notices at once, and rolls
  `support_survival.callout_chance` each tick to make a **Call-out**: teammates within
  `comms_reach` notice at once too. No roll when everyone knows, nor for a person's slot.
- It carries only the news. Where the Commander is goes by `player_memory` as before.
- `last_enemy_nuke` (SM5-03) and `nuke_detonates_at` are set for everyone as before.

## nuke_arming.py

**How a Commander arms a nuke (CAL #558, 2026-11-06/07).** Pure Python; imports `support_survival` (the staleness table) and `time_constants` (the respawn window); read by `weights._get_commander_weights`, `player_state.is_resupplyable_at`, `down.record_down` and `BatchSimulator._use_special`. With the 20 SP gate alone, half the nukes fired were cancelled by a tag during the 8 to 14 tick fuse (12 Test rounds: 2.58 fired, 1.29 cancelled a Commander-round), because the Commander kept shooting, drawing reactions, and the MECH-06 activation broadcast sent every enemy toward its cell (that broadcast was removed on 2026-11-07: the activation now only sets the enemies' `reacting_to_nuke` flag, and a reacting enemy walks to the Commander only if they actually saw it or a teammate called it out).

| Switch | Default | Seam | Effect |
|---|---|---|---|
| `HIDE_WHILE_ARMING` | on | `weights._get_commander_weights` (last step) | While `arming(player, second)` (a Commander whose `special_active_until > second`; a Down zeroes it, so a Downed Commander is never arming) every slot is 0 and `hide` is `ARMING_HIDE_WEIGHT` (100). Since MECH-23 the hide walks: the Commander goes out of the sight of the enemies it remembers while the fuse runs (`hiding.py`). The hide carries no miss chance, no target pass-over and no Lock gate: in sight, the arming Commander is shot, picked and Locked like anyone else. Off, the vector is the ordinary one. |
| `MIN_CELLS_FROM_KNOWN_ENEMY` | 0 (off) | `may_arm` -> `far_from_known_enemies(player, second, time_domain)`, read with the SP gate in `_get_commander_weights` | The Commander arms only when every non-stale enemy in its memory (`support_survival.stale_table`) is at least this many cells away, straight line. Measured at 20 on Syracuse (2026-11-07): closed on 97% of the eligible ticks, tag cancels halved, detonations and the calibration objective worse; at 10, no change. Off a map, or with no memory, the gate is open. |
| `REQUIRE_ENEMY_3HIT_DOWN` | off | `may_arm` -> `an_enemy_3hit_is_down(player, all_alive, second)` | The Commander arms only while an enemy Commander or Heavy is not Active (Downed inside the 16-tick respawn, or eliminated). Measured: cancels 31% -> 28%, detonations unchanged, objective 0.134 -> 0.132; in the arena an enemy 3-hit is down at 70% of activations against a 60% base rate, so it stays off (`docs/lfstats-import.md`, "When Commanders fire"). |
| `NO_RESUPPLY_WHILE_ARMING`, `RESUPPLY_WHILE_ARMING_CHANCE` | on, 0.10 | `resupplyable(player, second)` from `PlayerState.is_resupplyable_at`; `fuse_lit(player)` from `BatchSimulator._use_special` | A Resupply resets the pack and ends the nuke (`combat._reset_resupplied`), in the arena as here; real teams avoid it (4 of 978 real activations, 0.4%), the sim's own Medic and Ammo did it 0.62 times a round, 45% of all sim cancels. On, an arming Commander is not resupplyable, so `choose_resupply_target` passes it over and `attempt_resupply` gives it nothing, bar the nukes whose slip roll came up: `fuse_lit` rolls once per nuke with the chance (the owner, 2026-11-07: "some chance to resup during nuke arming, like 1-2%, based off real games"). Per nuke, not per attempt, because the supports try about five times a nuke (21 refusals a round); a flagged nuke is reached by a Resupply about one time in ten, so 0.10 realizes 1.2% of nukes ended by their own supports (59 of 503 flagged, 6 resupplied; 0.015 realized none in 500). Measured as a hard refusal with the SP draw: cancels 31% -> 20% of nukes fired, detonated 3.11 -> 3.10 a round with fewer fired (4.44 -> 3.88). |
| `SP_BANK_DRAW`, `SP_BANK_EXTRA` | on | `banked_enough(player)` from `may_arm`; `fuse_lit` spends it | Each nuke draws its SP threshold, 20 plus one entry of the table (`draw_sp_threshold`), the first time the Commander holds 20 SP, keeps it on `nuke_sp_threshold` and fires at or above it. The table is the real SP-at-activation shape (20: 31%, 21: 13%, 22-24: 26%, 25-29: 14%), without its 16% at 30 or more since CAL-16, because those draws were often never reached; the gate floor `_commander_nuke_gate` moved from `> 20` to `>= 20` with it. Measured: SP at activation 20 / 21 / 22-24 / 25-29 / 30-39 / 40+ went from 0 / 74 / 23 / 1 / 0 / 0% to 26 / 15 / 29 / 17 / 9 / 4%; SP left at the end of a round 10 -> 16. Off, every Commander fires from 20 SP. |
| `AFTER_DOWN_BOOST`, `AFTER_DOWN_BOOST_TICKS` | 2.0, 20 | `just_back_from_down(player, second)` in `_get_commander_weights`, after the gate | Four fifths of real nukes start within about 12 s of the Commander coming back from its own Down (41% 5-10 s after the Down began, 39% 10-20 s). Inside the window `RESPAWN_TICKS <= second - last_downed_time < RESPAWN_TICKS + 20` the open `use_special` weight is multiplied; it never opens a closed gate. Measured: off, 24% of sim nukes start 5-10 s after the Down began and 35% 10-20 s; at 2.0, 28% and 31% (fired 3.88 -> 3.97 a round, cancelled 20% -> 21%, detonated 3.10 -> 3.14); 3.0 gave the same as 2.0. A hard gate on the window (fire only then) left 18 SP unspent and did not lower the cancel rate. 1.0 is off. |

Also from the same study, not a switch: `down.record_down` zeroes an arming Commander's `special_active_until`, so a missile Down ends the nuke as a tag does (the missile path used to leave it and that nuke detonated, 1 to 3 a round).

Measured on the same 12 rounds: nukes cancelled 1.29 -> 0.75 a Commander-round, detonated 1.29 -> 1.58 (real 2.79), Commander tags 50 -> 43. Two prototypes were measured and not kept: walking to a low-sight-line cell near a teammate before arming (fewer nukes fired, no fewer cancelled: 2.25 fired, 0.96 cancelled), and that walk plus the hide (2.12 fired, 0.79 cancelled). The owner's direction (2026-11-06): find a hidden spot or hide behind teammates while nuking; the hide is the part that pays. Full-set numbers in `docs/lfstats-import.md`.

**Tests:** `matches/tests/test_nuke.py::TestHideWhileArming` (the hide-only vector while arming, the ordinary one when the fuse has run out or the switch is off, `arming()` at the role and fuse boundaries); `::TestNukeArmingGates` (the distance gate reads memory distance, ignores stale and allied entries, is off at 0 and zeroes `use_special`; the 3-hit gate reads enemy Commander / Heavy only, the respawn window and eliminations, and zeroes `use_special` until one is down); `::TestNukeArmingRules` (an arming Commander is not resupplyable through `is_resupplyable_at`, `choose_resupply_target` and `attempt_resupply`, bar the per-nuke slip roll of `fuse_lit`; the 20 SP floor; the bank table's shape, `banked_enough` drawing once per nuke and `fuse_lit` spending it from `_use_special`; `just_back_from_down` and the `AFTER_DOWN_BOOST` multiplier, never opening a closed gate; `record_down` and `_complete_missile` ending the nuke).

---

## engagement.py

**Engagement switches (CAL-02, spec #563, 2026-11-08).** The sim's players tagged and were tagged far less than the arena's: 287 Tags a round against 403 over the 128 Internationals 2026 Test games, the Commander taking 29 against 59. Pure Python, no imports; read at call time (`engagement.DEFENDER_LEARNS_ATTACKER`, never `from ... import`) so a probe or a test can flip it. Off, the engine is exactly as it was.

| Switch | Default | Seam | Effect |
|---|---|---|---|
| `DEFENDER_LEARNS_ATTACKER` | on | `shot.resolve_shot`, phase 7 (the Hit cascade), after the attacker's `_update_player_memory` and `_broadcast_communication` | The attacker is written into the defender's memory (cell, role, status, as any sighting through `round_loop._update_player_memory`) and the defender rolls its own call-out (`_broadcast_communication`), so a Reaction and the next tag goal have a target. Inside the same `ctx.movement_ctx is not None and ctx.all_alive` guard as the attacker's write, and after it, so a map-less round draws nothing new and its fingerprints hold. Measured on the Test games (one round, seed 42): Tags a round 288 -> 299, times tagged Commander 28.7 -> 31.3, Scout Tags 26.1 -> 27.4. |

**Early shot (MECH-08).** `EARLY_SHOT_TICKS` (2; 0 turns it off with no RNG drawn), `EARLY_SHOT_MAX` (0.5) and `early_shot_chance(game_awareness)`, which falls in a straight line from `EARLY_SHOT_MAX` at 0 to 0 at 100. On a map, a `tag_player` roll with nobody Taggable in sight looks for a Downed enemy in sight that turns Taggable within `EARLY_SHOT_TICKS` and that `may_tag` allows (`combat._early_shot_target`, the soonest first), and rolls that chance to fire at it too early (`shot.resolve_early_shot`).

**Call-outs of news and Focus fire (MECH-14).** `CALL_OUT_NEWS` (on): `round_loop._broadcast_communication` shares the highest-priority enemy the caller sees this tick, and only without one an older memory; before, an old sighting of the Heavy hid every newer one. `FOCUS_WEIGHT` (3; 1 turns it off) and `FOCUS_TICKS` (6): `focus_weights` multiplies the weight of a target `under_fire` (hit by a teammate within the window, not Down yet, `PlayerState.last_hit_time`) in both draws of `mechanics.choose_tag_target`. No extra RNG. Tests: `matches/tests/test_focus_fire.py`.

**Why.** CAL-02 decision 12 (spec #563, D4): a real player who is tagged sees the flash and the direction, so an exchange has two sides; the sim's defender stood blind while only the attacker learned a cell. The two other CAL-02b rules are not switches: the Attack table hunting every role (`modes._ATTACK_TARGET_VALUES`, D5) and the Medic's opening tag weight of 15 (`weights._MEDIC`, D6).

**Known cost (2026-11-08).** On the default-stat rosters of `round_probe` (Syracuse, seeds 1-4) the three rules together take the Scout's planned Shots from 43.7 to 38.8, under the engagement guard's floor of 40 (`test_action_goals.py::TestEngagementGuard`): the switch off gives 44.3, the old Attack table 33.1, the old Medic weight 42.3. `scripts/mutate.py --measure` puts the empty-roll bug the guard exists for at 35.8 +/- 6.7 against 38.8 +/- 1.1 as built, so no floor separated the two on that tree alone, and the floor test failed there. With CAL-02a merged (queued Reactions and Follow-ups fire, the cooldown counts ticks) the floor holds again: 45.6 +/- 6.2 on seeds 1-4 and 41.2 +/- 2.9 on seeds 1-12, so the test carries no marker (`TestEngagementGuard` has the dated note; spec #563, D9(v)). The map-less fingerprints of `test_hide_and_hold.py` move with the Medic weight alone (its action roll draws differently from the first tick); the switch and the Attack table leave them untouched.

**Tests:** `matches/tests/test_player_memory.py::TestDefenderLearnsAttacker` (after a Hit on a map the defender's memory holds the attacker's cell, role, status and timestamp and its teammate hears the call-out; a map-less Hit writes nothing; with the switch off nothing is written while the attacker's own write stands).

---

## teammates.py

**MECH-14 teammates look after each other** (GLOSSARY.md **Status call**, **Cover**). Map rounds only; `LOOK_AFTER = False` turns all of it off with no RNG drawn.

- **`call_status(player, all_alive, movement_ctx, tick) -> bool`**, for every living player in the tick loop, after the sightings: a player at `LOW_SHARE` (1/3) of its lives cap or `LOW_SHOTS_SHARE` (1/2) of its shots cap or less, or a Commander who is Down, tells the teammates within `comms_reach`. One `support_survival.callout_chance` roll a tick until it is said, then quiet for `CALL_EVERY_TICKS` (10). Each hearer keeps the last `StatusCall(lives, shots, cell, down, tick)` per teammate in `PlayerState.status_calls`; `heard` returns it for `CALL_TICKS` (40).
- **`cover_weights(...)`**: an Active enemy who can see where a teammate low on lives called from weighs `COVER_WEIGHT` (3) times as much in both draws of `mechanics.choose_tag_target`, after Focus fire. No RNG.
- **`cover_goal(player, all_alive, movement_ctx, tick)`**: a Heavy or Scout (`COVER_ROLES`), Active, with shots and not low itself, within `COVER_FEET` (40) of a caller low on lives and unable to see it, goes to cover it with `COVER_CHANCE` (0.5), one roll a call. It draws one cell that sees the caller (`PlayerState.cover`) and stays there while the teammate keeps calling from a cell it can see.
- **`needs(support, mates, movement_ctx, tick)`**: whom a support could walk to on a `resupply_ally` roll or a nuke reaction: `(mate, share, cell)` by what it sees now, then by what the mate said. It knows nothing of anyone else.
- **`heavy_for_free(ammo, mate, all_alive, tick)`**, read by `support_survival.hold_allows` on a map: an Ammo Resupplies its Heavy alone, without waiting for the Medic, while it knows its Commander is out of action (`commander_down`: Eliminated, or Down by its call or by what the Ammo last saw, less than `RESPAWN_TICKS` ago). `FREE_HEAVY = False` turns it off.

**Tests:** `matches/tests/test_teammates.py`; serial == parallel: `test_batch_sim.py::TestMech14TeammatesDeterminism`.

---

## boldness.py

**SM5-03 playing to your own lives and shots, and to the enemy's.** Map rounds only, no RNG. `DEPTH_WEIGHT = 0` turns the first part off, `FINISH_WEIGHT = 1` the second.

- **`boldness(player, all_alive, tick)`**, -1 (go back) to 1 (push), for a Commander, Heavy or Scout; 0 for a support. The lower of the lives and shots shares of the cap, scaled from `CAREFUL_SHARE` (1/3, -1) to `BOLD_SHARE` (2/3, 1), times `resource_awareness / 100`. While `nuke_is_likely` it counts `NUKE_LIVES` (3) fewer lives.
- **`nuke_is_likely`**: the enemy Commander is alive (known to all) and `NUKE_LIKELY_TICKS` (400) have passed since its last nuke was due (`PlayerState.last_enemy_nuke`, set by `round_loop._apply_nuke_reaction_flags`: everyone hears one), or since the start.
- **`with_depth(player, value_of, ...)`** adds `DEPTH_WEIGHT` (0.4) x boldness x (2 x depth - 1) to a goal's value. `depth_of` is 0 at the own Base and 1 at the enemy's, by the walk to each. Used by the Attack and Control draws (`modes`) and the Tag and Missile goals (`pathfinding._goal_from_action`).
- **`stays_back`**: at `STAY_BACK` (-0.25) or less, a Tag or Missile Action with no remembered enemy does not search near the enemy Base; the Mode goal applies.
- **`finish_weights`** (in `mechanics._teamwork`): an enemy the player knows to have `FINISH_LIVES` (3) lives or fewer weighs `FINISH_WEIGHT` (2) times as much in `choose_tag_target`. It knows what it last noticed (`round_loop._observe_lives`, by `resource_awareness`) or heard, for `LIVES_KNOWN_TICKS` (60); a sighting that notices nothing keeps the older number (`lives`, `lives_at` in `player_memory`).

It moves goals, not Modes: MECH-19 owns when a player is in Control. When a player leaves for its supports is still `support_survival.visit_lives_share`.

**Tests:** `matches/tests/test_boldness.py`; serial == parallel: `test_batch_sim.py::TestSm503BoldnessDeterminism`.

## home_arena.py

**CAL-18 home arena advantage.** `ArenaMap.site` (blank: no home side) travels on `MapContext.site`. `_make_players` passes each player's `home_site` and four stats (`HOME_STATS`) through **`home_stats(stats, home_site, arena_site)`**, which adds `HOME_BONUS` (2, up to 100) for a home player. **`is_home`** compares without case and treats the generator's and the LFstats import's names for one site as the same (`_SAME_SITE`). A saved Round's `roster_snapshot_json` holds the stats with the bonus in and no home site, so a replay never adds it twice; `live_bundle._roster` adds it the same way for a new live game. No RNG.

**Tests:** `matches/tests/test_home_arena.py`, serial == parallel included.

## composure.py

**SM5-05 losing with little adaptability.** Map rounds only, no RNG, simulated players only (not `is_live`). `HIT_COST = 0` and `DECISION_COST = 0` turn it off.

- **`strain(player)`**, 0 to 1: `(1 - adaptability / STEADY)` x `margin / FULL_DEFICIT` (at most 1) while the last score broadcast says the player's team is behind; 0 from `STEADY` (50) adaptability on. The broadcast stores the gap as `score_broadcast_state["margin"]` (`round_loop._apply_score_broadcast`, every 180 s), so strain moves only when a score is called. `FULL_DEFICIT` is 5,000 points.
- **`hit_cost`**: `HIT_COST` (15) x strain off the hit roll (`shot.resolve_shot`), before elevation and stamina.
- **`decision_making`**: up to `DECISION_COST` (half) of the stat off the action spread (`combat.plan_action`). Other readers of `decision_making` are unchanged.

**Tests:** `matches/tests/test_composure.py`; serial == parallel: `test_batch_sim.py::TestSm505ComposureDeterminism`.

---

## knowledge.py

**MECH-13 players act on what they saw or heard.** On a map a decision about a teammate reads what the player sees now, then the newest of its `player_memory` entry and the teammate's last Status call, never where the teammate really is. `KNOWN_ONLY = False` turns it off. Pure, no RNG. Without a map, or sight lines on it, everything reads the true state as before.

- **`mate_cell(player, mate, movement_ctx)`**: where the player thinks the teammate is, however old the news; None when it has none. Read by the Resupply visit (`resupply_visit._support_cell`), the walks to the own Medic (`pathfinding._own_medic_cell`) and the crowding term (`goal_scoring._teammate_marks`).
- **`seems_active(player, mate, movement_ctx, tick)`** and **`remembers_down(player, mate, tick)`**: whether a Down it saw or heard of could still be on (`RESPAWN_TICKS`). A visitor waits only for a support it thinks is Down.
- **`in_touch(player, mate, movement_ctx)`**: within `comms_reach`. Needed to know where a teammate is going (crowding), and for one support to know whom the other sees (Join, `hold_allows`).
- **`forget_empty(player, in_sight, visible)`**, each tick before the sightings: a teammate's remembered cell the player can see without the teammate on it becomes None, so readers of a teammate's entry must take a None cell. `FORGET_EMPTY = False` turns it off. An enemy's cell stays until it is stale: one who just left a cell is still about (forgetting those too raised eliminations; `docs/lfstats-import.md`).
- **`sighting(seen, tick)`** makes every `player_memory` entry.
- **Finding a support.** A player on a Resupply visit with a living support out of its sight also makes Status calls (`teammates.call_status`), and a support in range who hears any Status call answers with its place. A visitor with no idea where its supports are walks to its own Base.
- **Action weights** (`weights._elsewhere`): whether an ally is in the player's zone is read from the remembered `zone`.
- **Still known to all:** who is Eliminated, and the last two enemies' sightings in a Hunt.

**Tests:** `matches/tests/test_knowledge.py`; serial == parallel: `test_batch_sim.py::TestMech13KnowledgeDeterminism`.

---

## mechanics.py

Pure game-mechanic functions consumed by `BatchSimulator` (the sole simulator post-SIM-09). No Django imports. The duck-typed interface is preserved so the same helpers also work on `PlayerRoundState` instances when called from serializer / MVP / analytics paths.

**`shot_cooldown(player, second) -> float`** — returns the minimum gap between shots: 0.0 for rapid-fire scouts (special active), 1.0 for heavies, 0.5 for everyone else. **`cooldown_ticks(player, tick) -> int`** is that gap rounded to whole ticks (Heavy 2, every other role 1, a rapid-fire Scout 0), the one conversion `plan_action`'s cooldown gate, the tick loop's Overwatch gate and the deferred shot queues in `shot.py` share (CAL-02 review).

**`choose_tag_target(player, all_alive, second, movement_ctx=None, *, los_filter=None) -> player | None`** — returns a random weighted enemy target. `los_filter` is a callable `(actor, candidates, movement_ctx) -> list`; falls back to same-zone filtering when not provided. Role weights: Heavy=8, Commander=5, Ammo=Scout=3, Medic=1. **MECH-10:** a player the picker Chased (`follow_rule.may_tag` False) is dropped before the weighted draw, so the Chaser picks someone else. **Support survival (`support_survival.TARGET_PRIORITY`, on by default):** the candidates then go through `_priority_targets` (a Medic only when no other candidate is Active; since MECH-23 a hider is not passed over) and the weights become `_PRIORITY_ROLE_WEIGHTS[role] x 3` for an Active target, `x 1` otherwise. See `support_survival.py` above.

**`choose_resupply_target(player, all_alive, second, movement_ctx=None, *, los_filter=None) -> player | None`** — returns a teammate to resupply, weighted by resource deficit × role. `los_filter` has the shape of `choose_tag_target`'s. `combat.plan_action` passes `_get_los_targets` on map rounds (MECH-17: a Resupply needs line of sight); with no filter, on a map-less round, teammates must share the player's zone. Returns `None` when all of them are at full resources. Candidates must be `is_resupplyable_at` (Active, and since 2026-11-07 not a Commander whose nuke fuse runs, bar the 10% of nukes whose slip roll came up: `nuke_arming.NO_RESUPPLY_WHILE_ARMING`, `RESUPPLY_WHILE_ARMING_CHANCE`). **CAL-03 (#588) HOLD:** the candidates then go through `support_survival.hold_allows`, so a single goes only where HOLD lets it (see `support_survival.py`).

**`choose_zone_change(player, all_alive) -> int | None`** — returns a target zone index when the player is critically low (≤ 30%) on lives (seek Medic) or shots (seek Ammo). Returns `None` when no reactive movement is warranted.

### Tests

`matches/tests/test_mechanics.py` covers all four public functions.

---

## combat.py

Shared combat resolution used by `BatchSimulator` (the sole simulator post-SIM-09). No Django imports — operates on duck-typed player state objects and emits events through an optional `emit_event` callable rather than writing to a specific storage backend.

### Visibility helpers (moved from `simulation.py`)

**`_can_tag_through_windowed_wall(r1, c1, r2, c2, zone_grid, wall_meta) -> bool`** — Bresenham line walk. High wall (0) → always False. Windowed wall (5): checks facing vs attack axis.

**`_get_los_targets(actor, candidates, movement_ctx) -> list`** — Returns candidates visible to actor. Uses `sight_data` frozenset lookup, extended by windowed-wall aperture check. Falls back to same-zone when no map is active.

**`_get_base_interaction(player, movement_ctx) -> int | None`** — Returns `base_id` (15=neutral, 14/13=opposing) of the first capturable base in range, or `None`.

**`elevation_hit_modifier(attacker_elev, target_elev) -> float`** — public pure formula: `max(0.5, 1 - 0.1 * max(0, target_elev - attacker_elev))`. Importable for testing.

**`_elevation_hit_modifier(attacker_row, attacker_col, defender_row, defender_col, movement_ctx) -> float`** — MAP-09 wrapper; returns 1.0 when no map or either cell is None.

### Action index constants

`_ACTION_IDX` and `_CHOICES` define the **10-slot** action array (indices 0–9): `tag_player`, **`only_move`** (renamed from `change_zone`, MOVE-01 — same index 1), `hide`, `capture_base`, `use_special`, `resupply_ally`, `missile_player`, `request_resupply`, **`hold`** (MOVE-03 — index 8), **`dodge`** (MECH-24 — index 9, appended last; non-zero only for the target of a live Lock, see `plan_action` below). `request_resupply` (index 7) is available to all 5 roles; weight is non-zero only when the player needs resources (Ammo players are locked to requesting lives; Medic players to requesting shots). Fulfilled asynchronously by `resolve_resupply_requests` in `resupply_queue.py` at end of tick. **MOVE-03 ([ADR-0009](../../../docs/adr/0009-hold-overwatch.md), GLOSSARY.md):** `hold` (index 8) puts the player in **Overwatch** — it sets the transient `is_holding` flag and is **Stationary** (no **Advance** while holding). On a map round it is a commitment of `HOLD_TICKS` (**MECH-17**, under `plan_action` below); on a map-less round it **carries over** like `is_hiding`, until a non-`hold` Action is rolled or a Down/respawn force-clears it. Every slot `random.choices` sees is ≥ 0 after `finalize_action_weights` (SIM-12); the raw role output may still carry one negative slot, see **weights.py** above. The **Overwatch shot** is resolved in `BatchSimulator` by reading the path-commitment route cache (`PlayerState._last_step_cells`).

### Combat actions

**`plan_action(player, all_alive, second, movement_ctx=None, *, save_player=None, time_domain="seconds", lockers=()) -> list`** — Returns a list of planned action dicts for the player at this tick. **MECH-24:** `lockers` is the locking players of every live Lock on this player, in `ctx.missile_locks` insertion order (`BatchSimulator._plan_action` builds it per player each tick, no RNG; every other caller passes nothing and plans as before). Non-empty, the draw gets the Dodge share (`weights.apply_dodge_share`: `DODGE_SHARE_RESET` 0.40 in the Reset window, `DODGE_SHARE_ACTIVE` 0.13 when Active). **MECH-24b, the three responses** (before the Dodge share, through `weights.apply_boost_share`, so the Dodge share still holds exactly): (1) **shoot back**: an Active target whose Shot is ready (Active, `final_shots > 0`, the cooldown passed: the test that keeps `tag_player` non-zero) gets **`SHOOT_BACK_SHARE`** 0.50 on `tag_player`, and any `tag_player` roll of a locked Active target, boosted or not, aims its first tag plan at `lockers[0]` (`_shoot_back_target`, no RNG) when `may_tag` allows it and the locker is Taggable, else `choose_tag_target` picks as before; a rapid-fire Scout's second tag plan always picks through `choose_tag_target`; (2) **hide**: a Reset-window target on a **map round** gets **`LOCKED_HIDE_SHARE`** 0.35 on `hide` (map-less, `hide` is unchanged); it is the existing `hide` Action and `hide_cell`, and a hider who walks out of the locker's sight ends the Lock through the existing `sight` save; (3) **leave the Hold**: the Hold commitment also needs `not lockers` (see **Hold** below). Tests: `matches/tests/test_locked_responses.py`. A `dodge` roll returns exactly `[{"type": "dodge", "actor": player}]`, ends a hide by the hide-exit rule like any non-hide roll, and is kept by `_visit_choice` and by the 1-3 lives call-out (which turns any other non-tag roll into `hide`). Updates `player.last_chosen_action`; clears `is_hiding` (calling `save_player(player)` when provided). Used by `BatchSimulator`'s per-tick loop. **MECH-15:** the `capture_base` branch is gated on `player.is_active_at(second)` — a player in the **Respawn cooldown** (Downed, not yet active) **plans no base capture** (map path and 3-zone fallback alike), mirroring the `use_special` active-gate one branch down. Base capture was the one deliberate Action that previously leaked while down; the chokepoint `capture_base` and the round-end `award_bases` are unchanged. **SM5-02:** the `tag_player` and `resupply_ally` branches are gated the same way, and the check comes before `choose_tag_target` / `choose_resupply_target`, so a Downed player draws no target RNG (the Action roll itself still happens). **MECH-10:** the `missile_player` candidate list drops players the actor Chased (`follow_rule.may_tag`). **MECH-17:** on a map round, before the weights run, it sets `player.base_in_reach`: Active, `_get_base_interaction` finds a Base, and 3+ Shots or an Ammo. `PlayerState.can_capture_base_in_current_zone` returns it when it is not None, else the zone logic, so on a map a capture weight appears only when a capture can happen, and a map-less round keeps the zone rule. It also sets `player.known_threats` (`modes.known_threats`), which the Commander's nuke weight and the hold baseline read. **CAL-03 (#588):** on a map a Medic or Ammo first runs `_support_link` (rule 9, before a standing Hold returns; no RNG; CAL-04c: the Ammo's `leash_far_since` stamp too), and a support's `hide` roll or empty `resupply_ally` falls back to `_idle_trade` (rule 2; see `support_survival.py`).

**CAL-02a bug B (2026-11-08):** with `time_domain="ticks"` the cooldown gate converts `shot_cooldown` to whole ticks (`int(round(cooldown / TICK_SECONDS))`: Heavy 2, every other role 1, a rapid-fire Scout 0) before comparing it with `second - last_shot_time`; until then it compared a tick gap with seconds and blocked only a second Shot in the same tick, so a Heavy could fire every tick. The seconds domain is unchanged, and `BatchSimulator._collect_overwatch_attempts` converts its gate the same way (`test_mechanics.TestPlanActionCooldownGate`, `test_hold_overwatch.TestOverwatchFiringCap`).

**MECH-17, map rounds only (a map-less round replays as it did):**

- **Hold.** A `hold` roll sets `player.hold_until = tick + HOLD_TICKS`. While `tick < hold_until`, the player is Active, has Shots, is not `reacting_to_nuke` and is not locked (`lockers` empty, MECH-24b), `plan_action` runs the stamina checkpoint (the hit roll reads it), then skips the weights and the draw, spends no RNG, sets `last_chosen_action = "hold"` and returns the hold plan. Any other case clears `hold_until`, `is_holding` and the commitment, and that tick rolls as usual. A Resupply ends a Hold this way: it restarts the Respawn cooldown, so the player is not Active. `down.record_down` clears `hold_until` too. A player who is not Active gets a `hold` slot of 0, so cannot start one. On a map a player out of Shots or reacting to a Nuke gets a `hold` slot of 0 too, since that Hold could not stand.
- **Hide.** For an Active Medic or Ammo whose `modes.hide_allowed` is false, the `hide` slot is 0 for this roll and the player leaves a hide it is in, whatever it rolled. An Active non-support also leaves on an `only_move` roll. Otherwise the old rule holds: a roll other than `hide`, `only_move` or `resupply_ally` ends a hide, except while a Downed option is live (`plan_is_live`). A player who is not Active keeps to the old rule, and non-supports' hide weights do not change. If every slot is 0, `finalize_action_weights` still falls back to `hide`.

EventLog candidate: all four combat helpers below dropped their `emit_event=None` callable kwarg and now take a required `ctx: RoundContext`. They call `ctx.events.*` verbs directly. The local `_actor_meta` / `_target_meta` / `_build_meta` copies that used to live here are gone — EventLog owns the metadata shape.

**`attempt_resupply(tagger, teammate, second, *, ctx) -> None`** — Applies a resupply: Ammo restores shots, Medic restores lives (per `_AMMO_CHART`/`_MEDIC_CHART`). Cancels any active special on the teammate. Emits via `ctx.events.resupply_ammo(...)` / `.resupply_lives(...)`. **SM5-02:** a tagger that is not Active gives nothing (no state change, no event); this covers the plan path and the request queue. **CAL #558 (2026-11-07):** a Commander whose nuke fuse runs is not resupplyable either (`PlayerState.is_resupplyable_at` reads `nuke_arming.resupplyable`), so neither branch touches it and the nuke is not reset, unless that nuke's slip roll came up (`nuke_resupplyable`, 10% of nukes; about 1.2% of nukes end up resupplied in the fuse). The receiver's pack reset is `_reset_resupplied` (cooldown restart, shields, special cancel), which also (**MECH-10**) starts a Follow rule Trail before the `last_downed_time` stamp and stamps `last_resupplied_at`. **CAL-03 (#588) doubles:** while `support_survival.double_window_open(teammate, tagger, second)` the receiver takes the other kind although that reset has started; each landed Resupply sets the receiver's `last_single` (`support_survival.resupply_landed`, the old record marked `paired` when it completed a double). `mechanics.choose_resupply_target` admits a teammate the same way.

**`capture_base(player, base_id, second, movement_ctx=None, *, ctx) -> bool`** — Range-checks the player's cell against `base_sight_data`, deducts 3 shots, awards 1001 pts, and updates `neutral_base_destroyed` / `opposing_base_destroyed`. Emits via `ctx.events.base_capture(..., metadata_extras={"shots_remaining": ..., "points_scored": ..., "base_type": ...})`. Returns `True` on success. RV-06b: `base_type` names the base hit, so the Playback map draws the capture to it: base_id 13 -> `"red"`, 14 -> `"blue"`, 15 -> the first of `neutral_1` .. `neutral_4` whose base-sight set holds the player's cell. A neutral capture with no movement context (or no player cell) omits the key. Persistence only: no RNG draw, no decision change. Awarded captures (`award_bases`) carry no `base_type`.

**`award_bases(player, second, *, ctx) -> None`** — Awards any uncaptured bases to a surviving player at round end. Emits via `ctx.events.base_capture(..., description="X awarded neutral/opposing base", metadata_extras={"awarded": True})`; the `awarded` mark is what the Scoring burst label reads (IMPORT-09).

**Missile Lock (MECH-21, spec #583, [ADR-0050](../../adr/0050-a-lock-is-not-a-launch.md); GLOSSARY *Lock*).** A player holds at most one Lock, in `ctx.missile_locks` keyed by `player_id`. Nothing is spent at the start; the Lock launches after `LOCK_TICKS` (2 ticks, 1.0 s), where `BatchSimulator._complete_missile` spends the missile and always hits. A Lock that ends any other way writes one `lock_cancelled` row with the tick and the reason; one still open at round end writes nothing.

**`start_missile_lock(attacker, defender, second, movement_ctx=None, *, ctx) -> PendingMissileLock | None`** — Gates: attacker Active, defender Taggable, `final_missiles > 0`, no MECH-10 Chase ban (`may_tag`), sight at the start. A hider in sight can be Locked (MECH-23 removed the hiding gate). A Lock already on the same defender holds: `None`, no row. A Lock on another defender is cancelled with `"retarget"` only once the new gates pass, and the new Lock starts on that tick; if they fail, the old Lock holds. On a start it writes `locking`, stores the Lock and **spends nothing**.

**`cancel_missile_lock(ctx, locker, tick, reason) -> PendingMissileLock | None`** — removes the locker's Lock and writes `lock_cancelled`; `None` (no row) when the locker held none. Draws no RNG.

**`cancel_missile_locks_involving(ctx, player, tick) -> int`** — cancels the player's own Lock and every Lock on them, returning how many: `"out"` when `player.final_lives <= 0`, else `"down"`. Called by `down.record_down` (every Down) and by `_reset_resupplied` (a Resupply restarts the receiver's Respawn cooldown, so no launch could land: `"down"`; a MECH-21a addition to the spec, #583).

**`tick_missile_lock(lock, tick, movement_ctx) -> "pending" | "launch" | "sight"`** — run by `BatchSimulator._advance_missile_locks` at the top of each tick, before planning, over a copy of `ctx.missile_locks`. With no sight, a failed `special_usage` save returns `"sight"` (the loop cancels). Otherwise it counts down and returns `"launch"` at 0. It reads no lives. On `"launch"` the loop first re-checks the launch gates, so every Lock still ends in one row: a locker not Active or a target not Taggable is `"down"`, a Chase ban (`may_tag`) is `"sight"` (spec #583 gap, owner 2026-11-09; `record_down` already ends most). Then the Lock is removed and `_complete_missile` runs, writing `missiled` at `T + LOCK_TICKS`. **MECH-24:** the launch rolls no dodge and draws no RNG (the passive `survival` roll is deleted); the target dodges with the **Dodge** Action instead (`resolve_dodge` below).

**`resolve_dodge(dodger, ctx, tick) -> list[bool]`** (MECH-24, spec #611) — the tick loop's `dodge` dispatch branch, imported by name into `simulation/entrypoints.py`. For each Lock in `ctx.missile_locks` whose defender is the dodger and that is still live (in insertion order; a Lock already ended earlier in the dispatch is not rolled, and neither is a Lock started on this tick by a plan dispatched before the Dodge: `PendingMissileLock.started`, so each Lock gets one roll, on its locked plan tick), one `random.random() * 100 < flexibility / 2` draw (25% at flexibility 50); a success is `cancel_missile_lock(ctx, lock.attacker, tick, "dodge")` (no missile spent), a failure writes nothing and the Lock runs on. Returns one entry per roll, True for a success. `survival` does not enter. A Lock started at T ends in a dodge at T+1, the target's one locked plan tick. The dodger is **Stationary** that tick (`_advance_player`) and plans no Shot, but stays Taggable at the normal hit chance.

**Trigger pulls.** `shot.resolve_shot` (every kind) and an active `capture_base` (the branch that spends the shots and writes `base_capture` with `shots_remaining`) cancel the player's Lock with `"shot"` before their own row. `award_bases` does not. Every other roll (move, hide, resupply, special, a missile roll on the same target) holds.

---

## role_constants.py

Pure Python, no imports. Single source of truth for all role-level constants.

| Constant | Type | Purpose |
|----------|------|---------|
| `ROLE_STATS` | `dict[str, dict[str, int]]` | `shot_power` and `shield` per role |
| `MAX_LIVES` | `dict[str, int]` | Maximum life count per role |
| `MAX_SHOTS` | `dict[str, int]` | Maximum shot count per role |
| `SPECIAL_COST` | `dict[str, int]` | Special-charge cost to fire a nuke/power-boost per role |

Imported by `teams/models.py`, `matches/models.py`, and `matches/sim_helpers/player_state.py`. Changing a role's stats here propagates everywhere automatically.

---

## time_constants.py

Pure Python, **zero imports** (no Django, no other `sim_helpers` modules). The single source of truth for every absolute time constant in the simulator, introduced by TIME-01 so the constant-by-constant audit is one reviewable file and future raw-seconds regressions are blocked at import.

| Constant | Value | Purpose |
|----------|-------|---------|
| `TICKS_PER_ROUND` | `1800` | Round duration (15 min at 0.5 s/tick) |
| `SURVIVED_SENTINEL` | `1801` | `was_eliminated_at` value meaning "never eliminated" (ticks + 1) |
| `RESPAWN_TICKS` | `16` | Full respawn cooldown after a life loss (8 s) |
| `NOT_TARGETABLE_TICKS` | `8` | Not-targetable (cannot-be-Tagged) front portion of the cooldown (4 s); gates `is_taggable_at`. The Reset window is the derived `[NOT_TARGETABLE_TICKS, RESPAWN_TICKS)` span. |
| `ENDGAME_RUSH_TICKS` | `1680` | Tick at which `weights.py` triggers the endgame rush (was `second >= 840`) |
| `SCORE_BROADCAST_PERIOD_TICKS` | `360` | MECH-06 score-broadcast period (180 s) |
| `GOAL_RECOMPUTE_PERIOD_TICKS` | `4` | MOVE-04 **Goal commitment** cadence (2 s) — steady-state `choose_goal_cell` recompute period; reactive overrides bypass this and run every tick. Phase is **expiry-based** per-player (`expires_at_tick = tick + N`), **not** a global `tick % N == 0`. See [ADR-0010](../../../docs/adr/0010-goal-commitment-via-tick-cadence-throttling.md) |
| staleness | `120` / `30` | MECH-06 memory staleness — Heavy/Medic/Ammo `120`, Scout/Commander `30` (60 s / 15 s) |
| `HOLD_TICKS` | `7` | MECH-17: the length of a map-round **Hold** (3.5 s), tuned by `round_probe` (the spec's first value was 6; see #550) |
| `LOCK_TICKS` | `2` | MECH-21: the only Lock length (1.0 s): a Lock started at T launches at the top of T+2. `PendingMissileLock`'s default and the `locking` row's `metadata.lock_ticks` read it |

(Other constants follow the same pattern, e.g. the medic-under-fire alert window.) Imported by `weights.py` (endgame rush, score broadcast), `support_survival.py` (`_stale_table`, which `pathfinding.py` and `modes.py` read through `support_survival.stale_table`), `player_state.py`, and `BatchSimulator` — all now consume tick-valued constants from here rather than inline numeric literals. **`_stale_table(time_domain)`** returns the role-to-threshold table: `_STALE_THRESHOLD_TICKS` for `"ticks"`, the seconds table `_STALE_THRESHOLD` otherwise (MECH-07 moved all three here from `pathfinding`).

---

## score_calculator.py

**`calculate_mvp(player_state) -> float`** — SM5 MVP formula extracted from `PlayerRoundState.get_mvp`. Accepts any duck-typed object exposing the standard `PlayerRoundState` attributes (works with both ORM instances and `PlayerState` dataclasses). `PlayerRoundState.get_mvp` now delegates here. Test with `matches/tests/test_mvp.py::TestCalculateMvp` — no Django ORM or test DB required for pure formula tests.

**`mvp_components(ps) -> dict[str, float]`** (HX-05) — the same formula by part, one entry per scoring rule. `calculate_mvp` is their sum rounded to 2 places; add a rule here, never in `calculate_mvp`.

---

## highlights.py

**RV-02 auto-flag highlights builder.** Pure Python — **no Django imports, no I/O, no RNG**.

**`build_highlights(events, result, *, round_ticks, name_by_id, team_by_id) -> list[dict]`** — scans a round's events and result and returns the per-round **Highlight** list (GLOSSARY.md). Inputs: `events` is the **in-memory event-dict buffer** the simulator built during the round (NOT ORM rows); `result` is the round result dict (supplies `team_elimination` via `red_eliminated`/`blue_eliminated` + `eliminated_at`); `round_ticks` is `TICKS_PER_ROUND` (1800); `name_by_id` / `team_by_id` are id→name / id→team maps passed in so the function emits NAME strings and a per-event team while staying pure (an absent id resolves to `None`). Returns a flat list sorted by tick ascending, each record the fixed 7-key shape `{kind, tick, team, actor, target, points, label}`. **Six kinds:** `nuke_detonation` (discriminated by `event_type=="special"` + `metadata["targets"]` + `points_awarded==500`; the activation row is not flagged), `nuke_cancelled`, `medic_reset`, `first_elimination`, `team_elimination` (from `result`, not the `dead` event), `scoring_burst` (forward `[t, t+60)` 60-tick window, maximum single-team gross points; none when there were no point events). **Base captures are not a highlight kind** (routine point-grabs — surfaced in the events-log timeline instead); their points still feed the `scoring_burst` sum. IMPORT-09: a window holding **Base awards** (`base_capture` with `metadata["awarded"] is True`) adds `" (N from base awards)"` to the burst label; numbers in that label have thousands separators. Called by `BatchSimulator._flush_to_db` after the RES-04 `cell_occupancy_json` block, with the result persisted via a second `GameRound.save(update_fields=["highlights_json"])`. The `nuke_cancelled` / `medic_reset` event rows it reads are emitted server-side from the `BatchSimulator._record_down` chokepoint (converted **static → instance** for RV-02). Tested by `matches/tests/test_round_views.py` — no DB required.

---

## pdf_report.py / pdf_charts.py / round_series.py

The round report PDF (RV-03) and its chart section (RV-05). All three are pure (no Django), subprocess-guarded by a no-Django-imports test. `round_series.build_round_series` ports the events page's per-player series; `pdf_charts` renders them with matplotlib's object-oriented API (never `pyplot`); `pdf_report.build_round_report` lays the tables and, when `chart_series` is present, the four charts out with ReportLab, importing `pdf_charts` lazily. Detail: [`docs/agents/matches/round-views-and-analytics.md`](../../../docs/agents/matches/round-views-and-analytics.md) (**RV-03**, **RV-05**).

## map_context.py

`MapContext` is a typed `@dataclass` that replaces the former 11-key `movement_ctx` plain dict. It is constructed once per round by `matches.sim_helpers.map_loader.load_map_context` (or the legacy `build_movement_ctx` shim) and passed through the simulation call chain. All callers access it via domain-level methods rather than dict key lookups.

**`comms_reach(zone) -> float`** (module function, CAL-04d #602): the communication range, half the zone grid's diagonal in squares (`math.hypot(rows, cols) / 2`), `inf` with no grid. The one copy, read by `round_loop._broadcast_communication` and `combat._support_link` (rule 9).

### Fields (mirror the old dict keys)

`adj`, `spawn_cells`, `zone_data`, `sight_data`, `base_sight_data`, `cell_los_counts`, `high_los_cells`, `strong_spots`, `wall_meta`, `team_spawn_pools`, `elevation_grid`, and (MOVE-08) `feet_per_square` — the real-world feet a square covers, `zone_size x ArenaMap.feet_per_pixel` from `load_map_context` (`DEFAULT_FEET_PER_SQUARE` 5.0 for hand-built contexts and `from_dict`; Syracuse's fixture gives 1.0, 20 px at 0.05 ft a pixel).

### Domain-level accessors

- `walk_distances(start, limit=None) -> dict[cell, int]` (MOVE-06) — breadth-first walking distance in squares over `adj`, within `limit` when given; shared by the Downed option and the goal draw.
- `walk_row(start) -> np.ndarray` and `cell_index()` (CAL-07): the same distances as a read-only array over the floor cells, -1 for unreachable, kept per start. `goal_scoring.score_candidates` reads it. Every `_`-prefixed cache stays out of a pickle (`__getstate__`), so a worker's copy of the map stays small.
- `squares(feet) -> int` (MOVE-08) — `max(1, round(feet / feet_per_square))`: every rule distance (Follow rule, Downed option) is a feet constant turned into this map's squares, so the scale holds on any grid size.
- `los_rank(cell) -> float` (MOVE-08) — the share of the other cells whose LOS count is lower (0 = most hidden, 1 = most open); the sorted counts and each cell's rank are cached on the context. Feeds the Downed option's Stay hidden weight.
- `can_see(from_cell, to_cell) -> bool` — frozenset lookup in `sight_data`.
- `cells_visible_from(cell) -> list[cell]` (MECH-07) — the cell's sight set as sorted cells (a `frozenset`'s order is PYTHONHASHSEED-randomised, so sort for serial == parallel); `[]` with no `sight_data` or no sight lines. Feeds the Medic / Ammo goal candidates.
- `on_main_floor(cell) -> cell | None` (MECH-17) — the cell when it is on the main floor, else the main-floor cell nearest it (Manhattan, then row, then column); None with no floor. Kept per cell. `goal_scoring.enemy_base_cells` walks from it, because a base can sit in a wall or open on a cut-off pocket.
- `elevation_at(r, c) -> float` — safe `elevation_grid` access, returns 0.0 on None/OOB.
- `base_in_range(cell) -> int | None` — checks `base_sight_data`; returns 15/14/None.
- `get_adjacency()`, `get_spawn_cells()`, `get_zone_data()`, `get_wall_meta()`, `get_los_count(cell)`, `get_high_los_cells()`, `get_strong_spots()`, `get_team_spawn_pools()`.

### Backward-compat bridges

- `MapContext.from_dict(d)` — construct from the legacy 11-key dict (used in tests).
- `to_dict()` — serialize back to dict format.
- `.get(key, default)`, `.__getitem__(key)`, `.__contains__(key)` — dict-style shims so old `movement_ctx.get("sight_data")` call sites still work without migration.

When `arena_map` is `None` (3-zone fallback), `movement_ctx` remains `None` — `MapContext` is only constructed when a map is active.

---

## pending_events.py

Typed `@dataclass` classes for the four pending-event queues used by `BatchSimulator`. Replacing raw positional tuples with named fields so new attributes (e.g. a nuke ID for MECH-05 cancellation tracking) can be added in one place.

| Class | Fields | Replaces |
|-------|--------|---------|
| `PendingMissileLock` | `attacker`, `defender`, `ticks_remaining` (`LOCK_TICKS`) | `(float, player, player)` |
| `PendingNuke` | `complete_time`, `player`, `cancel_logged` | `(float, player)` |
| `PendingFollowup` | `fire_at`, `attacker`, `defender`, `chain_depth` | `(float, player, player, int)` |
| `PendingReaction` | `fire_at`, `attacker`, `defender` | `(float, player, player)` |

`combat.py::start_missile_lock` returns a `PendingMissileLock` (was a raw 3-tuple) and stores it in `RoundContext.missile_locks`; `tick_missile_lock` counts it down once a tick, so a Lock started at tick T launches at T + `LOCK_TICKS` (T+2). `los_broken` is gone (MECH-21): a failed sight save ends the Lock on the tick it fails. **`LockCancelReason`** is the `Literal` of the `lock_cancelled` row's `metadata.reason`, and **`LOCK_CANCEL_REASONS`** = `get_args(LockCancelReason)` = `("sight", "dodge", "shot", "retarget", "down", "out")`; `cancel_missile_lock` and `EventLog.lock_cancelled` take the `Literal`, so mypy flags an unknown reason.

**CAL-02a bug A (2026-11-08):** `RoundContext.pending_followups` / `.pending_reactions` are the very lists `BatchSimulator._simulate_round` drains, and `shot.resolve_shot` appends to them, so the drain filters them in place (`queue[:] = [...]`) instead of rebinding the local name, which left every queued `PendingReaction` / `PendingFollowup` in an orphan list. `pending_nukes` is still rebound each tick, as the LFS-01a drain note relies on.

**RV-02:** `PendingNuke.cancel_logged: bool = False` is the **Nuke cancellation** de-dup flag (GLOSSARY.md). When a Commander with a live pending nuke is **Down**ed/disarmed, the `BatchSimulator._record_down` chokepoint (converted **static → instance** for RV-02) emits a single `nuke_cancelled` `GameEvent` and sets `cancel_logged=True` while **leaving the nuke in `pending_nukes`** — so the MECH-05 nuke-reaction/drain path is unchanged and the drain-else branch only emits when `not cancel_logged` (no double-log, no re-baseline).

---

## Pending-event drain (inlined)

The `drain_*` helpers that previously lived in `tick_engine.py` were three-line list partitions by tick comparison (`item.complete_time <= second` / `item.fire_at <= second`). Inlined into `BatchSimulator._simulate_round` as deepening candidate #3 (May 2026) — the module was a shallow Adapter (one line per drain at the call site, three near-identical functions in the module) so removing it costs ~6 lines at the call site and reads more naturally next to the resolution logic it feeds. Resolution behaviour (what happens to ready items) stays in the simulator and is unchanged.

### Parallel batch workers (SIM-07 / SIM-08)

`BatchSimulator._run_parallel` fans rounds out to `batch_round_worker`, the process-pool worker. **SIM-07:** `batch_round_worker` takes a per-round **int** seed and `random.seed(it)`s before simulating, so a given master seed yields identical games whether the batch runs serially or in parallel (guaranteed, tested property). Per-round seeds are derived from a deterministic `random.Random(master_seed)` seed chain in `run`. **SIM-08:** `batch_round_worker` additionally accepts the per-game `flipped` flag (the Orientation, deterministic by game index — never RNG-derived); when `flipped` is true it **swaps the precomputed red/blue rosters** before simulating, so the worker plays the same Orientation the serial path would. Serial and parallel runs therefore produce identical team-position aggregates **and identical `side_advantage`** for a given master seed. `score_round_worker` (the `score_averages` command path) remains out of SIM-07/SIM-08 scope — it does not take or seed an int seed, nor flip sides; seeding stays `random.getstate()`-based. It now takes the parent-built `MapContext` (or `None`) as a 4th args-tuple element and threads it into `_simulate_round`, so `score_averages --map` works under `--workers > 1`; this is the only change to it.

---

## spawn_assigner.py

Spawn cell assignment logic used by `BatchSimulator._make_players` (the sole simulator post-SIM-09). Extracted from the legacy `_build_spawn_assignments` so the implementation lives in one place; the `build_spawn_assignments` shim in `map_loader.py` delegates here for legacy callsites.

**`assign_spawn_cells(roster_roles, team_color, spawn_cells, team_spawn_pools) -> dict[int, tuple[int,int] | None]`** — role-priority, no-replacement drawing from the team's spawn pool. Returns `{roster_index: (row, col) | None}`. `None` means fall back to 3-zone placement.

Role priority:
1. Commander / Heavy → front of pool (closest to enemy base)
2. Medic / Ammo → back of pool (farthest from enemy base)
3. Scout → remaining cells

**`spread_shared_cells(players, adj)` (MOVE-05)** — called once at the round's start on a map: each player who shares a cell with an earlier one moves to the nearest free floor cell by walking distance. A cell off the floor has no neighbours, so players there stay. No RNG.

Private helpers `_draw_front`, `_draw_back`, `_overflow` replace the inner closures that previously captured outer-scope state.

`matches.sim_helpers.map_loader.build_spawn_assignments` is a one-line delegation shim that calls `assign_spawn_cells` (retained for legacy callsites; SIM-09 lifted it out of the removed `ResourceBasedSimulator`).

Tests: `matches/tests/test_spawn_assigner.py` — 15 unit tests, no DB required.

---

## resupply_queue.py

End-of-tick resupply fulfillment. Called by `BatchSimulator` after all players have chosen their action for the tick. No Django imports — operates on duck-typed player state objects.

EventLog candidate: dropped the `emit_event=None` callable kwarg (and the local `_actor_meta`/`_target_meta`/`_build_meta` copies + the `_do_resupply` dict-vs-kwargs adapter — all dead). Helper takes a required `ctx: RoundContext` and emits via verbs.

### Public function

**`resolve_resupply_requests(requestors, all_alive, second, movement_ctx, *, ctx) -> None`** — Processes all players whose `last_chosen_action == "request_resupply"` for the current tick. Mutates player state in-place; emits via `ctx.events.resupply_lives/.resupply_ammo` (inside `attempt_resupply`) and `ctx.events.combo_resupply` (at the combo-fire site).

Parameters:
- `requestors` — iterable of players whose action this tick was `request_resupply`.
- `all_alive` — all currently alive players (both teams); used to find candidate supporters.
- `second` — current simulation timestamp; used for cooldown checks and event timestamps.
- `movement_ctx` — `MapContext | None`; LOS checks use `movement_ctx.can_see` when a map is active, fall back to same-zone when `None`.
- `ctx` — `RoundContext` carrying the `EventLog` for all emits.
- `emit_event` — optional callable `(event_dict) -> None`; when provided, a `GameEvent`-compatible dict is emitted for every resupply resolved.

### Private helpers

**`_is_available(support, second, movement_ctx, requestor) -> bool`** — a support may answer when it has lives, is **Active** (`is_active_at`), has shots, sees the requestor and is off shot cooldown. **SM5-02:** the Active check replaced a seconds-era `second - last_downed_time <= 7`, which freed a support 7 ticks (3.5 s) into its 16-tick Respawn cooldown.

**`_priority_param(player) -> int`** — returns a numeric priority score for a requestor based on role: Heavy=4, Commander=3, Scout=2, Ammo=1, Medic=0. Used to build the priority queue.

**`_queue_priority(player) -> tuple`** — returns a sort key `(-_priority_param(player), player.tag_id)` for stable ordering in the queue.

### Fulfillment rules (same-tick)

A support player (Medic or Ammo) can fulfill a request in the current tick only when all of the following hold:
1. The supporter is alive and not currently deactivated (not in the reset window or respawning).
2. The supporter is in LOS of the requestor (via `movement_ctx.can_see` or same-zone fallback).
3. The supporter has `final_shots > 0` (has resources to give).
4. The supporter is not on a resupply cooldown for this tick.
5. CAL-13: a Medic answers nobody with enough lives (`support_survival.has_enough_lives`).

### Stress failure formula

`prior_count` is the number of requests earlier in this tick's queue: every one, both Teams' and unfulfilled ones included, not only those this supporter served. When it is ≥ 1, each available supporter rolls independently (`_stress_fail_pct`, SM5-01):

```
failure_pct = min(100, (200 - dm - teamwork) / 10 × prior_count)
```

where `dm` and `teamwork` are the supporter's stats, so a better supporter fails less: 0-20% per earlier request, 10% at the 50/50 default. A `random.random() * 100 < failure_pct` check determines failure; a failed supporter is unavailable for that request.

### Combo resupply

A combo resupply occurs when both an Ammo and a Medic are available for the same requestor in the same tick. The chance of a combo (rather than fulfilling each independently) is:

```
combo_chance = min(0.95, 0.20 + ammo_syn/100 × medic_syn/100 + ammo_eff/100 × medic_eff/100)
```

where `ammo_syn`/`medic_syn` are the respective `resupply_synergy` stats and `ammo_eff`/`medic_eff` are the `resupply_efficiency` stats of the two supporters. When the combo fires:
- Both supporters fulfill the request simultaneously; the requestor receives lives and shots. The Ammo's half lands through the double window (`support_survival.double_window_open`, CAL-03); the receiver's `last_downed_time` is no longer restored between the two calls.
- `player.combo_resupply_count` is incremented on the requestor, only when both Resupplies landed (CAL-03; it used to count every successful combo roll, 58 counted against 11 landed in a prototype run).
- A `GameEvent(event_type="combo_resupply", metadata={"medic_tag": ..., "ammo_tag": ...})` is emitted.

When the combo roll fails, a fallback gives a 75% chance of fulfillment by the priority-ranked supporter and a 25% chance by the other. Standard `resupply_lives`/`resupply_ammo` events are emitted as normal. **CAL-03 (#588) HOLD:** that single fallback (and a lone support's single) is given only when `support_survival.hold_allows(support, requestor, ...)`; a held single counts toward the stress tally like a served request. The combo is always allowed.

---

## map_loader.py

Map-loading helpers used by `BatchSimulator` (the sole simulator post-SIM-09 — [ADR-0002](../../../docs/adr/0002-two-simulation-engines.md) superseded) and the `score_averages` management command. Pure-Python free functions; Django ORM imports are **lazy** (inside the function bodies that need them) so the module itself is cheap to import. Behaviour and signatures are **identical** to the legacy `ResourceBasedSimulator.@staticmethod` versions they replaced — SIM-09 simply lifted them out of the deleted class and dropped the underscore prefix. The precedent (`spawn_assigner.py`) was a partial extract of one helper; `map_loader.py` completes the pattern.

### Public functions

**`load_map_context(arena_map) -> tuple[MapContext | None, int | None]`** — **primary entry point**. Returns `(map_context, zone_size)`; both are `None` when `arena_map is None` (3-zone fallback). Runs all ORM queries (zone config, base positions, sight lines, base sight lines, cell ranking, strong spots, spawn pools, elevation) and immediately constructs a `MapContext` — a single call replaces the legacy two-step `resolve_map_data → build_movement_ctx` pipeline. Raises `ValueError` for missing zone config, missing red/blue base, or missing sight lines (the `score_averages` command catches and re-raises as `CommandError`). Used by `BatchSimulator.simulate_match` / `simulate_single_round_detailed` / `run` / `save_games` and `score_averages`.

**`reachable_spawn_pools(pools, spawn_cells, adj)`** (LFS-01) — `load_map_context` passes the spawn pools through it: a spawn cell outside the largest connected floor area becomes the main-floor cell nearest that team's base (Manhattan, then row, column) not already in the pool, so the pool keeps its size and order. Syracuse at the earlier 30px grid cut red's base corridor off from the floor, and the four red players spawned there never moved or engaged. A pool already on the main floor is returned unchanged, so maps without a pocketed spawn (the 20px Syracuse fixture among them) replay identically.

**`reachable_base_sights(base_sights, adj) -> dict[str, frozenset[str]]`** (MECH-17) — `load_map_context` passes `base_sight_data` through it: a Base type with **no** range cell on the main floor gets the same number of main-floor cells nearest its range cells (Manhattan to the nearest, then row, then column). A type with any main-floor cell, an empty type, or no floor comes back unchanged. Syracuse's 6 red range cells sit in a pocket, so red's Base could not be captured live; blue and neutral are unchanged.

**`resolve_map_data(arena_map) -> MapData`** — legacy shim, still returns the `MapData` dataclass. New code should use `load_map_context` instead; retained because some tests and analytic paths still construct a `MapData` explicitly.

**`build_movement_ctx(zone_data, spawn_cells, *, sight_data, base_sight_data, cell_los_counts, high_los_cells, strong_spots, wall_meta, team_spawn_pools, elevation_grid) -> MapContext`** — legacy shim wrapping `MapContext` construction. Returns a `MapContext` (was a plain 11-key dict pre-MapContext refactor). New callers should prefer `load_map_context`.

**`zone_from_cell(row, col, spawn_cells: dict | None) -> int`** — returns zone index (0=red, 1=neutral, 2=blue) by Manhattan-distance proximity to base cells. Nearest base type wins; neutral bases take precedence when closer than or equidistant to both team bases. Returns `1` (neutral) when `spawn_cells` is `None`/empty or the red/blue base is absent. MECH-25: defined in the pure `map_context.py` (so `board_flip` imports it without Django) and re-exported here; import it from either.

**`build_spawn_assignments(roster_roles, team_color, spawn_cells, team_spawn_pools) -> dict[int, tuple[int, int] | None]`** — delegation shim calling [`spawn_assigner.assign_spawn_cells`](#spawn_assignerpy); retained for legacy callsites that referenced the method by name.

### Tests

`matches/tests/test_map_loader.py` pins the public surface (function names, signatures, error semantics). Broader behaviour coverage stays in `matches/tests/test_map.py` (its former `_load_map_context` / `_resolve_map_data` / `_build_movement_ctx` callsites are converted to the free-function names by SIM-09).

### History

Extracted from the deleted `ResourceBasedSimulator.@staticmethod`s by SIM-09 ([ADR-0002](../../../docs/adr/0002-two-simulation-engines.md) superseded). The five free functions — `load_map_context`, `resolve_map_data`, `build_movement_ctx`, `zone_from_cell`, `build_spawn_assignments` — are the renamed (drop underscore prefix) descendants of the former `ResourceBasedSimulator._load_map_context` / `_resolve_map_data` / `_build_movement_ctx` / `_zone_from_cell` / `_build_spawn_assignments`. Behaviour and signatures unchanged; all callsites (`BatchSimulator`, `score_averages`, tests) updated in lockstep.
