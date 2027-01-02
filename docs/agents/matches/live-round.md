# matches: Live round (LIVE-01 to LIVE-07)

A **Live round** is a simulated Round in which a person plays one slot. The other eleven are the
engine's own players. Plan: `PLAN.md` Phase 3.7.

## The engine, one tick at a time

`BatchSimulator._simulate_round` is three parts, and still draws the RNG in the same order:

- `_begin_round(red, blue, event_log, movement_ctx) -> RoundRun` spawns the players;
- `_step_round(run, tick) -> bool` plays one tick, true when a side is eliminated;
- `_finish_round(run)` totals the Round.

`RoundRun` (`matches/simulation/round_run.py`) holds what lives from tick to tick. Its `live_plans`
is the person's planned actions for the next tick; it is empty in every other Round.

## `LiveRound` (`matches/live_round.py`)

`LiveRound(red, blue, movement_ctx, seed)` takes the two sides of `GameRound.roster_snapshot_json`.

| Call | What it does |
|---|---|
| `run_to(tick)` | Plays with nobody in a slot: exactly the saved Round of that seed |
| `take_over(tag_id)` | Hands the slot to the person as it stands; `ValueError` for an unknown or eliminated player, a taken slot, or a second one unless `shared` |
| `step(action)` | Plays one tick with the person's action, returns `frame()` |
| `give_back(tag_id)` | The simulator plays the slot again |
| `frame()` | All twelve players and the events since the last frame, as JSON values |
| `save()` / `LiveRound.load(saved)` | A moment to play on from, RNG state included |

`action` keys, all optional: `path` (cells walked), `shots` (one entry a Shot: the enemy's
`tag_id`, or `None` for a miss), `resupply`, `lock`, `base`, `special`, `call`.

- The engine never moves, plans, reacts or follows up for a player with `is_live`.
- A person's Shot is `aimed`: it lands with no Hit roll and no sight check, because the client saw
  it hit. It resolves before the tick's other tag attempts.
- Each player row in `frame()` has `barred`, the rule that keeps a Shot at them from tagging:
  `"chased"` (Follow rule, `may_tag`, until 2 s after they are up), `"last"` (`same_target_barred`)
  or `None`.
- A Chase counts at most one square a square walked (`record_step`), for people and the simulator's
  own players alike.
- `call` sets `called_by` on the Medic and the Ammo the caller needs. They walk to the caller until
  they gave a Resupply, or for `CALL_TICKS`.
- `LiveRound(..., shared=True)` takes several people (`play`, `frame(tag_id)`) and checks what they
  claim: `shared-games.md`.
- The simulator's players have a heading and a sight cone (MECH-27, `PlayerState.heading`), so they
  can be surprised from behind. The person's slot sees all round: their screen decides that.
- `random` is module-level, so two `LiveRound`s in one process may not take turns without `save` /
  `load`.
- The client decides movement and hits, so a Live round is never evidence for a score table.

`pack_map` / `unpack_map` carry a `MapContext` as JSON, so the module runs in a browser (Pyodide)
with no ORM. The prototype ran one tick in 0.02 to 0.06 s there, and the same seed gave the same
events as CPython.

Tests: `matches/tests/test_live_round.py`.

## Sending it to the browser (`matches/live_bundle.py`)

- `simulator_files()` is the source of every module the engine imports, as text, with small
  stand-ins for `django`, `core.models`, `matches.models` and the save helpers. **A new import in
  the engine must resolve there**: `test_api_live_round.py` plays a Round from the files alone, in a
  Python with no site-packages, and compares it with the server's.
- numpy is optional in `goal_scoring.py` and `map_context.py`, with a plain-Python path that picks
  the same goal. A change to one path needs the other; `test_goal_scoring.py` runs both.
- `live_payload(game_round)` raises `NotPlayableError` with a reason the page shows.
- `new_game_payload(team_red, team_blue, arena_map)` (LIVE-07) is the same for a game with no Round
  behind it, plus the names and the twelve to pick from. Its `seed` is `None`: the worker draws one
  at every join, so "Play again" is another game. A player on both teams is refused, because the
  page tells players apart by id.
