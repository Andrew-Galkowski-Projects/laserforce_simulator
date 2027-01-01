// One player's Round as the Player track draws it (HX-05): pure, no Angular and no Chart.js.
import {
  PlaybackSnapshot,
  RoundPlayback,
  RoundTimeline,
  TimelineEvent,
} from '../../api/rounds.models';
import { isAffected, medicHitsBy } from '../round-player/player-timeline';
import { TICKS_PER_SECOND } from '../shared/clock';

/** The Activity band's step: shots fired in each 10 seconds. */
export const ACTIVITY_SECONDS = 10;
const ACTIVITY_TICKS = ACTIVITY_SECONDS * TICKS_PER_SECOND;

/** Everything drawn at one moment. Lives and shots are `null` when the log did not record them. */
export interface TrackPoint {
  sec: number;
  score: number;
  shots: number | null;
  lives: number | null;
  /** The charge held: up with Tags, down when a Special is used. */
  sp: number;
  /** Shots fired (Tags and misses) in the 10 seconds this moment falls in. */
  activity: number;
}

/** A stretch the player was down for, and what put them there. */
export interface Downtime {
  start: number;
  end: number;
  cause: 'hit' | 'resupply';
}

/** What a mark in the Events band stands for. */
export type MarkKind =
  'missileGiven' | 'missiled' | 'ownNuke' | 'nuked' | 'base' | 'medicHit' | 'out';

export interface TrackMark {
  sec: number;
  kind: MarkKind;
}

export interface PlayerTrackData {
  points: TrackPoint[];
  downtimes: Downtime[];
  marks: TrackMark[];
  /** False when the Round's log did not record lives and shots. */
  hasCounters: boolean;
  /** The Round's length in seconds. */
  maxSec: number;
}

const sec = (tick: number): number => tick / TICKS_PER_SECOND;

/**
 * The player's lines: a point at every tick one of their values changed and at every 10-second
 * step, so all the lines share their x values and one tooltip can read them together.
 */
function trackPoints(snapshots: readonly PlaybackSnapshot[], duration: number): TrackPoint[] {
  const ticks = new Set([0, duration, ...snapshots.map((s) => s.tick)]);
  for (let tick = 0; tick < duration; tick += ACTIVITY_TICKS) ticks.add(tick);

  /** The last snapshot at or before `tick`; asked in ascending order. */
  const reader = () => {
    let at = 0;
    return (tick: number): PlaybackSnapshot => {
      while (at + 1 < snapshots.length && snapshots[at + 1].tick <= tick) at++;
      return snapshots[at];
    };
  };
  const now = reader();
  const boundary = reader();
  const fired = (s: PlaybackSnapshot): number => s.tags + s.misses;
  const steps: number[] = [];
  let previous = 0;
  for (let end = ACTIVITY_TICKS; end < duration + ACTIVITY_TICKS; end += ACTIVITY_TICKS) {
    // A step holds the shots from its start up to, not including, the next one's start.
    const total = fired(boundary(end - 1));
    steps.push(total - previous);
    previous = total;
  }
  const lastStep = Math.max(0, steps.length - 1);
  return [...ticks]
    .sort((a, b) => a - b)
    .map((tick) => {
      const { score, shots, lives, sp } = now(tick);
      const step = Math.min(Math.floor(tick / ACTIVITY_TICKS), lastStep);
      return { sec: sec(tick), score, shots, lives, sp, activity: steps[step] ?? 0 };
    });
}

const RESUPPLIES: readonly TimelineEvent['event_type'][] = [
  'resupply_lives',
  'resupply_ammo',
  'combo_resupply',
];

/** Each time the player went down, until they were back, down again, out, or the Round ended. */
function downtimesOf(
  events: readonly TimelineEvent[],
  snapshots: readonly PlaybackSnapshot[],
  playerId: number,
  playback: RoundPlayback,
): Downtime[] {
  const resupplied = new Set(
    events
      .filter((e) => e.target_id === playerId && RESUPPLIES.includes(e.event_type))
      .map((e) => e.tick),
  );
  const out = snapshots.find((s) => s.eliminated)?.tick ?? Infinity;
  const starts = [...new Set(snapshots.map((s) => s.downed_at).filter((t) => t !== null))];
  return starts
    .map((start, i) => ({
      start: sec(start),
      end: sec(
        Math.min(
          start + playback.respawn_ticks,
          starts[i + 1] ?? Infinity,
          out,
          playback.duration_ticks,
        ),
      ),
      cause: resupplied.has(start) ? ('resupply' as const) : ('hit' as const),
    }))
    .filter((d) => d.end > d.start);
}

/** The player's missiles, Nukes, Bases, hits on a Medic and Elimination. */
function marksOf(timeline: RoundTimeline, playerId: number): TrackMark[] {
  const detonations = new Set(
    timeline.highlights
      .filter((h) => h.kind === 'nuke_detonation')
      .map((h) => `${h.tick}|${h.actor}`),
  );
  const medicHits = new Set(medicHitsBy(timeline, playerId));
  const kindOf = (e: TimelineEvent): MarkKind | null => {
    if (medicHits.has(e)) return 'medicHit';
    const acted = e.actor_id === playerId;
    const targeted = e.target_id === playerId;
    if (e.event_type === 'missiled') return acted ? 'missileGiven' : targeted ? 'missiled' : null;
    if (e.event_type === 'base_capture') return acted ? 'base' : null;
    if (e.event_type === 'elimination') return targeted ? 'out' : null;
    if (e.event_type !== 'special' || !detonations.has(`${e.tick}|${e.actor_name}`)) return null;
    return acted ? 'ownNuke' : isAffected(e, playerId) ? 'nuked' : null;
  };
  const marks: TrackMark[] = [];
  for (const e of timeline.events) {
    const kind = kindOf(e);
    if (kind !== null) marks.push({ sec: sec(e.tick), kind });
  }
  return marks;
}

/** Everything the Player track draws for one player; `null` when the Round has no such player. */
export function playerTrack(
  timeline: RoundTimeline,
  playback: RoundPlayback,
  playerId: number,
): PlayerTrackData | null {
  const snapshots = playback.players.find((p) => p.id === playerId)?.snapshots;
  if (!snapshots?.length) return null;
  return {
    points: trackPoints(snapshots, playback.duration_ticks),
    downtimes: downtimesOf(timeline.events, snapshots, playerId, playback),
    marks: marksOf(timeline, playerId),
    hasCounters: snapshots.every((s) => s.lives !== null && s.shots !== null),
    maxSec: sec(playback.duration_ticks),
  };
}
