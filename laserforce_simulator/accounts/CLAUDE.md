# accounts/

The fourth Django app, added by **UX-01**. It owns the **Account** (the row a human logs in as), the
Accounts and JWT token APIs (`/api/accounts/`, `/api/token/`), invites, and the **permission seam**
every other app calls to answer "may this Account see this row?".

Vocabulary, straight from GLOSSARY.md — get these three apart before editing anything here:

| Term | What it is |
|---|---|
| **Account** | A registered human identity that logs in. The model is `accounts.User`. |
| **Manager** | *The Account a row belongs to.* Persisted as a nullable `manager` FK on each **Ownership root**. Widened by [ADR-0038](../../docs/adr/0038-accounts-and-uniform-manager-ownership.md) from the pre-UX-01 "implicit single local user". |
| **Owner** | The **fictional boss** who judges and fires the Manager via the **Owner evaluation** ([ADR-0026](../../docs/adr/0026-manager-firing-owner-mood.md), `OwnerEvaluation`, `owner_mood.py`). **Never a login. Never renamed. Never touched by UX-01.** |

> The word "owner" is **not** used for an Account anywhere — not in code, comments or docs. `OwnerEvaluation` gained no `manager` column (it derives via `league`).

## Models (`accounts/models.py`)

**`User`** — the **Account**. An `AbstractUser` subclass, email-first:

