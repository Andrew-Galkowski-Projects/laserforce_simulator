# matches/

Match creation, game-round simulation, event logging, round analytics, and everything League-shaped:
Seasons, phases, tournaments, Conferences, career mode, finance, and the `/api/` surface for all of it.

This file is the **index**. Feature detail lives in `docs/agents/matches/` — read the doc a pointer
names before touching that feature, and add new feature notes there, not here.

## Model hierarchy (brief)

```
League (Ownership root; `manager` FK)
  └── Season (draft → active → completed; teams M2M, frozen `starting_*_json` snapshots)
        ├── SeasonPhase (ordered: round_robin / tournament / member_night)
        ├── Conference (optional disjoint partition of the Season's Teams)
        └── Match (2 rounds; winner by rounds then points)
              └── GameRound (one 1800-tick simulation)
                    ├── PlayerRoundState (one per player: resources, stats)
                    └── GameEvent (chronological action log)
Tournament (bracket; standalone sandbox, or embedded via SeasonPhase)
  └── BracketNode → SeriesMatch → Match
```

Sandbox `Match` / standalone `GameRound` / `Tournament` / `League` carry `manager`; everything else
derives ownership from its parent (see `accounts-ownership.md`).

## Where things live

- `models.py` — every model above plus `PlayerSeasonRating`, `OwnerEvaluation`, `TeamSeasonFinance`, `TournamentPlayerEntry`, `WatchedPlayer`.
- `simulation/` — `BatchSimulator`, the sole engine: `round_loop.py` (per-tick), `entrypoints.py` (simulate/run/save/replay), `persistence.py` (`flush_to_db`).
- `sim_helpers/` — pure engine helpers (see Sub-packages).
- `tournament_services/` (ANG-01f) — the Tournament logic behind the API: `errors`, `detail` (bracket / standings builders, the API payloads), `seeding`, `create`, `setup`, `draw`, `play`. `tournament_engine.py` — the per-node bracket drain.
- `job_status.py` — Celery state to Job status, plus the batch / save status payloads (`build_batch_status_response`, `build_save_status_response`).
- `tournament_api_views/` (ANG-01f) — `/api/tournaments/`: `base` (`TournamentViewSet`), `errors` (the `APIException`s + `translate_tournament_errors`), and the `create` / `setup` / `draw` / `play` action mixins.
- `lfstats_calibration.py` (LFS-01) — the Calibration harness behind `lfstats_calibrate`: `run_train`, `run_test`, `search`, `player_data`, and `used_lineups` (the Test games' rosters, which `round_probe --lineups test` plays; CAL-02); results in `docs/lfstats-import.md`.
- `tasks.py` — Celery tasks (batch, save, play season / playoffs / tournament / member night).
- Pure modules (Django-free, `TestNoDjangoImportsLeaked`-guarded): `bracket.py`, `standings.py`, `schedule_generator.py`, `season_dashboard.py`, `phase_composer.py`, `draw.py`, `member_night.py`, `worlds.py`, `development.py`, `finance.py`, `injury.py`, `owner_mood.py`, `season_awards.py`, `h2h_stats.py`, `player_h2h_stats.py`, `stat_feats.py`, `*_logic.py`.
- `api_views.py`, `league_api_views.py`, `league_screen_api_views.py`, `tournament_api_views/`, `serializers.py`, `filters.py`, `api_forms.py`, `api_refs.py` — the REST API.

## Service layer

The API views are thin; the logic lives in these modules. Patch a name in the module that defines it.

- `matches/services.py` (ANG-01b) — sandbox Match/Round creation, batch-team resolution, round / head-to-head analytics builders.
- `matches/imported_game_services.py` (IMPORT-07) — `imported_game_keys` (the paged games) + `imported_games` (frozen `ImportedGame`s with their Rounds), behind `/api/imported-games/`.
- `matches/team_match_history.py` (ANG-06-9) — `build_team_match_history` (a frozen `TeamMatchHistory`, owned games only) + `team_match_history_payload`, behind `/api/teams/<id>/history/`.
- `matches/league_services.py` (ANG-01d-1) — League create / next-season rollover / reassign / teardown, League + Season read builders (dashboard, history, standings, schedule, awards, owner evaluation), Conference replace.
- `matches/league_play_services.py` (ANG-01d-2) — the League play loop and single active play run, behind the `/api/seasons/` play endpoints.
- `matches/league_screen_services.py` (ANG-01e) — the builders for all 15 League screens, enrolment, the per-Account `WatchedPlayer` watch list, team finances, behind `/api/leagues/<id>/…`.
- `matches/tournament_services/` (ANG-01f) — sandbox Tournament create / seeds / lock / CSV import / Player pool / Draw / play, the strict Forms the API binds, the embedded / setup / active guards and the single active play run, behind `/api/tournaments/`. No `__init__` re-exports: import from each submodule, and patch `matches.tournament_services.<module>.*`.
- `teams/services.py` — Team/Player writes, HX-01 career / HX-02 benchmark builders, and `PLAYER_SORT_KEYS` (the Player list sort keys, imported across apps).
- `core/services.py` (ANG-01c) — the map editor behind `/api/maps/`; maps stay shared, unfiltered data.

## API conventions (project-wide)

Every `/api/` endpoint in every app follows
[ADR-0039](../../docs/adr/0039-rest-api-envelope-and-form-bound-writes.md). The machinery lives in
`laserforce_simulator/api/` and is wired through `REST_FRAMEWORK` settings, not per view. Full text
with every example: `docs/agents/matches/api.md`.

- **Envelope.** `{"data", "meta"}` on success; paginated lists put `{page, page_size, count, total_pages}` in `meta`; errors are `{"errors": [{"code", "message", "field"}], "meta"}` with `field` null for non-field errors. Exempt: 204, raw file responses (`HttpResponse` / `FileResponse`), unhandled 500s.
- **Writes bind the existing Django `Form`.** Serializers are output-only. POST binds `plain_form_data(...)`, PATCH `merged_form_data(...)` (merges over the instance), PUT a full dict; then `validate_form_or_raise(form)`. **Views raise; they never build a 4xx `Response`.** No HTML Form for a write ⇒ add an API-only Form, not a serializer. Validated query params bind a strict param Form (`api_forms.py`).
- **Status codes.** 400 = the Form / filter error code verbatim (`parse_error` for bad JSON). 404 `not_found` for a missing row, **a cross-Account row (never 403)**, or a bad page. 401 for anonymous (`WWW-Authenticate: Bearer`, ADR-0041); 403 for CSRF. 405 keeps `Allow`. 409 = a raised `APIException` subclass for a state conflict. 415 for a wrong media type.
- **Filtering.** `django-filter` with an explicit `filterset_class` per viewset plus `AliasOrderingFilter` (`?ordering=a,-b`, unknown terms dropped, tiebreak appended). A typed filter with a bad value ⇒ 400 with `field` = the param. Every viewset mixes in `ListOnlyFilterMixin` first.
- **Ownership.** `get_queryset()` builds on `owned_queryset` / `owned_match_q` / `owned_game_round_q`; DRF `get_object()` then 404s cross-Account. Viewsets keep `login_not_required` on `dispatch` plus settings-level `IsAuthenticated`. `ArenaMap` is shared data, the one exception.
- **CORS (ANG-02).** Only `/api/` answers cross-origin, with credentials, for `CORS_ALLOWED_ORIGINS`. That list comes from the env; it defaults to `http://localhost:4200` under `DEBUG` and is empty otherwise, and it is also `CSRF_TRUSTED_ORIGINS`. `Content-Disposition` is exposed (ANG-06-10). `CorsMiddleware` stays first in `MIDDLEWARE`.
- **JWT (ANG-03).** `JWTAuthentication` is first and `SessionAuthentication` second, so either works; anonymous is 401. Login / refresh / logout live at `/api/token/` (`accounts/token_api_views.py`): the access token is in the body, the refresh token only in the httpOnly `refresh_token` cookie scoped to `/api/token/` ([ADR-0041](../../docs/adr/0041-jwt-api-auth-with-httponly-refresh-cookie.md)).

## Tests

Test files live in `matches/tests/` (one file per feature, e.g. `test_season_playoffs.py`;
API tests are `test_api_<area>.py`); pure-module tests are `SimpleTestCase` plus `TestNoDjangoImportsLeaked`.
Assert schema-level outcomes (row counts, states, ids, API keys), never raw simulated point totals.
Inventory: `docs/agents/matches/tests.md`.

## Feature docs (`docs/agents/matches/`)

Paths below are relative to the repo root.

- Engine, `BatchSimulator`, models' field history, TIME-01 ticks, roles, shot resolver, EventLog, Score Calibration, GEN-01 fidelity tiers — `docs/agents/matches/simulation-engine.md`
- Live round / Drop in: a person plays one slot in the browser (`matches/live_round.py`, `live_bundle.py`, `/rounds/:id/play`), the tick-by-tick engine seam `_begin_round` / `_step_round` / `_finish_round` + `RoundRun` — `docs/agents/matches/live-round.md`
- Shared games: several people in one Live round, the game server process (`matches/live_server/`, `manage.py live_server`), tickets, lobbies, guests and their results (`matches/shared_results.py`, `/api/shared-games/`), `/play` — `docs/agents/matches/shared-games.md`
- REST API: request bodies for a script that drives the API end to end; endpoints, serializer fields and filters for matches, rounds (scoreboard), leagues, league screens and tournaments; round actions and analytics; League delete-summary / nav endpoints and the extra League dashboard keys (ANG-06-14); roster bio fields, team-screen `meta.team_options`, `can_link_self_insert` (ANG-06-16); nav `finance_enabled`, Team Finances `meta.team_options` + budget bounds (ANG-06-17); CORS; JWT auth and token endpoints; the full API conventions — `docs/agents/matches/api.md`
- `/api/` route table — `docs/agents/matches/urls.md`
- Celery, batch jobs, Job status, polling a job until it settles, the status payloads (API-03, `job_status.py`), task connection cleanup + close-in-transaction test guard (CI-01), the Angular Batch Simulate screen (ANG-06-12) — `docs/agents/matches/async-celery.md`
- Round analytics, Round scoreboard builder (`round_scoreboard`), Event log timeline API (`round_timeline`, ANG-06e), Playback snapshots + API (`matches/playback.py`, ANG-06f), Playback map role icons, Tag lines and bases (RV-06), Playback map gauges: lives / shots arcs, missile pips, the special bar and its frame loop, the map players' role limits (RV-07), Playback map missile Locks: lock spans, hit / dodge / lost marks (RV-08), Imported rounds on the Playback map: recorded tracks, heading, `map_notice` (`matches/playback_tracks.py`, IMPORT-03), `map.untracked` and the scoreboard's `NO MAP` tag (IMPORT-10), the markers' minimum size on screen (IMPORT-11), Angular event charts + Chart overlays (ANG-06g), playback map, heatmap, round compare, highlights, PDF report + charts (RV-03, RV-05), head-to-head, Angular head-to-head / Team match history / Compare Rounds screens (ANG-06-9), Angular Missile log + Movement heatmap screens and the Export PDF file name (ANG-06-10) — `docs/agents/matches/round-views-and-analytics.md`
- Importing a real game: `.tdf` files, `parse_tdf`, `import_tdf`, `ActualGameLog`, Imported rounds, positions and the arena record, null lives / shots (IMPORT-01), the upload endpoint, its limits and the `/rounds/import` page (IMPORT-04), Imported games: `game_key` grouping, `/api/imported-games/`, Match History's Imported Games section (IMPORT-07), `fps_sm5` match files: `match_file.py`, `import_match_file`, `/api/match-files/`, recorded MVP / SP / winner / bots (IMPORT-13) — `docs/agents/matches/tdf-import.md`
- League / Season models, schedule, standings, create League, dashboards, play season, next season, League history, CAR-01, constant-query League reads + batched award sets (PERF-01), narrowed Team history Season scan (PERF-03), `roll_and_start_next_season` (UXP-18), the Angular League core: list, create + Advanced, delete, dashboard, History, new-team picker, League nav + Soon entries (ANG-06-14), the Angular League stats screens (Leaders, Player Stats / Ratings, Team Stats, Feats, Game Log, Power Rankings, Playoffs) and their `stats-shared/` kit (ANG-06-15), the Angular Team Roster / Schedule / History, League player, Free Agents, Watch List and the Watch-flag toggle (ANG-06-16), the Angular League Finances / Team Finances screens and `moneyK` (ANG-06-17), the Angular Season screens (dashboard, Standings, Schedule, Awards, Owner Evaluation, Manage Conferences), `SeasonLayout` / `SeasonContext` / `injectSeasonLoad`, the shared `DashboardCards` (ANG-06-18) — `docs/agents/matches/league-foundation.md`
- NAV-01 play controls (`build_play_controls`), PLAY-01 Stop / cancel, One Week (Live), the Angular Play menu / `PlayRun` / member-night dialog / Live screen and `displayed_season` (ANG-06-19), the Angular landing page, `HOME_URL` and the Shell's Tools / Help Soon menus (ANG-06-20) — `docs/agents/matches/nav-and-play.md`
- Season map modes, map pool, rotate_by_matchday (LG-01j, SUB-01) — `docs/agents/matches/map-modes.md`
- League screens' builders, the watch list, standings sorting, the League player read (LG-01z, LG-06a..h) — `docs/agents/matches/league-screens.md`
- Delete League, League templates, difficulty, League spread (DEL-01, CRE-01, CRE-02) — `docs/agents/matches/league-lifecycle.md`
- Single / double elimination, best-of-N Series, Series escalation, CSV import, play-all, the Angular Tournament list / create / detail shell / Player pool screens (ANG-06-13a), the Angular Tournament detail: Seeding, lock, draw, play, brackets, crosstable, Standings (ANG-06-13b) — `docs/agents/matches/tournaments-elimination.md`
- Round robin, RR → double elimination, Swiss, Player-pool draw / Random Draw — `docs/agents/matches/tournaments-rr-swiss-draw.md`
- Trios and Duos: Sub-groups, rotating partners, role plan (LG-02x-2) — `docs/agents/matches/tournaments-trios-duos.md`
- Season phases, phase composer, RR → playoff embed, multi-round-robin (Part2a..2c-2) — `docs/agents/matches/season-phases.md`
- Double round robin, tournament_mode, mid-season tournaments, per-tournament config, finals formats, playoff pacing (Part2c-3a..f) — `docs/agents/matches/season-phases-part2c-3.md`
- Member night (LG-07a) — `docs/agents/matches/member-night.md`
- Season awards, player development, ratings history, potential (LG-03..05) — `docs/agents/matches/awards-and-development.md`
- Owner mood firing, career isolation, finance, budgets, injuries, luxury tax (CAR-02/03, FIN-01..05) — `docs/agents/matches/career-and-finance.md`
- Conferences, regional playoffs, manage conferences, rotate_by_conference (CONF-01/02/05/06) — `docs/agents/matches/conferences.md`
- Worlds qualification, last-chance qualifier, Worlds phase (CONF-03/04) — `docs/agents/matches/worlds.md`
- `manager` ownership roots, `League.visibility`, Self-insert (UX-01, UX-02) — `docs/agents/matches/accounts-ownership.md`

## Sub-packages

- [`sim_helpers/CLAUDE.md`](sim_helpers/CLAUDE.md) — `BatchSimulator` helper modules: `PlayerState` dataclass, action weights, pathfinding, `mechanics.py` (pure game mechanics), `combat.py` (shared combat resolution), `role_constants.py` (canonical role stats), `score_calculator.py` (MVP formula), `map_context.py` (typed map wrapper), `map_loader.py` (map-loading helpers extracted from RBS by SIM-09), `pending_events.py` (typed pending-queue dataclasses), `spawn_assigner.py` (spawn logic)
- [`management/commands/CLAUDE.md`](management/commands/CLAUDE.md) — `score_averages`, `game_analysis`, `round_probe` (Mode, goal-source, Action, Hold, capture and goal-sharing numbers over seeded rounds, baseline comparison; CAL-02's `--lineups test` plays the Test games' real lineups with the tag measures, who-tags-whom, shot cadence and the real TDF targets beside them; CAL-03a adds survival by minute, minutes in play, lives lost by cause, Resupplies received, doubles, hit ratio, shot-first and Resupply visits; CAL-04a the engine's own visits: starts, end reasons, arrival readiness, supports apart, support lives by minute band, the Medic-Ammo distance; MECH-24c the missile Locks: Locks and missiles per locker, conversion and endings by target state, Dodge pick and success), `seed_browser_check` (browser-check data; a reproducible review Round and its review ticks), `seed_demo` (a live site's demo Account and map Round; attaching a map fixture to an existing map), `export_playback_round` (one Round's Playback data as JSON for a prototype page), `lfstats_calibrate` (LFS-01 Calibration harness) and `import_tdf` (a real game's `.tdf` as a Round) management commands
