# Hosted lobbies (`laserforce_simulator/lobbies/`)

A **Hosted lobby** is a game of `fps_sm5` on a player's own PC, listed here so others can find it.
The site holds the list and introduces the two games; the match goes directly between them. The
reasons are in [ADR-0056](../adr/0056-hosted-lobbies-live-in-one-processs-memory.md). The game's side
and the contract are `fps_sm5`'s `docs/agents/net/lobby-site.md`: change both together.

| File | What it holds |
|---|---|
| `fields.py` | Each field's rule, `Endpoint`, and `Refused` (the error key and status) |
| `board.py` | `Board`: lobbies, waiting joiners, every limit. `now` is passed in |
| `introduce.py` | Where a joiner and a host are told to send: the one place for a relay |
| `source.py` | `source_of`: the address a request came from, and whether `udp` must match it |
| `blocks.py` | `BlockList`: the `LobbyBlock` rows, read again every 10 s |
| `views.py` | The calls, and the process's one `board` and `block_list` |

## The game's calls

Plain JSON objects, not the site's envelope; a refusal is `{"error": "<key>"}`. No sign-in. The body
needs `Content-Type: application/json` and is at most 1024 bytes (413 `too_large`).

| Call | Answer |
|---|---|
| `POST /api/lobbies/` the ten listing fields, `key`, `udp`, maybe `lan` | `{ok, id, poll_ms}` |
| `GET /api/lobbies/` | `{lobbies}`: the ten fields and `id` |
| `POST /api/lobbies/<id>/join/` `{protocol, udp}` | `{join, via, address, port}` |
| `POST /api/lobbies/joins/` `{key}` | `{joins: [{join, address, port}], poll_ms}`, each joiner once |
| `POST /api/lobbies/remove/` `{key}` | `{ok}` |

- `map`, `lobby_mode`, `phase` and `max_players` are only bounded, so a newer game needs no newer site.
- A join with another `protocol` than the lobby's is 400 `protocol`: neither side learns an address.
- `joins/` for a lobby the list lost is 404 and counts against no limit.
- Limits beyond the contract's: 24 joiners waiting a lobby (`full`), 120 `joins/` a minute a lobby,
  8 new lobbies in 2 s an address. The gap between two reports is
  1.5 s here, not the contract's 2, to allow for a slow network.

## Staff

`/lobbies` in the SPA (the account menu, for staff) reads `GET manage/` and sends
`POST <id>/take-down/ {block}`. Both use the envelope and a normal sign-in.

- **Remove**: the lobby's `key` is refused (`blocked`) for 24 hours, as its game goes on reporting.
  The host can open another lobby.
- **Remove and block**: also keeps the host's address from listing and joining. Delete the
  **Lobby block** in the Admin to undo it. Home addresses change, so a block may outlive its use.
- The page works only where `LOBBIES_HERE` is on: on the self-host stack that is the public
  address, not `localhost:8000`.

## Running it

`manage.py runserver` holds the list itself (`LOBBIES_HERE` defaults to on), takes the sender from the
connection and skips the address match, so a game on the same PC can use it. `udp` must still be a
public address.