- `username` (**UX-03, #646**) — the optional **Username** (GLOSSARY), its public name:
  `CharField(max_length=30, null=True, blank=True)` with a `RegexValidator` on
  `USERNAME_PATTERN` (`^[A-Za-z0-9_-]{3,30}$`, message `USERNAME_INVALID_MESSAGE`, "Use 3 to 30
  letters, digits, _ or -."), and `Meta.constraints` holds `UniqueConstraint(Lower("username"),
  name="user_username_ci_unique")` whose `violation_error_message` is `USERNAME_TAKEN_MESSAGE`
  ("That username is taken."). The constants live in `accounts/models.py`. Accounts made before
  UX-03 keep `NULL`, and any number of NULLs coexist. It **never signs anyone in**.
- `email = models.EmailField("email address", unique=True)`.
- `USERNAME_FIELD = "email"`, `REQUIRED_FIELDS = []`, `__str__` returns the email.
- No profile fields **except** two: `username` above, and `self_insert` (**UX-02**), a nullable
  `OneToOneField` to `teams.Player` appended as the **last** field after `email` — see
  [Self-insert (UX-02)](#self-insert-ux-02) below. `groups` / `user_permissions` come from
  `AbstractUser` unchanged (no `related_name` collisions).

**`UserManager`** — a `BaseUserManager` with `use_in_migrations = True`. `AbstractUser`'s default
manager is keyed on `username`, which this model drops, so both creators take **`email` as the first
positional argument**: `create_user(email, password=None, **extra)` and
`create_superuser(email, password=None, **extra)`. Empty email raises `ValueError`; so does a
`create_superuser` call whose `is_staff` / `is_superuser` are forced to `False`.

**`accounts/admin.py::UserAdmin`** subclasses `django.contrib.auth.admin.UserAdmin` but **re-declares
`fieldsets` / `add_fieldsets` / `ordering`** — the parent's assume `username` is the sign-in field.
UX-03 lists and searches `username` and edits it under Personal info. Its `form` is
**`AccountChangeForm`**: Django's `UserChangeForm` maps `username` to `UsernameField`, whose
`to_python` calls `len()` and crashes on the `None` a blank optional Username cleans to, so
`field_classes` maps it to a plain `CharField` (a blank saves as `NULL`). Registering it is what satisfies the PLAN requirement that *admins can remove accounts*:
removal is the built-in Admin delete action, and `manager`'s `SET_NULL` is what makes that safe.

## The `manager` FK — five Ownership roots, one rule

An **Ownership root** is a row that carries a `manager` FK directly. **A row is a root exactly when
its parent FK is null.** Team / League / Tournament have no parent FK and are therefore *always*
roots. Every other row derives its Manager by traversing its non-null parent FK.

| Model | `related_name` | Root when |
|---|---|---|
| `teams.Team` | `teams` | always |
| `matches.League` | `leagues` | always |
| `matches.Tournament` | `tournaments` | always — **even when `season_phase` is set** (see below) |
| `matches.Match` | `matches` | `season_id IS NULL` (a *sandbox* Match) |
| `matches.GameRound` | `game_rounds` | `match_id IS NULL` (a *standalone* Round) |

The field definition is **byte-identical on all five** — only `related_name` differs:
`ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, ...)`,
appended as the **last** field of each model's field block.

**`SET_NULL` is load-bearing.** Deleting an Account in Admin must **demote** its rows to Unmanaged —
still readable, still writable, still listed — never cascade a League's whole Season/Match/Event
history out of existence. `CASCADE` was rejected for exactly that reason; `PROTECT` was rejected
because it would make an Account undeletable and contradict the PLAN requirement. It also matches the
project's settled posture on every other user-facing FK (`League.current_team`, `Tournament.champion`,
`Match.season`, `*.winner` are all `SET_NULL`).

**`Tournament` is always its own root**, even for a CONF-02 regional or CONF-04 Worlds bracket
embedded in a Season: `season_phase` is *not* an ownership parent. The invariant "an embedded
Tournament's Manager equals its League's Manager" is held by **propagation at creation** (the three
`Season._build_*` sites stamp `manager=self.league.manager`), not by traversal — so the flat predicate
and a traversal would agree anyway.

**`core.ArenaMap` and the six map-config models are deliberately NOT roots.** No `manager` column, no
queryset filtering, no permission check on any `/api/maps/` route (they still require
`IsAuthenticated` — authenticated, unfiltered). Adding one breaks the contract; see
[`../core/CLAUDE.md`](../core/CLAUDE.md).

## The Unmanaged-row rule

An **Unmanaged row** is an Ownership root with `manager IS NULL`. It is **readable AND writable by
any authenticated Account, and listed to all of them.** NULL means *open*, not *frozen* and not
*hidden*.

That single decision is what lets the ~1237 pre-existing view-test calls pass behind one autouse login
fixture instead of a manager-stamping pass over 57 test files, and it keeps request-less writers
(`score_averages`, `game_analysis`, `BatchSimulator` in worker processes, test fixtures) working
unchanged. **It must be tightened the first time a second Account shares a deployment.**

Two consequences worth remembering: deleting an Account demotes its rows to Unmanaged rather than
destroying them, and because `Match.season` is `SET_NULL`, deleting a Season silently demotes its
Matches to Unmanaged *sandbox roots*. Both are accepted behaviour, not bugs.

## Permission seam (`accounts/permissions.py`)

The **entire** public surface. Nothing else in the module is importable API.

| Name | Contract |
|---|---|
| `ROOT_MODELS` | The five Ownership roots, in contract order: `Team`, `League`, `Tournament`, `Match`, `GameRound`. |
| `ownership_root(obj) -> Model \| None` | Walks to `obj`'s Ownership root. `None` when the row has **no ownership axis** (an `ArenaMap` or a map-config row). |
| `is_owned_by(obj, user) -> bool` | True when `user` may **read AND write** `obj`. No ownership axis ⇒ True. Root `manager` NULL ⇒ True. Otherwise `root.manager_id == user.pk` and the user is authenticated. |
| `get_owned_or_404(model, request, **lookup) -> _M` | `get_object_or_404` plus the gate. Returns **the resolved row, not its root**. |
| `owned_queryset(qs, user, *, path="") -> QuerySet` | Filters to `manager = user OR manager IS NULL`. `path` is the ORM lookup prefix from the queryset's model to the root carrying `manager` (`""` for a root, `"team"` for `Player`, `"season__league"` for Season-scoped rows). **Not valid for `Match` / `GameRound`.** |
| `owned_match_q(user) -> Q` | The `Match` predicate — flat on a sandbox Match, traversed through `season__league` for a Season Match. Deliberately longhand so the branch structure is auditable. |
| `owned_game_round_q(user) -> Q` | The `GameRound` predicate — flat when standalone, else through its `Match` (which itself splits on `season`). |
| `stamp_manager(obj, user) -> obj` | Sets `obj.manager` and persists **only that column** (`update_fields=["manager"]`). For rows created by code that has no `request` — the `BatchSimulator` return values in `matches.services.create_sandbox_match` / `create_sandbox_round`. An unauthenticated `user` leaves the row Unmanaged. |
| `manager_or_none(request) -> user \| None` | `request.user` when authenticated, else `None` (⇒ an Unmanaged row). |

**404, never 403.** `get_owned_or_404` raises `Http404` on a cross-Account hit so another Account's
row is indistinguishable from one that does not exist. Never substitute `PermissionDenied`.

**Locked semantics — do not "improve" these:** the row is returned, not the root; `manager IS NULL`
⇒ allow (read *and* write); no ownership axis ⇒ allow; cross-Account ⇒ `Http404`; `request` is the
**second positional** argument, which is what makes every call-site conversion the same mechanical
edit:

```python
thing = get_object_or_404(Model, pk=thing_id)      # before
thing = get_owned_or_404(Model, request, pk=thing_id)   # after
```

### The ownership-root traversal table

`ownership_root` is a **bounded loop** (private `_MAX_TRAVERSAL_DEPTH`, a guard against an FK cycle —
the deepest real chain is `GameEvent → GameRound → Match → Season → League`, 4 hops) over a
module-private `_PARENT_FIELD: dict[type[Model], str]` mapping a model to the **field name** of its
ownership parent. A model absent from the dict that carries `manager` is always a root; a model absent
from the dict that does *not* carry `manager` has **no ownership axis**.

| Model | Carries `manager`? | `_PARENT_FIELD` | Root resolution |
|---|---|---|---|
| `teams.Team` | yes | *(absent)* | self |
| `matches.League` | yes | *(absent)* | self |
| `matches.Tournament` | yes | *(absent)* | self (even with `season_phase` set) |
| `matches.Match` | yes | `season` | self if `season_id is None`, else → `Season` |
| `matches.GameRound` | yes | `match` | self if `match_id is None`, else → `Match` |
| `teams.Player` | no | `team` | → Team |
| `matches.Season` | no | `league` | → League |
| `matches.Conference` | no | `season` | → Season → League |
| `matches.SeasonPhase` | no | `season` | → Season → League |
| `matches.PlayerSeasonRating` | no | `season` | → Season → League |
| `matches.OwnerEvaluation` | no | `league` | → League |
| `matches.TeamSeasonFinance` | no | `season` | → Season → League |
| `matches.PlayerRoundState` | no | `game_round` | → GameRound → (Match → Season → League) |
| `matches.GameEvent` | no | `game_round` | → GameRound → (Match → Season → League) |
| `matches.TournamentParticipant` | no | `tournament` | → Tournament |
| `matches.BracketNode` | no | `tournament` | → Tournament |
| `matches.SeriesMatch` | no | `node` | → BracketNode → Tournament |
| `matches.TournamentPlayerEntry` | no | `tournament` | → Tournament |
| `core.ArenaMap` + all 6 map-config models | no | *(absent)* | **no ownership axis** → `None` |

Do **not** re-derive these — they are deliberate and non-obvious:

- `TeamSeasonFinance.team` and `OwnerEvaluation.team_managed` are `SET_NULL` and are **not** the
  ownership parent; `season` / `league` is.
- `PlayerSeasonRating.player` is **not** the ownership parent; `season` is (a rating is League data).
- `matches.standings.StandingsRow` is a **frozen dataclass, not a model** — never persisted, no
  `manager`, and it appears nowhere in this table.

`_PARENT_FIELD`, `_MAX_TRAVERSAL_DEPTH` and `_has_manager` are **private**: tests assert traversal
*behaviour* through `ownership_root`, never the table itself.

## The global login gate

`LoginRequiredMiddleware` (Django 5.1+) sits immediately **after**
`django.contrib.auth.middleware.AuthenticationMiddleware` and gates the whole project — chosen over
~220 per-view decorators. Settings added by UX-01, in a `# --- UX-01: Accounts (ADR-0038) ---` block
after `AUTH_PASSWORD_VALIDATORS`: `AUTH_USER_MODEL = "accounts.User"` and
`LOGIN_URL = "admin:login"` (ANG-08, ADR-0047: the Admin login is the only Django login page left,
so the gate sends anonymous visitors there; there is no `LOGIN_REDIRECT_URL` /
`LOGOUT_REDIRECT_URL`), plus
`REST_FRAMEWORK["DEFAULT_PERMISSION_CLASSES"] = ["rest_framework.permissions.IsAuthenticated"]`
(was `AllowAny`).

**The exemptions are guarded by `accounts/tests/test_login_exempt_surfaces.py`**, which walks the
live URLconf. Adding an exemption means adding it to that test's allowlist, a deliberate security
decision. There are two kinds:

