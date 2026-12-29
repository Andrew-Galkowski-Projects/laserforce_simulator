# teams: REST API detail

ANG-01b analytics reads, list filters + ordering, the ANG-01b service builders, the ANG-01a roster-import ownership fix and the serializer split. The endpoint table, write rules and the ANG-01a services table stay in the app index.
Moved verbatim from `laserforce_simulator/teams/CLAUDE.md`; the app index there points here.

## Analytics reads (ANG-01b)

**Analytics reads (ANG-01b).** Model instances are flattened to refs — `team_ref = {id, name}`,
`player_ref = {id, name, team: team_ref | null}`; builder output is passed through verbatim
(`detail_list` rows carry `match_id` / `round_id`; ANG-08 dropped `detail_url`). Query params are **strict** param Forms bound
via `plain_form_data(Form, request.query_params)` + `validate_form_or_raise`: missing id ⇒ `required`, non-int / bad date ⇒ `invalid`, id < 1 / negative
`threshold` ⇒ `min_value`, bad `provenance` / `role` / `display` ⇒ `invalid_choice`, the same id twice
⇒ `invalid` with `field` null (checked **before** the lookup, so an unknown id repeated is 400, not
404). Rows then resolve through `get_owned_or_404` (head-to-head) or `get_object()` (career) — unknown
/ cross-Account ⇒ 404. Defaults: `provenance` "all", `role` null, `threshold` 5, `display` "mean".
`BenchmarkParamsForm` lives in **`teams/api_forms.py`** (new). Known gap (PLAN.md Deferred Items): the
head-to-head round sets and the career page's own round set are not ownership-filtered. The
**benchmark population** (the standalone benchmarks and the career overlay) **is**, since UXP-14 — see
**HX-02 role benchmarks → Ownership scope**.

## Filters + ordering

**Filters + ordering** (`teams/filters.py`, list only — detail / write lookups ignore query params,
so the Free Agents Team is still reachable by id):

- `TeamFilterSet`: `name` (icontains); `include_free_agents` (boolean). **By default the list excludes
  every free-agent pool Team** — the global "Free Agents" Team and per-League pools, exactly
  `Team.objects.regular()`; `?include_free_agents=true` includes them. **IMPORT-06:** it also
  excludes every Imported Team (`is_imported`) unless `?include_imported=true`; the two flags are
  independent. The Team head-to-head picker is the only screen that sends it.
  Ordering: `name` (default), `created_date`, `wins`, `losses`, `id`; tiebreak `id`.
- `PlayerFilterSet`: `team` (id; a foreign / nonexistent id ⇒ 200 empty, no existence leak; `team=abc`
  ⇒ 400), `name` (icontains), `include_imported` (IMPORT-06: players on an Imported Team are left out
  unless it is true, `?team=` included; the Player head-to-head picker sends it). Ordering keys =
  exactly the 23 LG-00c `teams.services.PLAYER_SORT_KEYS` (public
  `offensive_synergy` → ORM `Offensive_synergy`, `team` → `team__name`, `overall_rating` → the
  `overall_rating_db` annotation from `annotate_overall_rating`); `preferred_roles` and the raw
  `Offensive_synergy` are not valid terms (silently dropped). Default `team__name, name`; tiebreak
  `name, id`. The `overall_rating_db` annotation never appears in the output; since ANG-06b
  `PlayerSerializer` returns the model property as `overall_rating` instead.

## ANG-01b service builders

**ANG-01b additions.** Two payload builders behind `GET /api/players/<id>/career/` and
`GET /api/players/benchmarks/`:

| Name | What |
|---|---|
| `build_career_stats(player, *, min_rounds, display, user) -> dict` | the HX-01 payload minus `player`: `total_rounds`, `career`, `per_role`, `trend`, `mvp_trend`, `elo_trend` (STAT-03), `has_rounds`, `min_rounds`, `display`, `stat_keys`, `per_role_with_benchmarks` (benchmark overlay only when `total_rounds > 0`, else `[]`) |
| `build_role_benchmarks(*, min_rounds, display, user) -> dict` | the HX-02 payload (UXP-14: over `user`'s own + Unmanaged Rounds): `min_rounds`, `display`, `roles`, `benchmarks`, `stat_keys`, `benchmarks_by_role` (the API drops it), `any_data` |

The HX-01 / HX-02 helpers `_round_dict_from_state`, `_build_per_role_overlay`,
`_HX01_DISPLAY_STAT_KEYS`, `_HX01_TO_BENCHMARK_STAT`, `_HX01B_STAT_ROW_SPEC` live here. The team / player head-to-head builders live in
`matches/services.py` (see `docs/agents/matches/api.md` **ANG-01b**).

## Roster-import ownership fix (ANG-01a)

**Roster-import ownership fix (ANG-01a).** Before ANG-01a, `_check_db_slot_collisions` and
`_apply_roster` looked Teams up by bare name (`Team.objects.get_or_create(name=...)`), ignoring
ownership: a CSV naming **another Account's** Team appended Players to it, and a slot collision there
echoed that Account's player names in the error. Both helpers now take a **required keyword
`manager`** (no default, so no caller can silently keep the leak) and resolve through
`resolve_import_teams`: a name matching only a foreign Team is a miss ⇒ a **new Team stamped with the
importer** is created and no foreign name can appear in any message. Appending to an **Unmanaged**
Team (including the global Free Agents Team) stays legal. `get_or_create` is gone (it also raised
`MultipleObjectsReturned` on duplicate names). The API import and the Tournament participant import
(`matches.tournament_services.setup.import_participants`, called by
`POST /api/tournaments/<id>/import-participants/`) both pass `manager_or_none(request)`.

## Serializers

**Serializer split:** `TeamListSerializer` (list) nests `PlayerInlineSerializer` (id, name, preferred_roles) to keep list payloads small. `TeamSerializer` (detail) nests the full `PlayerSerializer` with explicit stat fields. Both share `_TEAM_BASE_FIELDS` and `_PLAYER_STAT_FIELDS` constants so the field lists are defined once. Both also carry read-only `is_valid_roster` (bool) and `roster_errors` (string list) straight from the model properties (ANG-06a, so the Angular app never re-implements the roster rules); `TeamViewSet.get_queryset` `select_related`s the six slot FKs so the list adds no per-Team queries (`test_api_roster_validity.py`).

**`PlayerInlineSerializer`** — minimal player representation (id, name, preferred_roles) for use anywhere a full player is not needed.

**`PlayerSerializer`** — all 19 stats; explicit field list guarding against accidental exposure of future model fields. **ANG-06b** added read-only `age`, `started_playing_age`, `total_games`, `home_site`, `height` and `overall_rating` (a `FloatField` over the `Player.overall_rating` property), so the Angular Edit Player screen can pre-fill; writes still bind `PlayerForm` (tests: `test_apis.py::TestPlayerProfileFields`). `potential`, `salary` and `games_unavailable` stay out.

## ANG-06-8 serializer fields

Two read-only fields for the Angular player pages (spec #372; tests `test_api_player_pages.py`):

- **`PlayerSerializer.team_name`** — `CharField(source="team.name")`, so the Players list shows each row's Team ("Free Agents" included) without a Team lookup. `PlayerViewSet.get_queryset` already `select_related`s `team`; the nested players of `TeamSerializer` and the `me` Self-insert payload carry it too.
- **`TeamSerializer.manager`** — the managing Account's id, or `null` for an Unmanaged Team (detail only; `TeamListSerializer` is unchanged). Player detail shows *This is me* only when it equals the signed-in Account. The value is visible only to Accounts that can already read the Team (own or Unmanaged).
