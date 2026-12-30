// The event charts' data (ANG-06g, spec #350): pure, no Angular and no Chart.js.
import { Role } from '../../api/players.models';
import {
  Highlight,
  HighlightKind,
  PlaybackSnapshot,
  RoundPlayback,
  RoundTimeline,
  Side,
} from '../../api/rounds.models';
import { TICKS_PER_SECOND } from '../shared/clock';
import { highlightLabel } from '../shared/highlight-label';

/** One chart per key: Shots, Lives, Points and SP over time. */
export type ChartKey = 'shots' | 'lives' | 'points' | 'sp';

/** The cards' order. */
export const CHART_KEYS: readonly ChartKey[] = ['shots', 'lives', 'points', 'sp'];

/** One step of a player's line: the value from `sec` seconds until the next point. */
export interface ChartPoint {
  sec: number;
  value: number;
}

/** A charted player, from `RoundTimeline.players`. */
export interface ChartPlayer {
  id: number;
  name: string;
  side: Side;
  role: Role;
}

/** A **Chart overlay** kind. */
export type OverlayKind = 'elimination' | 'special' | 'nuke' | 'highlight';

/** A Chart overlay kind's filter label and the `--lf-*` token its lines are drawn in. */
export interface OverlayKindDef {
  kind: OverlayKind;
  label: string;
  token: string;
  /** Unticked until asked for. */
  startsOff?: true;
}

/**
 * The Chart overlay kinds, in filter order. RES-05 (Medic hits) adds one entry here, plus the
 * events it marks in `overlaysOf`. Highlights start off: they mark the Nukes and the first
 * Elimination a second time. Their lines take each Highlight kind's own colour.
 */
export const OVERLAY_KINDS: readonly OverlayKindDef[] = [
  { kind: 'elimination', label: 'Eliminations', token: '--lf-ev-elimination' },
  { kind: 'special', label: 'Specials', token: '--lf-ev-special' },
  { kind: 'nuke', label: 'Nukes', token: '--lf-ev-nuke' },
  { kind: 'highlight', label: 'Highlights', token: '--lf-accent', startsOff: true },
];

/** One **Chart overlay**: a labelled vertical line at `sec`. */
export interface ChartOverlay {
  sec: number;
  kind: OverlayKind;
  label: string;
  /** On a `highlight` overlay: which kind, for its colour. */
  highlight?: HighlightKind;
}

