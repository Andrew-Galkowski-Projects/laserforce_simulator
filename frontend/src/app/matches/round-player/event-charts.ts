// The player page's chart data (ANG-06g, spec #350; HX-02): pure, no Angular and no Chart.js.
import {
  PlaybackSnapshot,
  RoundPlayback,
  RoundTimeline,
  TimelineEvent,
} from '../../api/rounds.models';
import { TICKS_PER_SECOND } from '../shared/clock';

/** One chart per key: Shots, Lives, Points and SP over time. */
export type ChartKey = 'shots' | 'lives' | 'points' | 'sp';

/** The cards' order. */
export const CHART_KEYS: readonly ChartKey[] = ['shots', 'lives', 'points', 'sp'];

/** One step of a player's line: the value from `sec` seconds until the next point. */
export interface ChartPoint {
  sec: number;
  value: number;
}

/** A **Chart overlay** kind. */
export type OverlayKind = 'elimination' | 'special' | 'nuke' | 'medicHit';

/** A Chart overlay kind's label and the `--lf-*` token its lines are drawn in. */
export interface OverlayKindDef {
  kind: OverlayKind;
  label: string;
  token: string;
}

/** The Chart overlay kinds, in the key's order. */
export const OVERLAY_KINDS: readonly OverlayKindDef[] = [
  { kind: 'elimination', label: 'Eliminations', token: '--lf-ev-elimination' },
  { kind: 'special', label: 'Specials', token: '--lf-ev-special' },
  { kind: 'nuke', label: 'Nukes', token: '--lf-ev-nuke' },
  { kind: 'medicHit', label: 'Hits on a Medic', token: '--lf-ev-tag' },
];

/** One **Chart overlay**: a labelled vertical line at `sec`. */
export interface ChartOverlay {
  sec: number;
  kind: OverlayKind;
  label: string;
}

/** Everything the charts draw. */
export interface EventCharts {
  /** The charts to show: all four, less Shots or Lives when the Round's log did not record it. */
  keys: ChartKey[];
  /** Per chart, each player's points by player id. */
  series: Record<ChartKey, Map<number, ChartPoint[]>>;
  /** Ascending by `sec`. */
  overlays: ChartOverlay[];
}

/** The snapshot field each chart plots. */
const SNAPSHOT_FIELD: Record<ChartKey, keyof PlaybackSnapshot> = {
  shots: 'shots',
  lives: 'lives',
  points: 'score',
  sp: 'sp',
};

/**
 * Builds the charts' series from the Playback snapshots: one point per snapshot whose value
 * changed, starting with the tick-0 opening one. A timeline player with no Playback entry gets
 * an empty series. The overlays come from the timeline (see `overlaysOf`) and `medicHits`, the
 * player's own (`medicHitsBy`).
 */
export function buildEventCharts(
  timeline: RoundTimeline,
  playback: RoundPlayback,
  medicHits: readonly TimelineEvent[] = [],
): EventCharts {
  const snapshots = new Map(playback.players.map((p) => [p.id, p.snapshots]));
  const series = Object.fromEntries(
    CHART_KEYS.map((key) => [
      key,
      new Map(timeline.players.map((p) => [p.id, stepSeries(snapshots.get(p.id) ?? [], key)])),
    ]),
  ) as Record<ChartKey, Map<number, ChartPoint[]>>;
  const keys = CHART_KEYS.filter((key) =>
    playback.players.every((p) => p.snapshots.every((s) => s[SNAPSHOT_FIELD[key]] !== null)),
  );
  return { keys, series, overlays: overlaysOf(timeline, medicHits) };
}

/**
 * The Chart overlays, by time:
 * - an Elimination, labelled with the eliminated player (a team Elimination is not one);
 * - a Nuke, from each `nuke_detonation` Highlight with a tick, labelled with the Commander;
 * - a Special, from each `special` event that is not one of those detonations (same tick and
 *   actor), labelled with the actor. The detonation rule stays on the server (`highlights.py`):
 *   on a round with no stored Highlights, a detonation stays a Special;
 * - each of `medicHits`, unlabelled: there can be many, and the key says what they are.
 */
function overlaysOf(timeline: RoundTimeline, medicHits: readonly TimelineEvent[]): ChartOverlay[] {
  const sec = (tick: number): number => tick / TICKS_PER_SECOND;
  const nukes: ChartOverlay[] = [];
  const detonations = new Set<string>();
  for (const h of timeline.highlights) {
    if (h.tick === null || h.kind !== 'nuke_detonation') continue;
    nukes.push({ sec: sec(h.tick), kind: 'nuke', label: h.actor ?? '' });
    detonations.add(`${h.tick}|${h.actor}`);
  }
  const marked: ChartOverlay[] = medicHits.map((e) => ({
    sec: sec(e.tick),
    kind: 'medicHit',
    label: '',
  }));
  for (const e of timeline.events) {
    if (e.event_type === 'elimination') {
      marked.push({ sec: sec(e.tick), kind: 'elimination', label: e.target_name ?? '' });
    } else if (e.event_type === 'special' && !detonations.has(`${e.tick}|${e.actor_name}`)) {
      marked.push({ sec: sec(e.tick), kind: 'special', label: e.actor_name });
    }
  }
  // A stable sort: at one tick, the events keep their log order and the Nukes come after.
  return [...marked, ...nukes].sort((a, b) => a.sec - b.sec);
}

function stepSeries(snapshots: readonly PlaybackSnapshot[], key: ChartKey): ChartPoint[] {
  const field = SNAPSHOT_FIELD[key];
  const points: ChartPoint[] = [];
  for (const snapshot of snapshots) {
    const value = snapshot[field] as number;
    if (points.at(-1)?.value !== value) {
      points.push({ sec: snapshot.tick / TICKS_PER_SECOND, value });
    }
  }
  return points;
}
