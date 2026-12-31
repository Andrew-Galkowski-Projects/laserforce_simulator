# Shared games run in their own process

**Status:** Accepted (LIVE-08, 2026-12-30). Builds on [ADR-0049](0049-django-serves-the-spa-in-every-deploy.md).

## Context

Several people play one simulated game. Somebody has to run it: play a tick every half second, hold
an open connection to each person and decide which tags count. Gunicorn has three synchronous
workers, and each answers one request at a time, so it can do neither.

A game costs about 12 ms a tick and 3 KB a tick for each person.

## Decision

- **One more process, beside the app** (the owner's choice, 2026-12-30): `manage.py live_server`,
  the same image and settings, port 8001. It speaks JSON over WebSockets (`websockets`). Tailscale
  sends `/live/` to it, so the page needs no other address.
- **Lobbies and games live in its memory only.** A restart ends them. Only each person's result is saved, when a game ends (LIVE-09). There is exactly one such
  process, and it takes at most 20 games.
- **A signed ticket carries the setup.** Hosting needs an Account: the API checks the teams and the
  map as for any new game and signs them for five minutes. The game server trusts the signature, so
  it needs no sign-in of its own, and guests need none at all.
- **The game server decides.** It limits how far a person walks and how often they shoot, checks that
  they can have seen who they tag, and sends each person only what their player can see or hear.
- The Desktop App has no game server, and hides the screens.

## Consequences

- The self-host stack has one more container. Two of it would split the lobbies, so it cannot be
  scaled out as it is.
- Updating the site ends the games being played.
- A person's hits still come from their own screen, checked but not repeated on the server. Someone
  who writes their own client can aim perfectly. They cannot walk through walls, shoot faster, tag
  through walls or see hidden players.
- A shared game cannot be replayed from its seed alone, because people's actions are not saved.

## Rejected alternatives

- **The host's browser runs the game.** No server, but the game ends when the host leaves, and the
  host sees everything and could decide anything.
- **Django Channels.** Moves the whole app to ASGI and needs a layer between processes, for one
  process that needs neither.
- **Lobbies in the database.** They would survive a restart, but the games in them would not.
