import { buildEventCharts, CHART_KEYS, OVERLAY_KINDS } from './event-charts';
import { playbackPlayer, playbackSnapshot, roundPlayback } from '../testing/playback-fixtures';
import { highlight, timeline, timelineEvent } from '../testing/timeline-fixtures';

/** A Nuke detonation: Ace's `special` at tick 300 carrying `targets` and 500 points. */
const detonation = timelineEvent({
  tick: 300,
  event_type: 'special',
  points: 500,
  description: 'Ace nuke detonated',
  target_id: null,
  target_name: null,
  target_side: null,
  metadata: { targets: [] },
});
const nukeHighlight = highlight({
  kind: 'nuke_detonation',
  tick: 300,
  team: 'red',
  actor: 'Ace',
  target: null,
  points: 500,
  label: 'Ace detonated a nuke',
});

describe('buildEventCharts', () => {
  it('orders the charts Shots, Lives, Points, SP', () => {
    expect(CHART_KEYS).toEqual(['shots', 'lives', 'points', 'sp']);
  });

  it('starts every series at 0 s with the opening snapshot', () => {
    const charts = buildEventCharts(timeline(), roundPlayback());
    expect(charts.series.shots.get(201)).toEqual([{ sec: 0, value: 20 }]);
    expect(charts.series.lives.get(201)).toEqual([{ sec: 0, value: 10 }]);
    expect(charts.series.points.get(201)).toEqual([{ sec: 0, value: 0 }]);
    expect(charts.series.sp.get(201)).toEqual([{ sec: 0, value: 0 }]);
  });

  it('maps each snapshot to seconds (tick / 2) and reads score for Points', () => {
    const p = roundPlayback({
      players: [
        playbackPlayer(101, [
          playbackSnapshot(),
          playbackSnapshot({ tick: 120, score: 100, shots: 29, sp: 1 }),
          playbackSnapshot({ tick: 241, score: 80, shots: 29, lives: 14, sp: 1 }),
        ]),
      ],
    });
    const charts = buildEventCharts(timeline(), p);
    expect(charts.series.points.get(101)).toEqual([
      { sec: 0, value: 0 },
      { sec: 60, value: 100 },
      { sec: 120.5, value: 80 },
    ]);
    expect(charts.series.lives.get(101)).toEqual([
      { sec: 0, value: 15 },
      { sec: 120.5, value: 14 },
    ]);
  });

  it('drops a point whose value has not changed since the last one', () => {
    const p = roundPlayback({
      players: [
        playbackPlayer(101, [
          playbackSnapshot(),
          playbackSnapshot({ tick: 10, tags: 1 }),
          playbackSnapshot({ tick: 20, shots: 29 }),
        ]),
      ],
    });
    const charts = buildEventCharts(timeline(), p);
    expect(charts.series.shots.get(101)).toEqual([
      { sec: 0, value: 30 },
      { sec: 10, value: 29 },
    ]);
    expect(charts.series.sp.get(101)).toEqual([{ sec: 0, value: 0 }]);
  });

  it('gives a timeline player missing from playback an empty series, not a dropped one', () => {
    const p = roundPlayback({ players: [playbackPlayer(101)] });
    const charts = buildEventCharts(timeline(), p);
    for (const key of CHART_KEYS) {
      expect(charts.series[key].get(201)).toEqual([]);
    }
  });

  describe('overlays', () => {
    it('lists the four kinds in the registry, labelled and coloured by event token', () => {
      expect(OVERLAY_KINDS).toEqual([
        { kind: 'elimination', label: 'Eliminations', token: '--lf-ev-elimination' },
        { kind: 'special', label: 'Specials', token: '--lf-ev-special' },
        { kind: 'nuke', label: 'Nukes', token: '--lf-ev-nuke' },
        { kind: 'medicHit', label: 'Hits on a Medic', token: '--lf-ev-tag' },
      ]);
    });

    it('marks each Elimination with the eliminated player, but not a team Elimination', () => {
      const t = timeline({
        events: [
          timelineEvent(),
          timelineEvent({ tick: 240, event_type: 'elimination', target_name: 'Bolt' }),
          timelineEvent({ tick: 500, event_type: 'team_elimination', target_name: null }),
        ],
      });
      expect(buildEventCharts(t, roundPlayback()).overlays).toEqual([
        { sec: 120, kind: 'elimination', label: 'Bolt' },
      ]);
    });

    it('marks each Special with the acting player', () => {
      const t = timeline({
        events: [
          timelineEvent({
            tick: 90,
            event_type: 'special',
            actor_name: 'Cleo',
            description: 'Cleo activates rapid fire',
          }),
        ],
      });
      expect(buildEventCharts(t, roundPlayback()).overlays).toEqual([
        { sec: 45, kind: 'special', label: 'Cleo' },
      ]);
    });

    it('shows a detonation as a Nuke from its Highlight, never also as a Special', () => {
      const t = timeline({ events: [detonation], highlights: [nukeHighlight] });
      expect(buildEventCharts(t, roundPlayback()).overlays).toEqual([
        { sec: 150, kind: 'nuke', label: 'Ace' },
      ]);
    });

    it('keeps a Special at the same tick by another player', () => {
      const other = { ...detonation, actor_name: 'Cleo', points: 0, metadata: {} };
      const t = timeline({ events: [detonation, other], highlights: [nukeHighlight] });
      expect(buildEventCharts(t, roundPlayback()).overlays).toEqual([
        { sec: 150, kind: 'special', label: 'Cleo' },
        { sec: 150, kind: 'nuke', label: 'Ace' },
      ]);
    });

    it('leaves a detonation under Specials on a round with no stored Highlights (pre-RV-02)', () => {
      const t = timeline({ events: [detonation], highlights: [] });
      expect(buildEventCharts(t, roundPlayback()).overlays).toEqual([
        { sec: 150, kind: 'special', label: 'Ace' },
      ]);
    });

    it('marks the medic hits it is given, unlabelled', () => {
      const charts = buildEventCharts(timeline({ events: [] }), roundPlayback(), [
        timelineEvent({ tick: 10 }),
      ]);
      expect(charts.overlays).toEqual([{ sec: 5, kind: 'medicHit', label: '' }]);
    });

    it('orders the overlays by time', () => {
      const t = timeline({
        events: [
          timelineEvent({ tick: 400, event_type: 'elimination', target_name: 'Dax' }),
          timelineEvent({ tick: 90, event_type: 'special', actor_name: 'Cleo' }),
        ],
        highlights: [nukeHighlight],
      });
      expect(buildEventCharts(t, roundPlayback()).overlays.map((o) => o.sec)).toEqual([
        45, 150, 200,
      ]);
    });
  });
});
