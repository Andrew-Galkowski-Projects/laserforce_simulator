# matches: Live round (LIVE-01)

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
| `take_over(tag_id)` | Hands the slot to the person as it stands; `ValueError` for an unknown, eliminated or second player |
| `step(action)` | Plays one tick with the person's action, returns `frame()` |
| `frame()` | All twelve players and the events since the last frame, as JSON values |
| `save()` / `LiveRound.load(saved)` | A moment to play on from, RNG state included |

`action` keys, all optional: `path` (cells walked), `shots` (one entry a Shot: the enemy's
`tag_id`, or `None` for a miss), `resupply`, `lock`, `base`, `special`, `call`.

- The engine never moves, plans, reacts or follows up for a player with `is_live`.
- A person's Shot is `aimed`: it lands with no Hit roll and no sight check, because the client saw
  it hit. It resolves before the tick's other tag attempts.
- `call` sets `called_by` on the Medic and the Ammo the caller needs. They walk to the caller until
  they gave a Resupply, or for `CALL_TICKS`.
- `random` is module-level, so two `LiveRound`s in one process may not take turns without `save` /
  `load`.
- The client decides movement and hits, so a Live round is never evidence for a score table.

`pack_map` / `unpack_map` carry a `MapContext` as JSON, so the module runs in a browser (Pyodide)
with no ORM. The prototype ran one tick in 0.02 to 0.06 s there, and the same seed gave the same
events as CPython.

Tests: `matches/tests/test_live_round.py`.
