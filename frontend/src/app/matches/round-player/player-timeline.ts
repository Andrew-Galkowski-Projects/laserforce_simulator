// One player's part of a Round's Event log (HX-02): pure, no Angular.
import { RoundTimeline, Side, TimelineEvent } from '../../api/rounds.models';

/** True when a team special or a Nuke lists the player among the players it changed. */
export function isAffected(e: TimelineEvent, playerId: number): boolean {
  const targets = e.metadata['targets'];
  return (
    Array.isArray(targets) && targets.some((t: { pid?: unknown } | null) => t?.pid === playerId)
  );
}

/**
 * `timeline` cut down to one player: the events they acted in, were the target of, or were
 * changed by (a Nuke or a team special names them only in its metadata), themselves as the only
 * player, and the `nuke_detonation` Highlights of those events. `summary` is left as it was.
 */
export function playerTimeline(timeline: RoundTimeline, playerId: number): RoundTimeline {
  const events = timeline.events.filter(
    (e) => e.actor_id === playerId || e.target_id === playerId || isAffected(e, playerId),
  );
  return {
    ...timeline,
    events,
    players: timeline.players.filter((p) => p.id === playerId),
    highlights: timeline.highlights.filter(
      (h) =>
        h.kind === 'nuke_detonation' &&
        events.some(
          (e) => e.event_type === 'special' && e.tick === h.tick && e.actor_name === h.actor,
        ),
    ),
  };
}

/** The hits the player landed on an enemy **Medic**: the Tags their "Medic hits" stat counts. */
export function medicHitsBy(timeline: RoundTimeline, playerId: number): TimelineEvent[] {
  const medics = new Set(timeline.players.filter((p) => p.role === 'medic').map((p) => p.id));
  return timeline.events.filter(
    (e) =>
      e.event_type === 'tag' &&
      e.actor_id === playerId &&
      e.target_id !== null &&
      e.target_side !== e.actor_side &&
      medics.has(e.target_id),
  );
}

/** The other player in an event, from `playerId`'s point of view. */
export interface OtherPlayer {
  id: number;
  name: string;
  side: Side | null;
}

/** Who the player acted on, or who acted on them; `null` when nobody else was named. */
export function otherPlayer(e: TimelineEvent, playerId: number): OtherPlayer | null {
  if (e.actor_id !== playerId) {
    return { id: e.actor_id, name: e.actor_name, side: e.actor_side };
  }
  if (e.target_id === null || e.target_id === playerId) return null;
  return { id: e.target_id, name: e.target_name ?? '', side: e.target_side };
}
