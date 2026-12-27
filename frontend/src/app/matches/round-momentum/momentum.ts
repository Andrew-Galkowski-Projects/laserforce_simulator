// Which Side had the upper hand, moment by moment (HX-05): pure, no Angular and no Chart.js.
import { RoundPlayback, RoundTimeline, Side } from '../../api/rounds.models';
import { TICKS_PER_SECOND } from '../shared/clock';

/** Seconds between two points of the Momentum line. */
const STEP_SECONDS = 5;
/** How far a score is felt on either side of the moment it was made. */
const REACH_SECONDS = 60;

/** One moment. `lead` is above 0 with red on top and below 0 with blue. */
export interface MomentumPoint {
  sec: number;
  lead: number;
}

/** Both Sides' scores at one moment, eliminated players' included, elimination bonus not. */
export interface ScorePoint {
  sec: number;
  red: number;
  blue: number;
}

/** A Nuke that went off (`side` fired it) or an Elimination (`side` lost the player). */
export interface MomentumMark {
  sec: number;
  kind: 'nuke' | 'elimination';
  side: Side;
  name: string;
}

/** Points a Side gained (or, tagged, lost) at one moment. */
interface Gain {
  tick: number;
  side: Side;
  points: number;
}

/** Every change of every player's score. */
function gainsOf(timeline: RoundTimeline, playback: RoundPlayback): Gain[] {
  const sides = new Map(timeline.players.map((p) => [p.id, p.side]));
  const gains: Gain[] = [];
  for (const player of playback.players) {
    const side = sides.get(player.id);
    if (side === undefined) continue;
    let previous = 0;
    for (const { tick, score } of player.snapshots) {
      if (score !== previous) gains.push({ tick, side, points: score - previous });
      previous = score;
    }
  }
  return gains.sort((a, b) => a.tick - b.tick);
}

/**
 * The Bases a Side is awarded for wiping out the other are paid out after the last shot, up to
 * 11,000 points at once: they are part of the score but say nothing about the run of play.
 */
function awardsOf(timeline: RoundTimeline): Gain[] {
  return timeline.events
    .filter((e) => e.event_type === 'base_capture' && e.metadata['awarded'] === true)
    .map((e) => ({ tick: e.tick, side: e.actor_side, points: -e.points }));
}

/**
 * The **Momentum** line: at each moment, the points red scored around it less the points blue
 * did. A score counts in full at its own moment and fades to nothing a minute before and after.
 */
export function momentum(timeline: RoundTimeline, playback: RoundPlayback): MomentumPoint[] {
  const gains = [...gainsOf(timeline, playback), ...awardsOf(timeline)];
  const end = playback.duration_ticks / TICKS_PER_SECOND;
  const lead = (at: number): number => {
    let sum = 0;
    for (const { tick, side, points } of gains) {
      const weight = 1 - Math.abs(tick / TICKS_PER_SECOND - at) / REACH_SECONDS;
      if (weight > 0) sum += (side === 'red' ? points : -points) * weight;
    }
    return Math.round(sum);
  };
  const moments: number[] = [];
  for (let at = 0; at < end; at += STEP_SECONDS) moments.push(at);
  return [...moments, end].map((at) => ({ sec: at, lead: lead(at) }));
}

/** Both Sides' running scores, one point each time either changes. */
export function sideScores(timeline: RoundTimeline, playback: RoundPlayback): ScorePoint[] {
  const points: ScorePoint[] = [{ sec: 0, red: 0, blue: 0 }];
  for (const { tick, side, points: gained } of gainsOf(timeline, playback)) {
    const at = tick / TICKS_PER_SECOND;
    let last = points[points.length - 1];
    if (last.sec !== at) {
      last = { ...last, sec: at };
      points.push(last);
    }
    last[side] += gained;
  }
  return points;
}

/** The Nukes that went off and the players put out, in time order. */
export function momentumMarks(timeline: RoundTimeline): MomentumMark[] {
  const nukes = timeline.highlights.flatMap((h): MomentumMark[] =>
    h.kind === 'nuke_detonation' && h.tick !== null && h.team !== null
      ? [{ sec: h.tick / TICKS_PER_SECOND, kind: 'nuke', side: h.team, name: h.actor ?? '' }]
      : [],
  );
  const eliminations = timeline.events.flatMap((e): MomentumMark[] =>
    e.event_type === 'elimination' && e.target_side !== null
      ? [
          {
            sec: e.tick / TICKS_PER_SECOND,
            kind: 'elimination',
            side: e.target_side,
            name: e.target_name ?? '',
          },
        ]
      : [],
  );
  return [...nukes, ...eliminations].sort((a, b) => a.sec - b.sec);
}
