# Hosted lobbies live in one process's memory

**Status:** Proposed (2027-01-01). Follows [ADR-0055](0055-shared-games-run-in-their-own-process.md).

## Context

Players of `fps_sm5` host games on their own PCs. Other players need a list of those games, and
the host and the joiner each need the other's home address to reach each other. Nobody else may
see one.

Every host asks every two seconds who is coming: many small calls, unlike the rest of the site. The
two should not be able to slow each other down.

## Decision

- **One more container of the same image**, `lobbies`, running waitress. Tailscale sends
  `/api/lobbies/` to it. `LOBBIES_HERE` is off in every other container. Waitress suits many
  small calls. In a trial 200 hosts asked every two seconds, and the median answer took 12 ms.
- **Lobbies, joiners and limits are in that process's memory only**, and expire by themselves. No
  address reaches the database, Redis, a backup or a log; the container logs no requests.
- **The sender's address is Tailscale's `X-Forwarded-For`.** Tailscale replaces one the client sent
  (seen 2027-01-01 with real requests, version 1.104.1). The container publishes no port, so
  nothing but Tailscale can reach it from outside. `X-Real-IP` is passed through unchecked and is
  never read.
- **A game may only name its own address**, so nobody can list a stranger's PC or aim a game at it.
  A request without Tailscale's public-link header, from the private network, is the operator's own
  device, and skips that match.
- **The list shows a random id, never an address.** Only a join gives one out, to both sides, and
  `lobbies/introduce.py` alone decides which. A relay would be added there.
- **A block is a keyed hash** of an address in the database, with the lobby's name to tell it by.

## Consequences

- A restart empties the list. A host is told `not_listed`, reports again, and gets a new id.
- Two of these containers would split the list, so it cannot be scaled out as it is.
- A host and a joiner can still find each other's address with a network tool. Only a relay
  changes that.
- Players behind one shared provider address count as one address, for the limits, a block and the
  "same home" rule.
- A provider that gives a player one address for HTTPS and another for UDP gets them refused. The
  staff page counts those refusals.

## Rejected alternatives

- **The site's own workers, with Redis.** Lobby calls and the site could hold each other up, and
  home addresses would be written to another service.
- **Django Admin for the live list.** The Admin runs in the `app` container, which does not hold it.