/** Everything the charts draw. */
export interface EventCharts {
  /** The charts this Round has data for: all four, less Shots or Lives when the Round's log did not record it. */
  keys: ChartKey[];
  /** In `RoundTimeline.players` order. */
  players: ChartPlayer[];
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
 * an empty series. The overlays come from the timeline (see `overlaysOf`).
 */
export function buildEventCharts(timeline: RoundTimeline, playback: RoundPlayback): EventCharts {
  const players = timeline.players.map(({ id, name, side, role }) => ({
    id,
    name,
    side,
    role: role.toLowerCase() as Role,
  }));
  const snapshots = new Map(playback.players.map((p) => [p.id, p.snapshots]));
  const series = Object.fromEntries(
    CHART_KEYS.map((key) => [
      key,
      new Map(players.map((p) => [p.id, stepSeries(snapshots.get(p.id) ?? [], key)])),
    ]),
  ) as Record<ChartKey, Map<number, ChartPoint[]>>;
  const keys = CHART_KEYS.filter((key) =>
    playback.players.every((p) => p.snapshots.every((s) => s[SNAPSHOT_FIELD[key]] !== null)),
  );
  return { keys, players, series, overlays: overlaysOf(timeline) };
}

/**
 * The Chart overlays, by time:
 * - an Elimination, labelled with the eliminated player (a team Elimination is not one);
 * - a Nuke, from each `nuke_detonation` Highlight with a tick, labelled with the Commander;
 * - a Special, from each `special` event that is not one of those detonations (same tick and
 *   actor), labelled with the actor. The detonation rule stays on the server (`highlights.py`):
 *   on a round with no stored Highlights, a detonation stays a Special;
 * - every Highlight with a tick, labelled with its kind and its player, or its Side if it has none.
 */
function overlaysOf(timeline: RoundTimeline): ChartOverlay[] {
  const sec = (tick: number): number => tick / TICKS_PER_SECOND;
  const nukes: ChartOverlay[] = [];
  const highlights: ChartOverlay[] = [];
  const detonations = new Set<string>();
  for (const h of timeline.highlights) {
    if (h.tick === null) continue;
    highlights.push({
      sec: sec(h.tick),
      kind: 'highlight',
      label: highlightLine(h),
      highlight: h.kind,
    });
    if (h.kind !== 'nuke_detonation') continue;
    nukes.push({ sec: sec(h.tick), kind: 'nuke', label: h.actor ?? '' });
    detonations.add(`${h.tick}|${h.actor}`);
  }
  const marked: ChartOverlay[] = [];
  for (const e of timeline.events) {
    if (e.event_type === 'elimination') {
      marked.push({ sec: sec(e.tick), kind: 'elimination', label: e.target_name ?? '' });
    } else if (e.event_type === 'special' && !detonations.has(`${e.tick}|${e.actor_name}`)) {
      marked.push({ sec: sec(e.tick), kind: 'special', label: e.actor_name });
    }
  }
  // A stable sort: at one tick, the events keep their log order and the Nukes, then the
  // Highlights, come after.
  return [...marked, ...nukes, ...highlights].sort((a, b) => a.sec - b.sec);
}

/** A Highlight's line label: `Nuke: Ace`, `Scoring Burst: Red`. */
function highlightLine(h: Highlight): string {
  const who = h.actor ?? (h.team && (h.team === 'red' ? 'Red' : 'Blue'));
  return who ? `${highlightLabel(h)}: ${who}` : highlightLabel(h);
}

/** What the filter bar has ticked. */
export interface ChartFilters {
  sides: ReadonlySet<Side>;
  roles: ReadonlySet<Role>;
  players: ReadonlySet<number>;
  overlays: ReadonlySet<OverlayKind>;
  /** Draws the dashed Red / Blue totals. */
  sideTotals: boolean;
}

/** The Sides in filter order. */
export const SIDES: readonly Side[] = ['red', 'blue'];

/** The roles in filter order (ADR-0043: CMD / HVY / SCT / AMO / MED). */
export const CHART_ROLES: readonly Role[] = ['commander', 'heavy', 'scout', 'ammo', 'medic'];

/** Everything ticked but the overlays that start off and Side totals. */
export function defaultFilters(players: readonly ChartPlayer[]): ChartFilters {
  return {
    sides: new Set(SIDES),
    roles: new Set(CHART_ROLES),
    players: new Set(players.map((p) => p.id)),
    overlays: new Set(OVERLAY_KINDS.filter((k) => !k.startsOff).map((k) => k.kind)),
    sideTotals: false,
  };
}

/** The ids of the players whose Side, role and own box are all ticked, in player order. */
export function visiblePlayers(
  players: readonly ChartPlayer[],
  filters: ChartFilters,
): Set<number> {
  return new Set(
    players
      .filter(
        (p) => filters.sides.has(p.side) && filters.roles.has(p.role) && filters.players.has(p.id),
      )
      .map((p) => p.id),
  );
}

/** How a Side total combines its players: summed, or averaged (SP). */
export type TotalMode = 'sum' | 'avg';

/**
 * Each Side's total line over its visible players: at every time any of them changes, the sum
 * (`'sum'`) or the average (`'avg'`, for SP) of each one's latest value. A player counts from
 * their first point; a Side with no visible players has no points.
 */
export function sideTotals(
  players: readonly ChartPlayer[],
  series: ReadonlyMap<number, readonly ChartPoint[]>,
  visible: ReadonlySet<number>,
  mode: TotalMode,
): Record<Side, ChartPoint[]> {
  const total = (side: Side): ChartPoint[] => {
    const lines = players
      .filter((p) => p.side === side && visible.has(p.id))
      .map((p) => series.get(p.id) ?? []);
    const times = [...new Set(lines.flatMap((line) => line.map((pt) => pt.sec)))].sort(
      (a, b) => a - b,
    );
    return times.map((sec) => {
      const values = lines
        .map((line) => valueAt(line, sec))
        .filter((v): v is number => v !== undefined);
      const sum = values.reduce((a, b) => a + b, 0);
      return { sec, value: mode === 'sum' ? sum : sum / values.length };
    });
  };
  return { red: total('red'), blue: total('blue') };
}

/** A line's value at `sec` (its latest point at or before it), `undefined` before its first. */
function valueAt(line: readonly ChartPoint[], sec: number): number | undefined {
  let value: number | undefined;
  for (const pt of line) {
    if (pt.sec > sec) break;
    value = pt.value;
  }
  return value;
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
