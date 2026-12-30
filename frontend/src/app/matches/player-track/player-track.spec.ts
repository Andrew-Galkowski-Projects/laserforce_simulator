import { TestBed } from '@angular/core/testing';
import { Chart } from 'chart.js';
import { RoundPlayback } from '../../api/rounds.models';
import { stubCanvasContext } from '../testing/fake-canvas';
import { playbackPlayer, playbackSnapshot, roundPlayback } from '../testing/playback-fixtures';
import { scoreboardRow } from '../testing/scoreboard-fixtures';
import { timeline } from '../testing/timeline-fixtures';
import { PlayerTrack } from './player-track';

/** Ace scores 100 with a Tag at 0:10 and is down from then on. */
const PLAYBACK = roundPlayback({
  players: [
    playbackPlayer(101, [
      playbackSnapshot(),
      playbackSnapshot({ tick: 20, score: 100, tags: 1, shots: 29, downed_at: 20 }),
    ]),
  ],
});

describe('PlayerTrack', () => {
  let restoreCanvas: () => void;

  beforeEach(() => (restoreCanvas = stubCanvasContext()));
  afterEach(() => restoreCanvas());

  async function render(playback: RoundPlayback = PLAYBACK) {
    const fixture = TestBed.createComponent(PlayerTrack);
    fixture.componentRef.setInput('timeline', timeline({ events: [] }));
    fixture.componentRef.setInput('playback', playback);
    fixture.componentRef.setInput('row', scoreboardRow());
    await fixture.whenStable();
    return fixture;
  }

  it('draws score, shots, lives, SP and activity on one clock, each on its own scale', async () => {
    const { data, options } = (await render()).componentInstance.config();
    expect(data.datasets.map((d) => d.label)).toEqual([
      'Score',
      'Shots',
      'Lives',
      'SP',
      'Activity',
    ]);
    expect(new Set(data.datasets.map((d) => d.yAxisID)).size).toBe(5);
    const xs = data.datasets.map((d) => d.data.map((p) => (p as { x: number }).x));
    expect(xs.every((x) => x.join() === xs[0].join())).toBe(true);
    expect(options?.scales?.['x']).toMatchObject({ min: 0, max: 900 });
  });

  it('leaves out shots and lives the log did not record', async () => {
    const fixture = await render(
      roundPlayback({
        players: [playbackPlayer(101, [playbackSnapshot({ lives: null, shots: null })])],
      }),
    );
    const { data } = fixture.componentInstance.config();
    expect(data.datasets.map((d) => d.label)).toEqual(['Score', 'SP', 'Activity']);
  });

  it('says in the tooltip why the player was down', async () => {
    const { options } = (await render()).componentInstance.config();
    const footer = options?.plugins?.tooltip?.callbacks?.footer as unknown as (
      items: { parsed: { x: number } }[],
    ) => string[];
    expect(footer([{ parsed: { x: 12 } }])).toEqual(['Down after a hit']);
    expect(footer([{ parsed: { x: 30 } }])).toEqual([]);
  });

  it('names the canvas, and destroys the chart with the component', async () => {
    const fixture = await render();
    const canvas = (fixture.nativeElement as HTMLElement).querySelector('canvas');
    if (!canvas) throw new Error('no canvas');
    expect(canvas.getAttribute('aria-label')).toContain('Ace over time: 1200 points');
    expect(Chart.getChart(canvas)).toBeDefined();
    fixture.destroy();
    expect(Chart.getChart(canvas)).toBeUndefined();
  });
});
