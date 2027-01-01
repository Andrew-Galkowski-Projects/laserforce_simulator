import {
  Component,
  DestroyRef,
  ElementRef,
  afterNextRender,
  computed,
  effect,
  inject,
  input,
  viewChild,
} from '@angular/core';
import {
  Chart,
  ChartConfiguration,
  Filler,
  LineController,
  LineElement,
  LinearScale,
  Plugin,
  PointElement,
  ScaleOptions,
  Tooltip,
  TooltipItem,
} from 'chart.js';
import { RoundPlayback, RoundTimeline, ScoreboardRow } from '../../api/rounds.models';
import { readToken, resolveColor } from '../../shared/read-token';
import { TICKS_PER_SECOND, tickClock } from '../shared/clock';
import { ACTIVITY_SECONDS, MarkKind, TrackPoint, playerTrack } from './track-data';

// Only what this chart draws (ADR-0045); the shading and marks are inline plugins.
Chart.register(LineController, LineElement, PointElement, LinearScale, Filler, Tooltip);

/** The bands, top to bottom, under the Events band. */
type BandKey = Exclude<keyof TrackPoint, 'sec'>;

interface Band {
  key: BandKey;
  label: string;
  /** Its share of the height. */
  weight: number;
}

const BANDS: readonly Band[] = [
  { key: 'score', label: 'Score', weight: 3 },
  { key: 'shots', label: 'Shots', weight: 2 },
  { key: 'lives', label: 'Lives', weight: 2 },
  { key: 'sp', label: 'SP', weight: 2 },
  { key: 'activity', label: 'Activity', weight: 2 },
];

/** Each mark's glyph, its name in the key, and the token it is drawn in. */
const MARKS: readonly { kind: MarkKind; glyph: string; label: string; token: string }[] = [
  { kind: 'missileGiven', glyph: '▲', label: 'Missile given', token: '--lf-ev-resupply' },
  { kind: 'missiled', glyph: '▼', label: 'Missiled', token: '--lf-ev-missile' },
  { kind: 'ownNuke', glyph: '☢', label: 'Own nuke', token: '--lf-ev-nuke' },
  { kind: 'nuked', glyph: '✹', label: 'Nuked', token: '--lf-ev-locking' },
  { kind: 'base', glyph: '◆', label: 'Base', token: '--lf-ev-special' },
  { kind: 'medicHit', glyph: '✚', label: 'Hit on a Medic', token: '--lf-ev-tag' },
  { kind: 'out', glyph: '✕', label: 'Out', token: '--lf-ev-elimination' },
];

const clock = (sec: number): string => tickClock(sec * TICKS_PER_SECOND);

/**
 * `app-player-track`: one player's Round on one shared clock (HX-05): their score, shots, lives,
 * SP and activity in stacked bands, the times they were down shaded behind all of them, and their
 * missiles, Nukes, Bases and Elimination marked along the top.
 */
@Component({
  selector: 'app-player-track',
  template: `
    <ul class="pt-key" aria-label="Key">
      <li><span class="pt-swatch pt-swatch--hit"></span>Down after a hit</li>
      <li><span class="pt-swatch pt-swatch--resupply"></span>Down for a resupply</li>
      @for (m of marks; track m.kind) {
        <li>
          <span aria-hidden="true" [style.color]="'var(' + m.token + ')'">{{ m.glyph }}</span
          >{{ m.label }}
        </li>
      }
    </ul>
    <div class="pt-chart" [class.pt-chart--short]="!track()?.hasCounters">
      <canvas #canvas role="img" [attr.aria-label]="summary()"></canvas>
    </div>
    <p class="pt-note">Activity is the shots fired in each {{ step }} seconds.</p>
  `,
  styleUrl: './player-track.scss',
})
export class PlayerTrack {
  readonly timeline = input.required<RoundTimeline>();
  readonly playback = input.required<RoundPlayback>();
  readonly row = input.required<ScoreboardRow>();

