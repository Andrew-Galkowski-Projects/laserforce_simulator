# matches: importing real games (`.tdf`)

An **Actual game log** (a Laserforce `.tdf` file, from an arena or from the owner's game `fps_sm5`)
becomes an **Imported round**: a standalone `GameRound` with `is_simulated=False`, shown by the
existing Round screens. Why the file and its recorded values are kept:
[ADR-0051](../../adr/0051-imported-rounds-keep-the-original-file-and-its-recorded-values.md).

## IMPORT-01 parser, import and screens

```bash
python laserforce_simulator/manage.py import_tdf <file.tdf> --user <email>
```

The path is `parse_tdf` -> `build_round_record` -> `import_tdf`:

- **`matches/tdf_parser.py`** (pure): `parse_tdf(data: bytes) -> TdfGame`, or `TdfError`. Unknown
  records are skipped. `TdfGame.positions` holds the `100` records and `TdfGame.arena` the `101`
  record (`None` without one). `matches/playback_tracks.py` draws them on the Playback map:
  `round-views-and-analytics.md`, *Imported rounds on the Playback map*.
- **`matches/tdf_events.py`** (pure): `build_round_record(game, players, starting_resources) ->
  RoundRecord(duration_ticks, rows, totals)`. It turns the file's events into `GameEvent` rows with
  the after-event metadata Playback reads, and the file's end records into the scoreboard totals. It
  applies no combat rules; SP is the one value it counts itself.
- **`matches/tdf_import.py`**: `import_tdf(data: bytes, *, user, filename="") -> GameRound`, or
  `TdfImportError`. One transaction: a refused file saves nothing. The same file twice in one Account
  is refused and names the existing Round (by `sha256`).

**`ActualGameLog`** (one-to-one, `game_round.actual_game_log`, deleted with its Round):
`content` (the file, gzipped), `sha256`, `filename`, `map_key`, `duration_ticks`, `has_counters`,
`entity_players` (`{entity id: Player id}`), `imported_at`. `read_game() -> TdfGame` parses the
stored file again: this is how to reach positions and the arena. Match an entity to a Player with
`entity_players`, never by name.

**Players and Teams.** A real `#...` id is stable, so it matches on `Player.laserforce_id`; an
`fps_sm5` id is not, so those match on callsign. Only Players on the Account's own imported Teams
(`Team.is_imported`) are candidates, and missing ones are created on the Team they first appear on.
A changed callsign renames nobody. Red / Fire is the red Side, the other team is blue.

**What an Imported round may hold that a simulated one never does:**

- Event types `team_hit`, `base_hit`, `missile_miss` and `penalty`.
- Uneven teams, and an end before tick 1800 (`round_playback`'s `duration_ticks`).
- A lock that ends with no row: a real log does not record a dropped lock.
- `null` lives and shots in every Playback snapshot, when the file has no records `11` to `13`
  (`has_counters=False`). The scoreboard still has the recorded end values.

`playback.log_facts(game_round)` gives Playback the length and `has_counters`. Row metadata on top of
the simulator's keys: `actor_missiles`, `target_missiles` and `targets[].missiles` (recorded missiles
left), and `downs` (ids of the players this row Downed).

**Eliminations.** A player is Eliminated at the latest hit at or before their recorded lives reached
0; in a file without counters, at the latest hit up to 2 s before their end record. End code `01` (left
with lives) is not an Elimination.

**Kept out:** the Role benchmarks (`role_benchmarks_orm.py` filters `is_simulated=True`).

**Screens.** Playback's scoreboard shows "—" for unknown lives and shots. The Event charts
(`EventCharts.keys`) and the PDF leave the Shots and Lives charts out when they are unknown. The four
new types sit in the Tag, Base, Missile and Special **Event groups**. `lockSpans` ends a lock as lost
when its shooter starts another one, so a dropped lock never claims a later missile.

**Known limit:** an Elimination after tick 1800 shows as survived, because the scoreboard reads
`was_eliminated_at >= 1801` that way. No SM5 log seen runs past 15 minutes.

Tests: `matches/tests/test_tdf_parser.py`, `test_tdf_events.py`, `test_tdf_import.py`, over
`tdf_fixtures.py` (`TdfBuilder` writes a file record by record; `fps_game()` is a full small one).
Real logs carry callsigns and member ids: never commit a new one.
