# Linked identities: a custom OAuth2 / OpenID flow, with sign-in and invite-only sign-up

**Status:** Accepted (UX-03 grill, 2026-12-23). Lifts the OAuth deferral in
[ADR-0038](0038-accounts-and-uniform-manager-ownership.md). Builds on
[ADR-0041](0041-jwt-api-auth-with-httponly-refresh-cookie.md).

## Context

An Account can sign in only by email and password, or by the Desktop App's Launch code. The owner
wants a person to attach their Discord, Google or Steam account to an Account, sign in with it, and
sign up with it. Later work (host upload, per-player history) needs a stable identity for a person.

Discord and Google speak OAuth2. Steam speaks only OpenID 2.0. The API authenticates with an
in-memory JWT access token and an httpOnly refresh cookie (ADR-0041). Registration is
invite-only (ADR-0038).

## Decision

- **A custom flow on stdlib `urllib`, not `django-allauth`.**
  - Discord and Google use the OAuth2 authorization code flow.
  - Steam uses OpenID 2.0: `checkid_setup`, then a server-side `check_authentication`, with the
    SteamID64 taken from `claimed_id`.
  - Every provider call goes through one function, which tests replace.
- **A Linked identity** (`accounts.LinkedIdentity`) is `(provider, uid)`, unique, owned by one
  Account. An Account has at most one per provider. No provider access or refresh token is stored.
- **Each flow is bound to its Account and its browser.** `state` is signed (`django.core.signing`,
  10 minutes) and names the provider, the purpose (`link` / `signin`), the Account for a link, and a
  nonce. The same nonce sits in a short-lived httpOnly cookie. The callback needs both. Without the
  cookie, anyone could send a victim their own link URL and attach the victim's provider account to
  theirs.
- **The callback redirects only to fixed SPA paths**, and never reads a target from the request.
- **Sign-in ends like the Launch code.** The callback sets the ordinary refresh cookie
  (`set_refresh_cookie`) and redirects to `/`, so no token ever travels in a URL.
- **No matching by email.** A provider identity signs in only the Account that linked it. A
  matching email is never enough, because whoever controls a provider account with that address
  would get in.
- **Sign-up through a provider keeps the Invite.** An unknown identity gets a signed, 15-minute
  pending sign-up cookie and the account setup screen, which asks for username, email and Invite
  code. Nothing is written until setup completes. The Account then has no usable password until
  the person sets one.
- **An Account always keeps a way in.** Unlinking is refused when the Account has no usable password
  and no other Linked identity.
- **Off in the Desktop App.** It is one local Account on a random loopback port. Fixed redirect URIs
  and shipped client secrets do not fit it.

## Considered options

- **`django-allauth`.** Rejected. It brings its own session login, account and email models, and
  (headless) token scheme, which overlap UX-01's `User` and ADR-0041's tokens. Its sign-up rules
  would also have to be bent around the Invite.
- **`social-auth-app-django`.** Rejected for the same overlap. It is also a pipeline framework for
  three providers whose calls are a few lines each.
- **Attach only, with no sign-in.** The owner overruled it: linked providers are sign-in options.
- **Sign-up with no Invite.** Rejected. Open registration is a larger change than linking.
- **Storing provider tokens.** Rejected. Nothing calls a provider API after linking.

## Consequences

- Five new anonymous endpoints join the login-exemption allowlist.
- Provider credentials are env vars. A provider with none configured is hidden, so providers can be
  turned on one at a time.
- Unlinking does not revoke refresh tokens already issued. This matches the existing password-change
  deferral.
- `User.username` comes back (UX-01 dropped it) as an optional public name that never signs anyone
  in.