  private readonly host = inject<ElementRef<HTMLElement>>(ElementRef).nativeElement;
  private readonly canvas = viewChild.required<ElementRef<HTMLCanvasElement>>('canvas');
  private chart: Chart<'line'> | null = null;

  protected readonly marks = MARKS;
  protected readonly step = ACTIVITY_SECONDS;

  protected readonly track = computed(() =>
    playerTrack(this.timeline(), this.playback(), this.row().player_id),
  );
  protected readonly summary = computed(() => {
    const row = this.row();
    return `${row.name} over time: ${row.points_scored} points, ${row.final_lives} lives and ${row.final_shots} shots at the end`;
  });

  private readonly bands = computed(() =>
    BANDS.filter(
      (b) => this.track()?.hasCounters !== false || (b.key !== 'shots' && b.key !== 'lives'),
    ),
  );

  /** The tokens as concrete colours, for the canvas (ADR-0045). */
  private readonly palette = computed(() => {
    const color = (css: string): string => resolveColor(css, this.host);
    const token = (name: string): string => color(readToken(name));
    const soft = (name: string, percent: number): string =>
      color(`color-mix(in srgb, ${readToken(name)} ${percent}%, transparent)`);
    const side = `--lf-side-${this.row().team_color}`;
    return {
      line: token(side),
      fill: soft(side, 25),
      text: token('--lf-text-muted'),
      strong: token('--lf-text'),
      grid: token('--lf-border'),
      font: readToken('--lf-font-body'),
      hit: soft('--lf-text-muted', 22),
      resupply: soft('--lf-ev-resupply', 24),
      marks: new Map(MARKS.map((m) => [m.kind, token(m.token)])),
    };
  });

  /** The times down, shaded behind every band. */
  private readonly downtimePlugin: Plugin<'line'> = {
    id: 'lfDowntime',
    beforeDatasetsDraw: ({ ctx, chartArea, scales }) => {
      const palette = this.palette();
      ctx.save();
      for (const down of this.track()?.downtimes ?? []) {
        const from = scales['x'].getPixelForValue(down.start);
        const to = scales['x'].getPixelForValue(down.end);
        ctx.fillStyle = palette[down.cause];
        // A hairline between two in a row, so each can be counted.
        ctx.fillRect(from, chartArea.top, Math.max(1, to - from - 1), chartArea.height);
      }
      ctx.restore();
    },
  };

  /** The marks: a glyph in the Events band over a dashed line through the others. */
  private readonly markPlugin: Plugin<'line'> = {
    id: 'lfMarks',
    afterDatasetsDraw: ({ ctx, chartArea, scales }) => {
      const palette = this.palette();
      const y = (scales['events'].top + scales['events'].bottom) / 2;
      ctx.save();
      ctx.font = `14px ${palette.font}`;
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      for (const mark of this.track()?.marks ?? []) {
        const x = scales['x'].getPixelForValue(mark.sec);
        ctx.strokeStyle = ctx.fillStyle = palette.marks.get(mark.kind) ?? palette.text;
        ctx.setLineDash([3, 3]);
        ctx.beginPath();
        ctx.moveTo(x, y + 9);
        ctx.lineTo(x, chartArea.bottom);
        ctx.stroke();
        ctx.fillText(MARKS.find((m) => m.kind === mark.kind)?.glyph ?? '', x, y);
      }
      ctx.restore();
    },
  };

  /** A line at the moment the tooltip reads. */
  private readonly crosshairPlugin: Plugin<'line'> = {
    id: 'lfCrosshair',
    afterDatasetsDraw: (chart) => {
      const x = chart.tooltip?.getActiveElements()[0]?.element.x;
      if (x === undefined) return;
      const { ctx, chartArea } = chart;
      ctx.save();
      ctx.strokeStyle = this.palette().text;
      ctx.beginPath();
      ctx.moveTo(x, chartArea.top);
      ctx.lineTo(x, chartArea.bottom);
      ctx.stroke();
      ctx.restore();
    },
  };