- **HTML views** are exempt only through an explicit `login_not_required`. The exemptions are the
  Admin login and, since ANG-10 (ADR-0049), the SPA shell: `HTML_EXEMPT_VIEWS ==
  {"django.contrib.admin.sites.login", "core.spa.spa_index", "core.spa.app_redirect"}` (the SPA's
  `index.html` and the `/app/` redirect carry no data; the SPA signs in through the API). Every
  other HTML route (the rest of `/admin/`, `/media/`) stays gated and 302s to
  `/admin/login/?next=...`.
- **Every DRF view is exempt automatically.** DRF 3.15+ `APIView.as_view()` sets
  `login_required = False` itself, and the API views also carry
  `@method_decorator(login_not_required, name="dispatch")` (redundant under DRF 3.15+). The API is
  gated instead by the settings-level `IsAuthenticated`, which returns a **401 JSON** body
  (`WWW-Authenticate: Bearer`, ADR-0041) rather than the middleware's HTML **302** to the login page.
  Logging out of the browser session still locks the API. Only the `ANONYMOUS_API_VIEWS` allowlist
  (`RegisterAPIView`, the three JWT token views and UX-03's five anonymous OAuth views: providers,
  start, callback, pending and complete, and LIVE-09's two shared-games views; each
  `permission_classes = [AllowAny]`) is anonymous-allowed.
- **DESK-01:** the guard walks the Desktop App's URLconf (`desktop_app.urls`) too. Its allowlist is
  `ANONYMOUS_API_VIEWS` plus `desktop_app.launch_code.DesktopLoginView`, the Launch code sign-in
  (see [`../desktop_app/CLAUDE.md`](../desktop_app/CLAUDE.md)).

`process_view` receives the **resolved** view, so an `include()` cannot be wrapped. Both CBV forms
work because `View.as_view()` copies `dispatch.__dict__` onto the returned callable.

All four ANG-01a viewsets have a manager-scoped `get_queryset()` and still **keep** their
class-level `queryset` attribute, because the DRF router needs it for basename introspection.

**API ownership after ANG-01a** ([ADR-0039](../../docs/adr/0039-rest-api-envelope-and-form-bound-writes.md)).
The anonymous response is enveloped — `{"errors": [{"code": "not_authenticated", ...}], "meta": {}}` —
and is a **401** with `WWW-Authenticate: Bearer` since ANG-03 (ADR-0041; it was 403 before). The Team / Player viewsets gained writes (create,
PATCH, slots PUT, add player, generate, roster import, player DELETE); every one resolves its target
through the same owned `get_queryset()` + `get_object()`, so a write against another Account's row is
**404 and leaves the row unchanged**, and every create path stamps `manager_or_none(request)`.
`ArenaMapViewSet` is authenticated but **not** owned (ArenaMap is shared reference data). The
API-03 batch POST's team lookup is still not ownership-scoped (ANG-01b follow-up).

## Invites (`accounts.models.Invite`, `accounts/admin.py::InviteAdmin`)

Registration is **invite-only**. An `Invite` row: `code` (random `secrets.token_urlsafe(16)`,
unique, not editable), optional `email` (only that address may redeem it), `note`, `max_uses`
(default **1**, at least 1), `use_count` (not editable), optional `expires_at` (blank = never) and
`created_at`. Properties: `uses_left`, `is_expired` (`expires_at <= now`) and `is_redeemable`
(uses left and not expired). `Invite.clean` refuses an email lock with `max_uses > 1`: that
address can register only once, so the extra uses could never be spent.

Each sign-up through an invite writes an **`InviteRedemption`** (`invite` FK `CASCADE`,
`related_name="redemptions"`; `user` `OneToOneField(User, SET_NULL)`, `related_name=
"invite_redemption"`; `redeemed_at`). `use_count` only ever grows, so deleting the Account leaves
the redemption with `user = NULL` and never gives the use back. Migration `0004` copied each
used 0003 invite into one redemption plus `use_count = 1` before dropping `used_by` / `used_at`.

Staff create invites in Django admin (`/admin/accounts/invite/`). The add page asks for `email`,
`note`, `max_uses` and `expires_at`; after saving, a success message shows the absolute sign-up
link (`/register?invite=<code>`, the SPA route, ANG-08). The changelist shows *Uses* (`3 / 10`), *Status*
(Active / Used up / Expired) and a *Sign-up link* column while the invite is redeemable; the
change page lists its redemptions in a read-only inline. Tests: `accounts/tests/test_invites.py`.

## Forms (`accounts/forms.py`)

