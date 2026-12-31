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
`fps_sm5` id is not. An `fps_sm5` player with a memberId (the `3` row's tenth column,
`TdfEntity.member_id`) matches on `laserforce_id == "fps_sm5:<memberId>"`, the same in every log and
both rounds of a match (IMPORT-08, spec #640); one without matches on callsign, and never takes a
Player that has a `laserforce_id`. `parse_tdf` refuses an `fps_sm5` log in which two players share a
memberId or one is longer than 42 characters; a real log's memberId is not read. Only Players on the Account's own imported Teams
(`Team.is_imported`) are candidates, and missing ones are created on the Team they first appear on.
IMPORT-06: `GET /api/teams/` and `GET /api/players/` leave Imported Teams and their players out unless
`?include_imported=true` (sent only by the two head-to-head pickers), so they stay off the Teams page,
the Players tab and the match / tournament pickers; their detail, history and career reads are open.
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

**Screens.** Playback's scoreboard shows "—" for unknown lives and shots. The player page's charts
(`EventCharts.keys`) and the PDF leave the Shots and Lives charts out when they are unknown. The four
new types sit in the Tag, Base, Missile and Special **Event groups**. `lockSpans` ends a lock as lost
when its shooter starts another one, so a dropped lock never claims a later missile.

**Known limit:** an Elimination after tick 1800 shows as survived, because the scoreboard reads
`was_eliminated_at >= 1801` that way. No SM5 log seen runs past 15 minutes.

## IMPORT-04 upload in the app

`POST /api/rounds/import/` (`GameRoundViewSet.import_log`, multipart `tdf_file`, `TdfUploadForm`) runs
`import_tdf` for the signed-in Account and answers `{round_id, playback_url}`:

- **201** for a new Round, **200** for a log this Account already imported (`DuplicateLogError`
  carries its `game_round`), so a sender can retry.
- `playback_url` is absolute, on the origin the request came to. A dev server's SPA is on another
  origin, so the page navigates by `round_id`.
- A refused file is a **400** with `field: "tdf_file"`: `required`, `empty`, `too_large`, or `invalid`
  with `TdfImportError`'s message.

**Limits.** 10 MB (`TdfUploadForm.MAX_UPLOAD_BYTES`); the rest are in `tdf_parser.py`, so the command
has them too: `MAX_RECORDS` 15,000 (positions and unknown types don't count), `MAX_PLAYERS` 50,
`MAX_MS` one hour, and every number within 32 bits (`_whole`, `_decimal`; NaN and infinity are
refused). A log at the limits takes at most about 4 seconds. Keep `_attach`, `_add_nuke_ends` and
`_largest_scoring_burst` free of loops over every pair of rows: they took 27 seconds before, and
gunicorn stops a request at 30.

**Page.** `/rounds/import` (`frontend/src/app/matches/round-import/`), opened by "Import Game Log" on
Match History: one file, then the Round's Playback. A `.gz` or `.json` name goes to
`POST /api/match-files/` (IMPORT-13) and opens the match's first Round; any other goes to the `.tdf`
endpoint. Leaving the page cancels the upload.

## IMPORT-07 Imported games in Match History

Spec #641. An **Imported game** is the rounds of one `fps_sm5` match, or the one round of a real log.
There is no model for it: the logs of one game share `ActualGameLog.game_key`, and ownership stays on
each `GameRound` (ADR-0038 keeps five Ownership roots). `matches/imported_games.py`:

- `log_identity(game) -> LogIdentity(map_name, round_in_game)`. The map is the arena record's name,
  else the map in an `fps_sm5` mission line `Space Marines 5 (fps_sm5, <map>, round <n>)`, else blank.
  Only an `fps_sm5` log (centre `0-0`) has a round. `import_tdf` stores both on the log.
- `join_game(log)` (inside `import_tdf`'s transaction) sets `game_key`. The log joins a neighbour: a
  log of the same Account and map, round `n - 1` or `n + 1`, where the later round starts from 10 s
  before (`START_SLACK`) to 5 minutes after (`JOIN_WINDOW`) the earlier one's end (`date_played` plus
  `duration_ticks`). A game never holds two rounds of one number, and of two fitting neighbours on
  one side the earliest wins. A round that links two games merges them (a game's rounds are
  consecutive numbers, so the two never share one). Upload order does not matter. Otherwise the log
  gets a new `uuid4().hex`.
- Migration `0070_imported_games` fills the three fields for logs imported before, with its own
  frozen copy of `log_identity` and the join rule (only `parse_tdf` is shared). It keys logs in start
  order, so only the round before can join. A change to the live rule leaves the migration alone;
  `test_the_migration_groups_logs_as_the_import_does` pins that both group a start-ordered upload alike.

`GET /api/imported-games/` (`ImportedGameViewSet` in `matches/imported_game_api_views.py`, over
`matches/imported_game_services.py`: `imported_game_keys` pages the games, `imported_games` builds
`ImportedGame` dataclasses, `ImportedGameSerializer` writes them) lists the Account's games newest
first by first round, then key, paged by game: `{key, map_name, started_at, rounds: [<round list
fields> + round_in_game]}`, the rounds in round order. It takes no filters or `?ordering=`. `GET /api/rounds/?imported=false` drops Imported rounds (an unknown value
is ignored, like `single_round`). Match History (`frontend/src/app/matches/match-list/`) shows them in
an **Imported Games** section between Matches and Single Rounds, hidden while there are none, and
asks Single Rounds for `imported=false`.

Tests: `test_imported_games.py` (identity, every join condition, the migration's backfill),
`test_api_imported_games.py`, `match-list.spec.ts`.

## IMPORT-13 fps_sm5 match files

`fps_sm5` saves every match as a gzipped JSON **match file** (its `docs/match_file.md`, versions 1 to
9), which holds more than the `.tdf` it writes beside it: each player's own scorecard with MVP parts,
special points, and who was a bot. One file is one whole match.

- **`matches/match_file.py`** (pure): `read_match_file(bytes) -> MatchFile`, `round_game(file, n) ->
  TdfGame` (what that round's `.tdf` parses to, plus `sp` changes), `round_cards(file, n) ->
  list[RoundCard]`. It refuses a `mode` other than `sm5`, a newer version, more than 64 MB unpacked and
  whatever `tdf_parser.check_game` refuses. A bot's member id is `bot:<callsign>`, so it never becomes
  the person of that name.
- **`matches/match_file_import.py`** `import_match_file(data, *, user, filename) -> list[GameRound]`
  stores all rounds or none, through `tdf_import`'s `one_import` and `store_round`. The rounds share a
  new `game_key` (no `join_game`) and one `sha256`, that of the unpacked file.
- **Kept values.** `PlayerRoundState.recorded_card` is `{is_bot, bot_difficulty, counts, mvp}`;
  `mvp_components` returns its `mvp` as it is, so every MVP shown is the game's.
  `GameRound.recorded_winner` decides `calculate_winner`: the file's score includes the elimination
  bonus, `red_points` does not. SP comes from the recorded changes, not from counting events.
  `ActualGameLog` has `is_match_file`, `game_mode` and `is_test` (a debug command was used).
- **`ActualGameLog.content`** is `MatchFile.round_only(n)`: that round's JSON without `poses` and
  `command_log`, which only the game's replay reads and which are most of the file.

`POST /api/match-files/` (`matches/match_file_api_views.py`, multipart `match_file`, 20 MB) answers
`{rounds: [{round_id, playback_url}]}`: **201**, or **200** when the Account already has the match.
Besides a login it takes a **Host key** (`accounts/CLAUDE.md`), so a game server can send matches.
From the command line: `manage.py import_match_file <file> --user <email>`.

Not done yet: Laserball and other modes, and showing bots or test matches in the SPA.

Tests: `test_match_file.py` (the reader; a round reads as its `.tdf` does), `test_match_file_import.py`,
over `match_file_fixtures.py` and `fps_sm5_files/` (that project's made-up fixtures).

## Tests and fixtures

Tests: `matches/tests/test_api_round_import.py` (the endpoint and hostile files),
`matches/tests/test_tdf_parser.py`, `test_tdf_events.py`, `test_tdf_import.py`, over
`tdf_fixtures.py` (`TdfBuilder` writes a file record by record; `fps_game()` is a full small one).
Real logs carry callsigns and member ids: never commit a new one.
