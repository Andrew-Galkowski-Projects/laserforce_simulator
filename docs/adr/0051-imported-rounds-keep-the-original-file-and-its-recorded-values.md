# Imported rounds keep the original file and its recorded values

**Status:** Accepted (IMPORT-01 grill, 2026-12-20). Extends
[ADR-0044](0044-playback-state-from-logged-after-event-values.md); limits
[ADR-0050](0050-a-lock-is-not-a-launch.md) to the Simulator.

## Context

A `.tdf` log records what happened in a played game: events, and in newer files the value of every
score, lives, shots and missiles counter after each change. Older real logs lack the counters except
score. No log records SP. `fps_sm5` adds player positions (`100`) and the arena (`101`).

Rebuilding lives and shots from resupply rules gave the wrong end value for about one player in five
over 51 logs. Counting SP from events never left a player short in 972 real activations.

## Decision

- An `ActualGameLog` stores the original file, compressed, one-to-one with its Round. Positions and
  the arena are read from it through the parser, and are not copied into rows.
- The importer logs the recorded after-event values in the metadata Playback already reads. It applies
  no combat rules. A value the log does not hold is unknown, and Playback shows it as unknown.
- SP is the one derived value, counted from the events.
- An imported Round may hold events the Simulator never writes (Base hit, Team hit, Missile miss,
  Penalty). "A launched missile always hits" holds for Simulated rounds only.

**IMPORT-13 (2026-12-30), `fps_sm5` match files.** Each round's log keeps that round's part of the
file, with its values unchanged but without `poses` and `command_log`: only the game's replay reads
them, and they are most of the file. The host keeps the whole file. A match file does record SP, MVP
and the winner, so for those rounds they are the recorded ones and nothing is derived.

## Consequences

- A parser fix can read old imports again, because nothing in the file was thrown away.
- Reading positions costs a parse of the file on each request, unless its reader caches it.
- Lives and shots can be null in a Playback snapshot, so every client must handle that.

## Rejected alternatives

- **Store parsed JSON.** A second copy that a parser fix would leave wrong.
- **One row per position sample.** About 21,600 rows for a full game, for data only read whole.
- **Estimate lives and shots for old logs.** Wrong too often, and it puts a rule copy back.