**There is NO password reset**, for want of a mail provider. **Recovery is
`manage.py changepassword`.** (UX-03 lifted the OAuth half of that old deferral: see
[Linked identities](#linked-identities-ux-03-adr-0052).)

Three classes, all bound by the Accounts API below, and the shared Username pieces (UX-03, #646):

- **`username_field()`** builds the required `username` form field: label "Username", the model's
  regex and message, and deliberately **no `max_length`** (the pattern caps it, and a second
  validator would add Django's length message beside the house one).
  **`clean_username_value(username, account=None)`** raises `USERNAME_TAKEN_MESSAGE` (code
  `unique`) when another Account holds the name **regardless of case** (`username__iexact`),
  excluding `account`, so an Account may change only the case of its own name. Each form's
  `clean_username` calls it. The constraint backs it. `ProviderSignupForm` reuses both.
- **The Invite pieces** (UX-03e, #648), shared by `RegisterForm` and `ProviderSignupForm`:
  `invite_field()` (required, "An invite code is required to register."),
  `clean_invite_code(code)` (`invalid` / `expired`), `check_invite_email(form, cleaned)`
  (`wrong_email` on `invite`) and `redeem_invite(invite, user)` (the conditional increment plus the
  `InviteRedemption`; raises the domain exception **`InviteUsedUp`** when the last use is gone, so
  call it inside the atomic block that made the Account). `invite_used_up_error()` is the
  `invalid` error (`INVALID_INVITE_MESSAGE`) the API answers it with.
- **`clean_email_value(email, taken)`** (UX-03 review) raises the form's own `taken` error when
  another Account holds the email **regardless of case** (`email__iexact`). `RegisterForm` and
  `ProviderSignupForm` both call it from `clean_email`, each passing its `email_taken_error()`.
- **`RegisterForm(UserCreationForm)`** — `Meta.model = User`, `fields = ("email", "username")`.
  **Invite-only** self-registration: email + **username (required, UX-03)** + password + confirm +
  `invite` (a code). Its `clean_username` replaces `UserCreationForm`'s, which has Django's
  message. Password
  matching and `AUTH_PASSWORD_VALIDATORS` come from `UserCreationForm`. A taken email, **in any
  case**, is Django's own `unique` error for the field ("User with this Email address already
  exists.", `email_taken_error()`), the one an exact duplicate always gave. `clean_invite` returns the `Invite` row, or `INVALID_INVITE_MESSAGE` for a
  missing / unknown / used-up code and `EXPIRED_INVITE_MESSAGE` past `expires_at`; `clean` adds `WRONG_EMAIL_INVITE_MESSAGE` on `invite` when an
  email-locked invite meets another address (case-insensitive). `save` is atomic: it spends a
  use with a conditional `UPDATE ... SET use_count = use_count + 1 WHERE use_count < max_uses`
  (racing sign-ups for the last use cannot both win; the loser's Account rolls back and `save`
  raises `InviteUsedUp`), then writes the `InviteRedemption`.
- **`UsernameForm(ModelForm)`** (UX-03) — `fields = ("username",)`, bound with
  `instance=request.user` by `PATCH me`; the username is required.
- **`ProviderSignupForm(Form)`** (UX-03e) — `username`, `email`, `invite`, bound by
  `POST oauth/complete/` with `provider_label=` (the provider's display name). The Invite checks
  and messages are `RegisterForm`'s. A taken email **regardless of case** is code `email_taken`:
  "An Account with this email already exists. Sign in with it and link <Provider> under Account."
  It saves nothing; `linking.create_account_from_identity` does.
- **`StyledSetPasswordForm(SetPasswordForm)`** (UX-03e) — `new_password1` / `new_password2` with the
  house labels ("New password", "Confirm new password"), no current password.
- **`StyledPasswordChangeForm(PasswordChangeForm)`** — `PasswordChangeForm` with the house labels;
  only the validation is load-bearing.

**The Username and email races, and a used-up Invite (UX-03e).** Two requests for one name or one
email can both pass the form's check. `api_views.save_or_form_error(form, save)` runs the save in
its own atomic block. On `IntegrityError` it re-checks once the savepoint has rolled back: a name
now taken (case-insensitive) adds the form's `unique` ("That username is taken.") on `username`, an
email now taken (case-insensitive) the form's `email_taken_error()` on `email`, and the response is
the form's 400 (`validate_form_or_raise`'s envelope). An `IntegrityError` with neither taken is
re-raised. **`InviteUsedUp`** from the save adds `invalid` on `invite`, the same 400. Register,
`PATCH me` and `oauth/complete/` all save through it. Its tests pre-insert the clashing row and patch
the check away (`_username_check_misses()` in `test_api_accounts.py`, which also patches
`User.validate_constraints`, since a ModelForm checks the constraint itself; `_email_check_misses()`
patches `clean_email_value` and `User.validate_unique`, the field's `unique=True` check).

## Accounts API (ANG-01g, `accounts/api_views.py`)

Four plain `APIView`s under `/api/accounts/`, routed as explicit `path()`s in
`laserforce_simulator/api_urls.py` and following
[ADR-0039](../../docs/adr/0039-rest-api-envelope-and-form-bound-writes.md) (envelope, Form-bound
writes, errors always raised). The output shape is **`MeSerializer`** (`accounts/serializers.py`):
`{id, email, date_joined, is_staff, self_insert, desktop, desktop_notice, desktop_version, username,
has_password}`, where `self_insert` is
`PlayerSerializer` output of `get_self_insert(user)` or `null` — the raw column is never
serialized, so a drifted link reads `null`. **DESK-01:** `desktop` is `settings.DESKTOP_APP`
(`false` Hosted; the SPA hides Sign out and Change password when it is set) and `desktop_notice`
the Desktop App's reset notice (`desktop_app.notice`), always `null` Hosted. **DESK-04:**
`desktop_version` is the Desktop build's label (`v0.1.0`, `latest abc1234`, `dev`; from
`desktop_app.build_info`), always `null` Hosted. **UX-03:** `username` is the Username or `null`,
and `has_password` is `has_usable_password()` (false for an Account made through a provider until
it sets one). The Desktop-only `GET
/api/accounts/desktop-update/` (the Update notice) is documented in `desktop_app/CLAUDE.md`.

| Method | Path | URL name | Behaviour |
|---|---|---|---|
| GET | `accounts/me/` | `api_accounts_me` | 200 `me` |
| PATCH | `accounts/me/` | `api_accounts_me` | **UX-03:** `{"username": ...}` bound by **`UsernameForm`** (`instance=request.user`; other keys are dropped); 200 `me`. 400 on `field: "username"`: `required` (missing or blank), `invalid` ("Use 3 to 30 letters, digits, _ or -.") or `unique` ("That username is taken.", any case; a case-only change of your own name is allowed). |
| POST | `accounts/register/` | `api_accounts_register` | Binds `RegisterForm` (so `invite` and, since UX-03, `username` are required: 400 on `field: "invite"` / `"username"` when missing / invalid, with the messages above for `username`); a taken email in any case is 400 `unique` on `email`. Saves through `save_or_form_error`: a Username or email race is that same 400, and the Invite's last use spent behind the form check (`InviteUsedUp`) is 400 `invalid` on `invite`, as on `oauth/complete/`, never a 500. 201 `me` of the new Account. Moves the browser's guest results from Shared games to it (`claim_guest_results`, LIVE-09; `oauth/complete/` does too). **Does not log in** (the client then calls `POST /api/token/`); an authenticated caller keeps its own session. |
| POST | `accounts/me/password/` | `api_accounts_password` | Binds `StyledPasswordChangeForm(request.user, ...)`; 204, then `update_session_auth_hash` so the session survives. |
| POST | `accounts/me/password/set/` | `api_accounts_password_set` | **UX-03e:** Set a password, for an Account with no usable password (made through a provider). Binds `StyledSetPasswordForm(request.user, ...)` (`new_password1` / `new_password2`); 204, session kept. 409 `has_password` ("This Account already has a password. Use Change password.") when it already has one. |
| PUT | `accounts/me/self-insert/` | `api_accounts_self_insert` | `{"player": <int>}`, bound through **`SelfInsertParamsForm`** (`accounts/api_forms.py`); 200 `me`. An integer string (`"5"`) is accepted; a missing `player` ⇒ 400 `required`, and `null` / a bool / a fractional float / a list / a non-numeric string ⇒ 400 `invalid`, both on `field: "player"`; a non-object body ⇒ 400 `parse_error`; missing or cross-Account Player ⇒ 404 (`get_owned_or_404`); Unmanaged Team ⇒ 400 `not_eligible` with `NOT_ELIGIBLE_MESSAGE`, nothing written. |
| DELETE | `accounts/me/self-insert/` | `api_accounts_self_insert` | 204, idempotent; clears a drifted link too. |

`NOT_ELIGIBLE_MESSAGE` lives in `accounts/self_insert.py`; the API `not_eligible` error imports it.

Anonymous calls to everything except register are an enveloped 401 `not_authenticated`.
Tests: `accounts/tests/test_api_accounts.py`.

**Angular screens (ANG-06 item 7).** The SPA's `/register`, `/account/password` and the Shell
account menu (My player / Unlink Self-insert) call these endpoints through `AuthService`; see
[`frontend/CLAUDE.md`](../../frontend/CLAUDE.md).

**CSRF.** DRF's `SessionAuthentication` enforces CSRF only for an *authenticated* session. An
anonymous register POST therefore needs no token, but a logged-in browser caller (the ANG-04 client)
must send the CSRF token on every unsafe method -- **including register**. `APIClient` does not
enforce CSRF, so the tests do not cover this. A JWT (`Authorization: Bearer`) caller needs no CSRF token.

## Host keys (IMPORT-13, `accounts/host_keys.py`)

A game server sends matches with `Authorization: HostKey <key>`. `HostKey` (`models.py`) holds `user`
(CASCADE), `name` (unique per Account) and the key's SHA-256 `digest`; the key itself is shown once, by
`create_host_key(user, name)` through `manage.py host_key --user <email> --name <server>`. `--revoke`,
or deleting the row in Admin, stops it. `HostKeyAuthentication` is on `MatchFileAPIView` only, never in
the settings, so a key opens nothing else; an inactive Account's key is a 401. Tests:
`matches/tests/test_match_file_import.py`. Migration `0007_hostkey`.

## JWT token endpoints (ANG-03, `accounts/token_api_views.py`)

`POST /api/token/` (login, `{"email", "password"}`), `/api/token/refresh/` and `/api/token/logout/`.
The access token (15 min) comes back in the body; the refresh token (7 days, rotated and blacklisted
on every refresh) lives only in the httpOnly `refresh_token` cookie scoped to `/api/token/`. No CSRF,
no session. Full contract: `docs/agents/matches/api.md` **ANG-03**; decision:
[ADR-0041](../../docs/adr/0041-jwt-api-auth-with-httponly-refresh-cookie.md). Tests:
`accounts/tests/test_api_token.py`. The three views are in the login-exemption guard's
`ANONYMOUS_API_VIEWS`. The cookie is `Secure` when `settings.REFRESH_COOKIE_SECURE` (default
`True`; the Desktop App sets `False`) and `DEBUG` is off; `set_refresh_cookie(response, refresh)`
is public so the Launch code view sets the same cookie (DESK-01). A password change does **not** revoke outstanding refresh tokens (deferred).

## Linked identities (UX-03, ADR-0052)

An Account can link one Discord, one Google and (#645) one Steam identity: a **Linked identity**
(GLOSSARY). Custom code on stdlib `urllib`, not `django-allauth`
([ADR-0052](../../docs/adr/0052-linked-identities-custom-oauth-and-openid-flow.md)). UX-03a built
linking, UX-03b Steam, UX-03d (#647) sign-in with a linked identity, UX-03e (#648) sign-up
through a provider and Set a password. Spec: #643.

- **`LinkedIdentity`** (`models.py`): `user` (CASCADE, `related_name="linked_identities"`),
  `provider` (`PROVIDER_CHOICES`, in the fixed order `discord` / `google` / `steam`), `uid` (the
  provider's stable id), `display_name`, `linked_at`. Unique on `(provider, uid)` and
  `(user, provider)`. No provider tokens and no `manager` column: a row is only ever reached
  through `request.user`. Admin lists it (`LinkedIdentityAdmin`). Migration `0005_linkedidentity`.
- **Provider layer** (`providers/`): `ProviderIdentity` (frozen: `provider`, `uid`,
  `display_name`, `email`, the email only when the provider says it is verified),
  `ProviderError(code)` (`cancelled` / `provider`), `configured_providers()` (a provider needs its
  `<P>_CLIENT_ID` and `<P>_CLIENT_SECRET` settings; always `[]` when `DESKTOP_APP`),
  `provider_name`, `authorization_url(provider, state, redirect_uri)` and
  `fetch_identity(provider, params, redirect_uri)`. Discord and Google share
  `oauth2.OAuth2Provider`. **Steam** (`steam.py`, #645) is OpenID 2.0: configured by
  `STEAM_LINKING`; the realm is the redirect URI's site root and `openid.return_to` is the callback
  URL carrying `state` (Steam echoes it, so the shared callback view serves it). `fetch_identity`
  maps `openid.mode=cancel` to `cancelled`; it refuses (`provider`) unless the mode is `id_res`,
  `op_endpoint` is Steam's, `return_to` is **exactly** the callback URL before its `?` and its
  query carries `state` (no `startswith`: `.../callback/anything?state=...` is refused),
  `openid.signed` (a comma list) names every one of `op_endpoint`, `claimed_id`, `identity`,
  `return_to` and `response_nonce` (a missing list, or one lacking any of them, is refused:
  `check_authentication` only vouches for signed fields), and `claimed_id` fully matches
  `https://steamcommunity.com/openid/id/<17 digits>`, then posts every `openid.*` param back with
  `openid.mode=check_authentication` and needs `is_valid:true`. uid = the SteamID64; display name =
  `GetPlayerSummaries`' `personaname` when `STEAM_WEB_API_KEY` is set, else (and on any failure
  there) the SteamID64; email always `None`. Tests: `test_provider_steam.py`, and
  `SteamCallbackTests` in `test_api_oauth.py`. **Adding a provider** is its own module with a `PROVIDER` object of
  the `base.Provider` shape, plus one line in `providers/__init__.py::_REGISTERED`, whose order
  is every list's order.
- **`providers/network.py::http_json`** is the **only** network call (10 s timeout, form-encoded
  `data`, a JSON object or key-value lines back). Provider modules call it as
  `network.http_json(...)`, so tests replace that one name: `tests/provider_fakes.py::FakeNetwork`
  records each call and answers canned replies. No test reaches a provider.
- **Linking services** (`linking.py`): `account_for(identity)`, `link_identity(user, identity)`
  (idempotent, refreshes `display_name`; `ProviderAlreadyLinked` for a second uid at a provider;
  `IdentityLinkedElsewhere` for another Account's identity, enforced by the `(provider, uid)`
  constraint, so a race is refused the same way; when both hold, `IdentityLinkedElsewhere` wins)
  and `unlink(user, provider)` (raises
  `LinkedIdentity.DoesNotExist`; **#648:** raises `LastSignInMethod` when the Account has no
  usable password **and** this is its only link; one test per condition in `test_linking.py`).
  **`create_account_from_identity(form, identity)`** (#648) makes the Account from a valid
  `ProviderSignupForm` in one `transaction.atomic`: the User (`password=None`, so unusable), the
  Invite redemption (`redeem_invite`) and the `LinkedIdentity`. When another Account linked the
  identity since the callback, the `(provider, uid)` constraint refuses it and
  `IdentityLinkedElsewhere` rolls everything back (no Account, no Invite use).
  **No matching by email anywhere** (decision 13).
- **Flow state** (`oauth_flow.py`): `new_flow` signs `{provider, purpose, user, nonce}` with its
  own salt (`STATE_SALT`, 600 s); `purpose` is `link` (`user` = the caller) or `signin` (`user`
  always `null`, also for a signed-in caller). The one definition is here: `Purpose =
  Literal["link", "signin"]` with `PURPOSE_LINK` / `PURPOSE_SIGNIN` (`FlowState.purpose` is
  typed with it; `api_forms.OAuthStartParamsForm` imports the two constants). The httpOnly `oauth_nonce` cookie holds
  **`<purpose>.<nonce>`** (`Path=/api/accounts/oauth/`, `SameSite=Lax`, max-age 600, `Secure`
  under the refresh cookie's rule); `split_nonce_cookie` splits it. `read_state` raises
  `FlowExpired` unless the signature is good and fresh, the provider is the path's, and the
  cookie's nonce part is the state's nonce. **The purpose part is an unsigned hint** read only
  when the state cannot be trusted, to pick the landing screen: `link` lands on `/account`,
  anything else (`signin`, no cookie, no dot, another word) on `/login`. It can choose only
  between those two fixed paths. **The pending sign-up** (#648): `set_pending_cookie(response,
  identity)` signs `{provider, uid, display_name, email}` with its own salt (`PENDING_SALT`) into
  the httpOnly `oauth_pending` cookie (same path, `SameSite` and `Secure` rule, max-age 900);
  `read_pending(token)` returns the `ProviderIdentity` or raises `FlowExpired` (missing, tampered,
  other salt, older than 900 s); `delete_pending_cookie(response)`. Nothing touches the database
  until complete.
- **API** (`oauth_api_views.py`, routed in `api_urls.py`):

| Method | Path | URL name | Behaviour |
|---|---|---|---|
| GET | `accounts/oauth/providers/` | `api_accounts_oauth_providers` | Anonymous. `[{"id", "name"}]` in `configured_providers()` order. |
| POST | `accounts/oauth/<provider>/start/` | `api_accounts_oauth_start` | `AllowAny`. Binds `OAuthStartParamsForm` (`purpose`: `link` / `signin`; `required` / `invalid_choice`). Checks provider (404), then the form (400), then `link` while anonymous (401). `signin` is anonymous. `{"url"}` plus the `oauth_nonce` cookie. |
| GET | `accounts/oauth/<provider>/callback/` | `api_accounts_oauth_callback` | Anonymous, **no authentication class**: the Account comes from the state (link) or from `account_for(identity)` (sign-in). Always a 302 to a fixed path, never a URL from the request. **Link:** `/account?linked=<p>`, `/account?error=<code>&provider=<p>` (`cancelled`, `provider`, `linked_elsewhere`, `already_linked`), `/login?error=expired&provider=<p>` when the state's user is gone or inactive. **Sign-in:** a linked active Account gets `set_refresh_cookie(response, RefreshToken.for_user(user))` and `/` (the Launch code's pattern; the SPA's start-up refresh signs in); an inactive one `/login?error=inactive&provider=<p>`; any provider failure `/login?error=<code>&provider=<p>`; **no Account linked: `set_pending_cookie` and `/signup/complete` (#648), no User created.** Never matched by email (decision 13): a verified email equal to an Account's still goes to sign-up. **Untrusted state** (tampered, expired, other provider, nonce missing or different): `expired`, on `/account` when the cookie's hint is `link`, else on `/login`. Unknown or unconfigured provider 404. Always deletes `oauth_nonce`. The redirect URI is `request.build_absolute_uri(reverse(...))`, `https` behind Funnel. |
| GET | `accounts/links/` | `api_accounts_links` | `[{"provider", "display_name", "linked_at"}]` of `request.user`, in provider order. |
| GET | `accounts/oauth/pending/` | `api_accounts_oauth_pending` | **#648.** Anonymous, no authentication class. `{"provider", "display_name", "email"}` from `oauth_pending` (the uid stays in the cookie; `email` is `null` for Steam). Missing / tampered / expired cookie: 400 `expired` (`field: null`, "That sign-in took too long or was started in another browser. Try again."). |
| POST | `accounts/oauth/complete/` | `api_accounts_oauth_complete` | **#648.** Anonymous, no authentication class. The pending cookie first (400 `expired` as above, nothing created), then binds `ProviderSignupForm` (`username`, `email`, `invite`; 400 field errors), then `create_account_from_identity` through `save_or_form_error`, so a Username or email race is the form's 400 (`unique` on `username`, `email_taken` on `email`), never a 500. 201 `me` (`has_password: false`), sets the refresh cookie and deletes `oauth_pending`. Identity linked elsewhere since the callback: 409 `linked_elsewhere` ("That <Provider> account is already linked to another Account."), rolled back. The Invite's last use spent behind the form check (`InviteUsedUp`): 400 `invalid` on `invite`, rolled back. A refused form keeps the cookie. |
| DELETE | `accounts/links/<provider>/` | `api_accounts_link` | 204; no link there (or no such provider) 404 `not_found`. **#648:** `LastSignInMethod` is 409 `last_sign_in_method`: "Set a password or link another account before unlinking <Provider>." |

  The five anonymous views are in the login-exemption guard's `ANONYMOUS_API_VIEWS`, and
  `links/` has its own N+1 guard in `api/tests/test_list_query_counts.py`.
- **Settings:** `DISCORD_CLIENT_ID` / `_SECRET` and `GOOGLE_CLIENT_ID` / `_SECRET` from the
  environment, default `""`; `STEAM_LINKING` (bool, default `False`) and `STEAM_WEB_API_KEY`
  (default `""`) the same (`tests/test_oauth_settings.py`). Registration steps:
  `docs/self-hosting.md` *Sign in with Discord, Google or Steam*.
- **SPA:** `/account` (`account/account-page/`, desktop-guarded) holds the Linked accounts card
  (`account/linked-accounts/`), and `/login` the `Sign in with <Name>` buttons; see
  [`frontend/CLAUDE.md`](../../frontend/CLAUDE.md).
- Tests: `test_linking.py`, `test_providers.py`, `test_provider_steam.py`, `test_api_oauth.py`,
  `test_api_oauth_signup.py` (#648: pending, complete, `ProviderSignupForm`; `_HostilePending`
  holds the no-cookie / tampered / other-salt / expired fixtures, run against both endpoints),
  `test_oauth_settings.py`. In `test_api_oauth.py` the callback's hostile inputs run once per
  purpose: `_HostileCallback` and `_SteamCallback` (`__test__ = False`) hold them, and a
  `link` and a `signin` subclass each run them (`SigninCallbackHostileTests` links the
  identities first, so a leak would sign someone in; none may set `refresh_token`).

## Stamping — where `manager` is set

Every site sets the Manager **at creation** from `request.user` via `manager_or_none(request)`.
Sites: the API Team create; `teams.services._generate_teams` and
`matches.league_services.create_league_and_season`, which each take **one keyword-only `manager`
parameter** (an omitted kwarg leaves the row Unmanaged); the League's free-agent pool Team; both
`league_play_services.setup_member_night` draw Teams; `tournament_services.create.create_tournament`'s
Tournament and `tournament_services.draw.run_draw`'s drawn Team; the post-hoc `stamp_manager(...)`
in `matches.services.create_sandbox_match` / `create_sandbox_round` on the `Match` / `GameRound`
**returned by** `BatchSimulator`; and the three `Season._build_*` embedded-Tournament sites
(`manager=self.league.manager`).

**ANG-01a additions.** The roster-import helpers `_check_db_slot_collisions` / `_apply_roster`
(now in `teams/services.py`) take a **required keyword `manager`**: Teams named in a CSV resolve only
among the Account's own + Unmanaged Teams, and a miss creates a Team **stamped** with the importer —
this closed a leak where importing appended to (and echoed player names from) another Account's
same-named Team. Callers: the API `POST /api/teams/import/` and the Tournament participant import.
The API `POST /api/teams/` and `POST /api/teams/generate/` stamp the same way.

`manager` is deliberately **not** threaded through `BatchSimulator` or `matches/simulation/*` — those
run in worker processes with no request. Rows they create stay Unmanaged, which is fully accessible.

The global `"Free Agents"` singleton Team (`teams.models.get_free_agents_team()`) is **never
stamped**: it is a cross-Account shared pool, and stamping it would let the first Account to run
`generate_players` with `num_teams == 0` capture it permanently and 404 it for everyone else.
`_generate_free_agents` and `get_free_agents_team()` keep their signatures verbatim.

## Management command — `claim_unmanaged`

```bash
python laserforce_simulator/manage.py claim_unmanaged --user <email>
```

Stamps **every Unmanaged row on all five roots** to one Account, inside a single
`transaction.atomic()`, iterating `Team` → `League` → `Tournament` → `Match` → `GameRound` and
running `Model.objects.filter(manager__isnull=True).update(manager=user)` per model. Because it uses
`.update()`, **no `save()` signals fire and no `auto_now` column is touched**. Unknown email raises
`CommandError`. Output is six lines — five unstyled `<Model>: N claimed` lines plus a
`self.style.SUCCESS` total. **Idempotent:** a second run matches nothing and prints `0` for every
model.

This command exists *instead of* a `RunPython` backfill. A backfill to "the first superuser" is not
merely skipped but **vacuous** — a custom user model means a new, empty user table on every existing
database, so it would find nobody and stamp nothing. See
[ADR-0004](../../docs/adr/0004-simulation-data-is-disposable.md).

## Self-insert (UX-02)

An Account may link **one** existing `Player` as its **Self-insert** (GLOSSARY.md) — a vanity record
of the human behind the Account. It is a **link, not a copy**: linking never moves, enrols,
re-rosters or re-simulates the Player, and the Player does **not** appear on any simulated Team
because of it. **No simulation / RNG / `BatchSimulator` change, no re-baseline**, and
`accounts/permissions.py` is untouched.

### The field

```python
self_insert = models.OneToOneField(
    "teams.Player", null=True, blank=True, on_delete=models.SET_NULL,
    related_name="self_insert_of",
)
```

- Stored on **`User`**, not on `Player` — the Account owns the choice; `Player` gains no column.
- `SET_NULL`: deleting the Player (or its Team, which cascades the Player) just leaves the Account
  with no Self-insert.
- OneToOne ⇒ a Player is at most one Account's Self-insert (DB unique constraint).
- Reverse accessor `player.self_insert_of` raises `RelatedObjectDoesNotExist` when unlinked —
  **production code never reads it**; use the helpers below.
- `accounts/admin.py` is **not** changed (the field is not in `UserAdmin.fieldsets`).

### Domain helpers (`accounts/self_insert.py`)

A **separate module, deliberately not `permissions.py`**: the permission seam table above is the
*entire* public surface of that module, and the Self-insert is a domain feature built *on* the seam,
not part of it. Exactly four public functions:

| Name | Contract |
|---|---|
| `get_self_insert(user) -> Player \| None` | **The drift guard — read-only.** `None` for `None` / anonymous. `None` with **zero queries** when `user.self_insert_id is None` (the column is already on the loaded `User` row, so an unlinked Account costs nothing extra). Otherwise **one** query: the Player with `select_related("team")`, filtered `team__manager_id=user.pk`. Returns `None` when the link has **drifted** (the Player's Team is now Unmanaged, or another Account's — e.g. the Player moved to the global "Free Agents" Team). **Never writes**: a drifted link stays in the column and silently reappears if ownership returns. Does not touch the `user.self_insert` related-object cache. |
| `is_self_insert_eligible(player, user) -> bool` | **Strict.** True iff `user` is authenticated **and** `player.team.manager_id` is not `None` **and** equals `user.pk`. An **Unmanaged** Team's Players are **not** eligible — readable/writable under the Unmanaged-row rule, but not linkable until `claim_unmanaged` stamps them. The "Free Agents" singleton is never stamped, so its Players are never eligible. |
| `set_self_insert(user, player) -> None` | Precondition (caller-checked): eligible. One `transaction.atomic()`: (1) **stale-link takeover** — clear any *other* Account's link to this Player (a drifted link elsewhere; the strictly-owning Account wins), run first so the OneToOne unique constraint never fires; (2) set and `save(update_fields=["self_insert"])`. Linking a second Player **replaces** the first; idempotent on the current link. Touches nothing else. |
| `clear_self_insert(user) -> None` | Sets `None` and saves `update_fields=["self_insert"]`. Clears the raw column even when the link had drifted. |

### Surfaces

Link and unlink go through `PUT` / `DELETE /api/accounts/me/self-insert/` (see
[Accounts API](#accounts-api-ang-01g-accountsapi_viewspy)); `MeSerializer.self_insert` is the read.

## Migrations

Eight files; only `0004_invite_max_uses_expiry` has a `RunPython`:

- `accounts/migrations/0001_initial.py` — `CreateModel` for `User` with
  `managers = [("objects", accounts.models.UserManager())]`; dep
  `auth.0012_alter_user_first_name_max_length`.
- `teams/migrations/0015_team_manager.py` — one `AddField`; deps
  `swappable_dependency(AUTH_USER_MODEL)` + `teams.0014_player_team_health_injury`.
- `matches/migrations/0062_manager_ownership_and_league_visibility.py` — **one** migration carrying
  all five matches-app changes in order (`league.manager`, `tournament.manager`, `match.manager`,
  `gameround.manager`, `league.visibility`); deps `swappable_dependency(AUTH_USER_MODEL)` +
  `matches.0061_conference_map_rotation`.
- `accounts/migrations/0002_user_self_insert.py` (**UX-02**) — one `AddField` (`user.self_insert`);
  deps `accounts.0001_initial` + `teams.0015_team_manager`. **No cycle:** `teams.0015` depends on
  `swappable_dependency(AUTH_USER_MODEL)`, which resolves to `accounts.__first__` = `0001`, not
  `0002`. The reverse relation generates **no** `teams` / `matches` / `core` migration.

- `accounts/migrations/0003_invite.py` — one `CreateModel` (`Invite`); dep `accounts.0002_user_self_insert`.
- `accounts/migrations/0004_invite_max_uses_expiry.py` — adds `max_uses` / `use_count` / `expires_at`,
  creates `InviteRedemption`, **one `RunPython`** copying used invites into redemptions, then drops
  `used_by` / `used_at`. Reversing it restores the columns empty (the copy's reverse is a no-op).
- `accounts/migrations/0005_linkedidentity.py` (**UX-03a**) — one `CreateModel` (`LinkedIdentity`)
  with its two unique constraints; dep `accounts.0004_invite_max_uses_expiry`.
- `accounts/migrations/0006_user_username.py` (**UX-03c**, #646) — `AddField` (`user.username`,
  nullable, so existing rows get `NULL`) then `AddConstraint` (`user_username_ci_unique` on
  `Lower("username")`); deps `accounts.0005_linkedidentity` (plus the `auth` / `teams` leaves the
  autodetector recorded).

`core` is untouched and stays at `0004_map05_cell_ranking_and_strong_spots`.

> ### ⚠️ `AUTH_USER_MODEL` deployment hazard
>
> Setting `AUTH_USER_MODEL` after `auth` / `admin` migrations have already been applied against
> `auth.User` raises, **on existing databases only**:
> `InconsistentMigrationHistory: Migration admin.0001_initial is applied before its dependency
> accounts.0001_initial`.
>
> **CI and the test suite are unaffected** — the test database is created fresh every run, so
> `pytest` goes green while the dev `db.sqlite3` and the Fly.io Postgres both break. Never read a
> green suite as proof the deploy is healthy.
>
> The approved recovery is a **fresh database** (ADR-0004 — simulation data is disposable): delete
> `db.sqlite3` locally / re-provision the Fly.io Postgres, then `migrate` and `createsuperuser`.
> Explicitly **not** a data migration, a migration-history rewrite, or a `--fake` shim.

## Tests

`accounts/tests/` — `test_user_model.py` (`USERNAME_FIELD`, `REQUIRED_FIELDS`, the optional
30-character `username` column (NULL by default), email uniqueness; UX-03's Username validator, its
case-insensitive unique constraint and Admin storing a blank Username as NULL; both `UserManager`
creators and their `ValueError`s), `test_auth_views.py`
(anonymous API → 401 JSON envelope, never a 302), `test_permissions.py` (every
public name in the seam; traversal *behaviour*, never `_PARENT_FIELD`; **404 never 403**; the
Unmanaged read/write/list rule) and `test_claim_unmanaged.py` (the six output lines, the counts,
`CommandError`, idempotency), and `test_self_insert.py` (**UX-02** — the field, `SET_NULL` on Player
and Team delete, OneToOne uniqueness; the four `self_insert.py` functions incl. zero queries when
unlinked and drift ⇒ `None` with the column unchanged). The gate's own 302 to the Admin login is
pinned in `core/tests.py` `ServeMediaTests`.

> **Fixture warning (UX-02):** most fixtures create **Unmanaged** Teams. A test expecting a
> successful link must first set `team.manager = get_shared_manager()` — otherwise `get_self_insert`
> returns `None` by design.

Ownership coverage for the roots themselves lives in `matches/tests/test_ownership.py` and
`teams/tests/test_ownership.py`.

The root `conftest.py` carries an **autouse login fixture** (`SHARED_MANAGER_EMAIL`,
`get_shared_manager()`, `force_login_shared_manager`) that logs every DB-backed test in as one shared
Account via `force_login`. It **does nothing** for a test with no database access, and it **cannot
reach clients a test instantiates itself** — 73 such `Client()` / `APIClient()` sites across 5 files
call `force_login(get_shared_manager())` explicitly. `get_shared_manager()` uses `get_or_create` inside
the test's own transaction, so `pytest -n auto --dist worksteal` workers never collide.

## See also

- [ADR-0038](../../docs/adr/0038-accounts-and-uniform-manager-ownership.md) — the decision record.
- Seam contract:
  [`.claude/worktrees/ux-01-seam-contract.md`](../../.claude/worktrees/ux-01-seam-contract.md).
- GLOSSARY.md **Account** / **Ownership root** / **Unmanaged row** / **League visibility** terms and
  the rewritten **Manager** entry.
- [`../teams/CLAUDE.md`](../teams/CLAUDE.md) — `Team.manager` and the `Team.managed_in_leagues`
  naming hazard.
- [`docs/agents/matches/accounts-ownership.md`](../../docs/agents/matches/accounts-ownership.md) **UX-01** — the four matches-app roots and the
  dormant `League.visibility`.
- [`../core/CLAUDE.md`](../core/CLAUDE.md) — why `ArenaMap` is deliberately not owned.
- PLAN.md **UX-01**.
- **UX-02** Self-insert: seam contract
  [`.claude/worktrees/ux-02-seam-contract.md`](../../.claude/worktrees/ux-02-seam-contract.md),
  GLOSSARY.md **Self-insert**, PLAN.md **UX-02**.