  /** The whole Chart.js config, built from the inputs (read by specs: jsdom has no canvas). */
  readonly config = computed<ChartConfiguration<'line'>>(() => {
    const { line, fill, text, strong, grid, font: family } = this.palette();
    const track = this.track();
    const points = track?.points ?? [];
    const maxSec = track?.maxSec ?? 0;
    const font = { family, size: 11 };
    const bands = this.bands();
    const axis = (label: string, weight: number): object => ({
      type: 'linear',
      axis: 'y',
      position: 'left',
      stack: 'bands',
      stackWeight: weight,
      title: { display: true, text: label, color: strong, font },
      grid: { color: grid },
      border: { color: grid },
    });
    /** One band's scale: 0 and the highest value are labelled, with room above for the label. */
    const band = ({ key, label, weight }: Band): ScaleOptions<'linear'> => {
      const values = points.map((p) => p[key] ?? 0);
      const top = Math.max(1, ...values);
      return {
        ...axis(label, weight),
        min: Math.min(0, ...values),
        max: top * 1.25,
        ticks: { color: text, font },
        afterBuildTicks: (scale: { ticks: { value: number }[] }) => {
          scale.ticks = [{ value: 0 }, { value: top }];
        },
      } as unknown as ScaleOptions<'linear'>;
    };
    return {
      type: 'line',
      data: {
        datasets: bands.map(({ key, label }) => ({
          label,
          yAxisID: key,
          data: points.map((p) => ({ x: p.sec, y: p[key] ?? 0 })),
          borderColor: line,
          backgroundColor: fill,
          borderWidth: key === 'activity' ? 1 : 2,
          pointRadius: 0,
          pointHoverBackgroundColor: line,
          stepped: 'before' as const,
          fill: key === 'activity' ? 'origin' : false,
        })),
      },
      options: {
        animation: false,
        maintainAspectRatio: false,
        // Every line has the same x values, so one index is one moment.
        interaction: { mode: 'index', intersect: false },
        scales: {
          x: {
            type: 'linear',
            min: 0,
            max: maxSec,
            ticks: { color: text, font, stepSize: 60, callback: (v) => clock(Number(v)) },
            grid: { display: false },
          },
          // Chart.js stacks the scales from the bottom up.
          ...Object.fromEntries([...bands].reverse().map((b) => [b.key, band(b)])),
          events: {
            ...axis('Events', 1),
            min: 0,
            max: 1,
            ticks: { display: false },
            grid: { display: false },
          } as unknown as ScaleOptions<'linear'>,
        },
        plugins: {
          legend: { display: false },
          tooltip: {
            titleFont: { family },
            bodyFont: { family },
            footerFont: { family },
            displayColors: false,
            callbacks: {
              title: (items: TooltipItem<'line'>[]) => clock(items[0]?.parsed.x ?? 0),
              footer: (items: TooltipItem<'line'>[]) => this.stateAt(items[0]?.parsed.x ?? 0),
            },
          },
        },
      },
      plugins: [this.downtimePlugin, this.markPlugin, this.crosshairPlugin],
    };
  });

  constructor() {
    afterNextRender(() => {
      const canvas = this.canvas().nativeElement;
      if (!canvas.getContext('2d')) return;
      this.chart = new Chart(canvas, this.config());
    });
    effect(() => {
      const config = this.config();
      if (!this.chart) return;
      this.chart.data = config.data;
      this.chart.options = config.options ?? {};
      this.chart.update('none');
    });
    inject(DestroyRef).onDestroy(() => {
      this.chart?.destroy();
      this.chart = null;
    });
  }

  /** The tooltip's last lines: whether the player was down, and what happened then. */
  private stateAt(sec: number): string[] {
    const track = this.track();
    if (!track) return [];
    const down = track.downtimes.find((d) => d.start <= sec && sec < d.end);
    const lines = track.marks
      .filter((m) => m.sec === sec)
      .map((m) => MARKS.find((def) => def.kind === m.kind)?.label ?? '');
    if (down) lines.push(down.cause === 'hit' ? 'Down after a hit' : 'Down for a resupply');
    return lines;
  }
}