- `desktop/laserforce.spec` ships the engine's `.py` files as data, because the Desktop App serves
  them too.

## The Play screen (`frontend/src/app/matches/drop-in/`)

`/rounds/:id/play?t=<seconds>`. Nothing is saved.

`/rounds/new-game/play?team_red=&team_blue=&arena_map=` (LIVE-07) is the same page with the route's
`data.newGame`: tick 0, starting lives, no Playback to compare with, and both teams' scores on the
result card. `/rounds/new-game` picks the setup: the shared setup form, kind `'play'`, map required.

| File | What it holds |
|---|---|
| `live.worker.ts` | Pyodide in a web worker: replays to the moment, then one `step` a tick |
| `live-simulator.ts` | The page's side. Every drop-in has a number; an answer to an older one is dropped |
| `drop-in-game.ts` | The game, no DOM: movement, aim, Shots, sight, sounds, what the events show |
| `arena.ts` | Walls, rays and walking |
| `drop-in-painter.ts` | The canvas, in the `--lf-arena-*` tokens (dark in both modes): arena, crosshair, nuke, DOWN words |
| `drop-in-markers.ts` | One player as Playback draws them: shields, lives, shots, missiles, special, down clock |
| `drop-in-sounds.ts` | Plays `public/sounds/drop-in/*.mp3` |
| `drop-in-stage.ts` | Mouse, keys, thumbs, the frame loop, the numbers under the arena |
| `drop-in-settings.ts` | Settings and keys, in `localStorage` (`lf-drop-in`) |
| `slot-picker.ts`, `drop-in-play.ts` | The twelve players to pick from, the result card, the key help; shared games use them too |
| `drop-in.ts` | The page: pick a player, wait, play, result card |

- Every 0.5 s the page sends what the person did and gets the next frame. When the answer is late
  the game stands still; it never skips.
- The Pyodide files are copied from `node_modules/pyodide` to `/pyodide/` by `angular.json`. The
  first visit downloads about 13 MB before compression; nothing loads them until the page opens.
- At the moment of joining, every player's score and lives are compared with the Playback snapshot.
  When they differ, the page says that the simulator has changed since the Round was played.
- Getting to 1:00 took about 5 s and to 14:45 about 32 s in a cloud container; it starts while the
  person picks.

### The result card (LIVE-05)

- Each frame carries `mvp`: the person's MVP score once they are out or the Round is over, `null`
  before. `score_calculator.simulated_mvp(player_state, result)` works it out with no ORM, so it runs
  in the browser too; the LFStats calibration uses the same function. Shared games show it as well.
- After a Drop in, `comparisonOf(game, round)` (`drop-in-play.ts`) sets the person's **whole** Round,
  including what the slot had done before they joined, next to the saved one: score, MVP, tags, when
  they went out, both teams' scores. A person who goes out early sees the scores of that moment
  against the saved final ones. The lines above the table count from
  the join, so the MVP is only in the table; a new game (LIVE-07) has no table and lists it there.

### What the person is told, and when

- **A Shot answers at the click.** `claim` shows the tag, the hit mark and the sound at once, from
  `barred` and what the page knows; `settleClaims` compares it with the next frame and says so when
  the simulator disagrees ("They tagged you first", "Someone else got them first").
- A click during the reload is kept and fires when it ends; a click shorter than a frame counts.
- The crosshair is red, with a tone, only on an enemy a Shot would tag now. A Shot at one it would
  not tag says why: "Still down" (first 4 s), "You tagged them last" (Same-target rule) or "You
  followed them" (Follow rule). A followed enemy has a broken amber ring, also once they are up.
- **Being down shows no number** (Andrew, 2026-12-30). The pack goes dark with a clock on it: grey
  while nobody can tag them, amber after. Special, shots and missiles show on the person and
  teammates only.
- A charging nuke has a bar and a siren that ends at the detonation. The detonation is a flash in the
  Commander's colour, a wave and the lives lost. `prefers-reduced-motion` drops the shake and softens
  the flash.
- The sounds come from `tools/audio/generate.py` of Andrew's own `fps_sm5` repository (pack style B),
  saved as MP3. That tool makes them from code; none is a recording.
