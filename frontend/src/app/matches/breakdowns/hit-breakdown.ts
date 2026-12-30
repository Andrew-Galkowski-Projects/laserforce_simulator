// Who a player hit and was hit by in one Round (HX-05): pure, no Angular.
import {
  PlaybackSnapshot,
  RoundPlayback,
  RoundTimeline,
  Side,
  TimelineEvent,
} from '../../api/rounds.models';

/** The order a team's players are listed in (ADR-0043: CMD / HVY / SCT / AMO / MED). */
const ROLE_ORDER = ['commander', 'heavy', 'scout', 'ammo', 'medic'];

/** A number of hits, and how many of them were **resets**: landed while the target was down. */
export interface HitCount {
  hits: number;
  resets: number;
}

/** The four ways two players can hit each other, from one player's point of view. */
export interface HitCounts {
  hit: HitCount;
  hitBy: HitCount;
  missiles: HitCount;
  missiledBy: HitCount;
}

/** One other player's line. */
export interface HitRow extends HitCounts {
  id: number;
  name: string;
  side: Side;
  role: string;
}

/** The other players of one team, in role order, and their sum. */
export interface HitGroup {
  rows: HitRow[];
  total: HitCounts;
}

export interface HitBreakdown {
  opponents: HitGroup;
  teammates: HitGroup;
}

/** The hits of the Event log, by what they were made with. `team_hit` is a Tag on a teammate. */
const HIT_TYPES: Partial<Record<TimelineEvent['event_type'], 'tag' | 'missile'>> = {
  tag: 'tag',
  team_hit: 'tag',
  missiled: 'missile',
};

const COUNT_KEYS = ['hit', 'hitBy', 'missiles', 'missiledBy'] as const;

function noHits(): HitCounts {
  return {
    hit: { hits: 0, resets: 0 },
    hitBy: { hits: 0, resets: 0 },
    missiles: { hits: 0, resets: 0 },
    missiledBy: { hits: 0, resets: 0 },
  };
}

function group(rows: HitRow[]): HitGroup {
  const order = (role: string): number => ROLE_ORDER.indexOf(role.toLowerCase());
  rows.sort((a, b) => order(a.role) - order(b.role) || a.name.localeCompare(b.name));
  const total = noHits();
  for (const row of rows) {
    for (const key of COUNT_KEYS) {
      total[key].hits += row[key].hits;
      total[key].resets += row[key].resets;
    }
  }
  return { rows, total };
}

/**
 * Tells resets apart. Call it with each hit in log order: true when the target had gone down less
 * than `respawnTicks` earlier, or an earlier hit of the same tick had just cost them a life (the
 * snapshots hold one state per tick, after all of its events).
 */
function resetCheck(playback: RoundPlayback): (e: TimelineEvent) => boolean {
  const snapshots = new Map(playback.players.map((p) => [p.id, p.snapshots]));
  const lastHit = new Map<number, { tick: number; lives: unknown; down: boolean }>();
  return (e) => {
    if (e.target_id === null) return false;
    const before = lastBefore(snapshots.get(e.target_id) ?? [], e.tick);
    const last = lastHit.get(e.target_id);
    const sameTick = last?.tick === e.tick ? last : undefined;
    const downed = sameTick?.down ?? false;
    const lives = e.metadata['target_lives'];
    const livesBefore = sameTick ? sameTick.lives : before?.lives;
    const tookLife =
      typeof lives === 'number' && typeof livesBefore === 'number' && lives < livesBefore;
    lastHit.set(e.target_id, { tick: e.tick, lives, down: downed || tookLife });
    const downedAt = before?.downed_at ?? null;
    return downed || (downedAt !== null && e.tick - downedAt < playback.respawn_ticks);
  };
}

function lastBefore(
  snapshots: readonly PlaybackSnapshot[],
  tick: number,
): PlaybackSnapshot | undefined {
  let found: PlaybackSnapshot | undefined;
  for (const snapshot of snapshots) {
    if (snapshot.tick >= tick) break;
    found = snapshot;
  }
  return found;
}

/**
 * Every other player of the Round with the Tags and missiles between them and `playerId`, split
 * into opponents and teammates. The opponents' totals are the scoreboard's Hit Diff pair.
 */
export function hitBreakdown(
  timeline: RoundTimeline,
  playback: RoundPlayback,
  playerId: number,
): HitBreakdown {
  const side = timeline.players.find((p) => p.id === playerId)?.side;
  const rows = new Map<number, HitRow>(
    timeline.players.filter((p) => p.id !== playerId).map((p) => [p.id, { ...p, ...noHits() }]),
  );
  const isReset = resetCheck(playback);
  for (const e of timeline.events) {
    const type = HIT_TYPES[e.event_type];
    if (type === undefined || e.target_id === null) continue;
    const reset = isReset(e);
    const made = e.actor_id === playerId;
    if (!made && e.target_id !== playerId) continue;
    const row = rows.get(made ? e.target_id : e.actor_id);
    if (!row) continue;
    const count =
      type === 'tag' ? (made ? row.hit : row.hitBy) : made ? row.missiles : row.missiledBy;
    count.hits++;
    if (reset) count.resets++;
  }
  const all = [...rows.values()];
  return {
    opponents: group(all.filter((r) => r.side !== side)),
    teammates: group(all.filter((r) => r.side === side)),
  };
}
