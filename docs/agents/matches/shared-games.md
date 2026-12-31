# matches: Shared games (LIVE-08 to LIVE-10)

A **Shared game** is a Live round several people play at once. Any of the twelve slots can have a
person; the simulator plays the rest. The engine side is `live-round.md`; the reasons are in
[ADR-0055](../../adr/0055-shared-games-run-in-their-own-process.md). The Round is never saved; each
person's result is (below).

## Running it

`python laserforce_simulator/manage.py live_server [--host 127.0.0.1] [--port 8001]`. The dev SPA
expects port **8010** (a worktree's **8011**): `environment.liveUrl`. In production `liveUrl` is
`/live/`, which Tailscale sends to the `live` container; opened at `localhost`, the page asks port
8001 directly (`liveAddress`). It needs the app's `SECRET_KEY` and database.

## The server (`matches/live_server/`)

| File | What it holds |
|---|---|
| `tickets.py` | `make_ticket` (the API's side) and `read_ticket`; valid 300 s |
| `game.py` | `SharedGame` and `Member`: lobby, slots, host, what each did this tick. No sockets, no clock |
| `server.py` | `LiveServer`: connections, codes, the clock of each game, limits |

`POST /api/rounds/shared-ticket/` `{team_red, team_blue, arena_map, public}` gives an Account
`{ticket}`.

One JSON object a message, its kind in `t`; the page's types are in
`frontend/src/app/matches/shared-play/shared-protocol.ts`.

| From the page | |
|---|---|
| `host` `{ticket, name, pass}` / `join` `{code, name, key, pass}` | Sit down. `key` is the secret of an earlier `welcome`: the same member and slot again. `pass`: whose results these are; without a good one they play unsaved |
| `list` | The public games |
| `pick` `{slot}` | Take a `tag_id`, or give it back (`null`). During a game this is a drop in |
| `start` / `again` | The host only: start; back to the lobby after the end |
| `act` `{n, action}` | What they did since the last one, `LiveRound`'s action. Several a tick add up |
| `at` `{x, y, h}` | Where they stand, for the others to draw between two ticks |

| From the server | |
|---|---|
| `welcome` `{code, member, key, setup}` | Seated |
| `lobby` | State, members, their slots, the host. After every change |
| `frame` `{frame, ack}` | A tick as this person notices it; `ack` is the last `n` in it |
| `moves` `{players}` | Five times a tick: the people they can see |
| `watch` `{tick, over, score}` | A tick for someone without a slot |
| `list`, `error` `{message}`, `ended` `{message}` | `ended`: this connection is out of the game |

- The first member hosts. When the host leaves, the next one does. A slot whose person leaves goes
  back to the simulator at once.
- A game nobody is in stops after 60 s, one that is over after 10 minutes. At most 20 games.
- A connection sending more than 60 messages a second, or falling 60 behind, is cut.
- `random` is module-level, so each game swaps its own RNG state in and out (`_own_dice`).

## `LiveRound(..., shared=True)`

- `play({tag_id: action})` is `step` for several people; `frame(tag_id)` is one person's view.
- Walking: at most 8 ft a tick, 16 ft saved up, along open floor. Shots: what the phaser can fire.
- **A tag counts when the shooter can have seen the target in the last two ticks** (`_was_seen`), as
  their screen is a moment behind. A square is not in its own sight list, so ask `_sees`, not
  `can_see`: two people often stand on one square.
- A player out of sight has `cell: null` and only what everybody knows. `heard` says roughly where a
  sound came from.

## Results (LIVE-09, `matches/shared_results.py`)

- When a game ends, or everybody has been gone 60 s (`finished` is false then), the server saves one
  `SharedGameRecord` (names and score) and a `SharedGameResult` for each player each person played.
  It counts only their own time in the slot: `SharedGame._count` takes the counters when they get it
  and when they leave it. A restart of the server loses the games being played, results too.
- They are apart from everything simulated: no career stats, no Elo, no Round.
- **Whose they are.** `POST /api/shared-games/pass/` signs a pass (valid 24 h) for the Account, or for
  a guest. A guest is a random id in the httpOnly `lf_guest` cookie (400 days, `/api/`); the table
  holds only its hash. Another browser or a cleared cookie is another guest.
- **Signing up moves them.** `claim_guest_results` runs in `accounts/register/` and
  `accounts/oauth/complete/`, and nowhere else: signing in to an Account that exists takes nothing,
  as someone else may have played in that browser. An **Invite** is still needed.
- `GET /api/shared-games/`: the caller's newest 100, Account or guest. Both endpoints are on the
  login gate's allowlist.

## The pages (`frontend/src/app/matches/shared-play/`)

`/play` (public games, a box for a code), `/play/results` (your results), `/play/:code` (lobby and game) and `/play/new` (hosts the
ticket in the navigation state) sit outside the Shell and need no sign-in. `/rounds/host-game` is
the setup form, kind `'host'`, for Accounts. All are off in the Desktop App.

- **Find a game** (LIVE-10) opens a public game with room: one still in its lobby first, then the one
  with the most people. With none, an Account goes to the hosting form, which lists the game.
- `shared-line.ts` holds the connection. It retries every 2 s, 15 times, and keeps the `key` in
  `sessionStorage` (`lf-shared-<CODE>`), so a reload goes straight back in.
- The arena is Drop in's `DropInGame` and `DropInStage`. With the `at` hook the game is shared: it
  never waits for an answer, never pauses, and follows the server when the two disagree by much.
- Speed, sight and fog are the defaults for everybody; keys, camera and sound are their own.

Tests: `matches/tests/test_shared_results.py`, `matches/tests/test_live_server.py` (over real sockets too), `SharedRoundTests` in
`test_live_round.py`, `shared-play.spec.ts`.
