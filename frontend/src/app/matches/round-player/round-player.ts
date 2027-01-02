import { DatePipe, DecimalPipe } from '@angular/common';
import { Component, ElementRef, computed, inject, signal } from '@angular/core';
import { takeUntilDestroyed, toObservable, toSignal } from '@angular/core/rxjs-interop';
import { MatAnchor, MatButton } from '@angular/material/button';
import { MatCheckbox } from '@angular/material/checkbox';
import { ActivatedRoute, RouterLink } from '@angular/router';
import { EMPTY, catchError, forkJoin, map, switchMap } from 'rxjs';
import { GameRound, RoundHeatmap, ScoreboardRow, TimelineEvent } from '../../api/rounds.models';
import { RoundsService } from '../../api/rounds.service';
import { apiMessage } from '../../shared/api-message';
import { ChartTheme, DrawnOverlay, LineChart, LineSeries } from '../../shared/line-chart';
import { readToken, resolveColor } from '../../shared/read-token';
import { saveBlob } from '../../shared/save-blob';
import { ChartKey, OVERLAY_KINDS, buildEventCharts } from './event-charts';
import { filteredOccupancy } from '../round-heatmap/heatmap-filter';
import { ArenaHeat } from '../shared/arena-heat/arena-heat';
import { TICKS_PER_SECOND, tickClock } from '../shared/clock';
import { HIDDEN_BY_DEFAULT, eventGroupOf } from '../shared/event-groups';
import { RecordNotFound } from '../shared/record-not-found';
import { RoleIcon } from '../shared/role-icon-img';
import { roleLabel } from '../shared/role-label';
import { loadRouteRecord } from '../shared/route-record';
import { sideTag } from '../shared/side-tag';
import { OtherPlayer, medicHitsBy, otherPlayer, playerTimeline } from './player-timeline';

const DASH = '—';

const CHART_META: Record<ChartKey, { title: string; yMax?: number }> = {
  shots: { title: 'Shots over time' },
  lives: { title: 'Lives over time' },
  points: { title: 'Points over time' },
  sp: { title: 'SP over time', yMax: 99 },
};

interface Stat {
  label: string;
  value: string;
}

interface StatGroup {
  title: string;
  stats: Stat[];
}

/** One event as the list shows it. */
interface EventRow {
  event: TimelineEvent;
  other: OtherPlayer | null;
  /** What this player scored with it, signed; `''` for nothing, or when somebody else scored. */
  points: string;
}

const whole = new Intl.NumberFormat('en-US');

/** The stat line, grouped. `keys` are the charts the Round recorded: no lives chart, no lives. */
function statGroups(row: ScoreboardRow, keys: readonly ChartKey[]): StatGroup[] {
  const stat = (label: string, value: number | string): Stat => ({
    label,
    value: typeof value === 'number' ? whole.format(value) : value,
  });
  const landed = whole.format(row.missiles_landed);
  return [
    {
      title: 'Score',
      stats: [
        stat('Points', row.points_scored),
        stat('MVP', row.mvp.toFixed(2)),
        stat('Accuracy', `${row.accuracy}%`),
        stat(
          'Hit Diff',
          row.times_tagged > 0 ? (row.tags_made / row.times_tagged).toFixed(2) : DASH,
        ),
      ],
    },
    {
      title: 'Combat',
      stats: [
        stat('Tags made', row.tags_made),
        stat('Times tagged', row.times_tagged),
        stat('Follow-up shots', row.follow_up_shots),
        stat('Reaction shots', row.reaction_shots),
        stat('Medic hits', row.final_medic_hits),
        stat(
          'Missiles landed',
          row.starting_missiles > 0 ? `${landed}/${row.starting_missiles}` : landed,
        ),
        stat('Times missiled', row.times_missiled),
      ],
    },
    {
      title: 'Resources',
      stats: [
        stat('Lives left', keys.includes('lives') ? row.final_lives : DASH),
        stat('Shots left', keys.includes('shots') ? row.final_shots : DASH),
        stat('SP left', row.final_special),
        stat('Specials used', row.specials_used),
        stat('Resupplies given', row.resupplies_given),
        stat('Combo resupplies', row.combo_resupply_count),
      ],
    },
  ];
}

/**
 * `/rounds/:id/players/:playerId`: one player in one Round (HX-02). Their Round scoreboard row
 * as a stat line, their own Shots / Lives / Points / SP charts, where they moved, and the events
 * they were part of. Everything comes from the Round's existing endpoints; a player who is not
 * on the Round's scoreboard is "Player not found".
 */
@Component({
  selector: 'app-round-player',
  imports: [
    ArenaHeat,
    DatePipe,
    DecimalPipe,
    LineChart,
    MatAnchor,
    MatButton,
    MatCheckbox,
    RecordNotFound,
    RoleIcon,
    RouterLink,
  ],
  templateUrl: './round-player.html',
  styleUrl: './round-player.scss',
})
export class RoundPlayer {
  private readonly rounds = inject(RoundsService);
  private readonly host = inject<ElementRef<HTMLElement>>(ElementRef).nativeElement;

  protected readonly load = loadRouteRecord('Round', (id) =>
    forkJoin({
      round: this.rounds.get(id),
      timeline: this.rounds.timeline(id),
      playback: this.rounds.playback(id),
    }),
  );
  private readonly playerId = toSignal(
    inject(ActivatedRoute).paramMap.pipe(map((params) => Number(params.get('playerId')))),
    { requireSync: true },
  );

  protected readonly overlayKinds = OVERLAY_KINDS;
  protected readonly roleLabel = roleLabel;
  protected readonly sideTag = sideTag;
  protected readonly group = (e: TimelineEvent) => eventGroupOf(e.event_type);
  protected readonly clock = (ticks: number): string => tickClock(ticks, { pad: true });

  /** The player's scoreboard row; `null` when they did not play in this Round. */
  protected readonly row = computed<ScoreboardRow | null>(() => {
    const board = this.load.record()?.round.scoreboard;
    if (!board) return null;
    const id = this.playerId();
    return [...board.red.players, ...board.blue.players].find((p) => p.player_id === id) ?? null;
  });

  private readonly timeline = computed(() => {
    const rec = this.load.record();
    return rec ? playerTimeline(rec.timeline, this.playerId()) : null;
  });

  private readonly charts = computed(() => {
    const rec = this.load.record();
    const timeline = this.timeline();
    if (!rec || !timeline) return null;
    return buildEventCharts(timeline, rec.playback, medicHitsBy(rec.timeline, this.playerId()));
  });

  protected readonly stats = computed(() => {
    const row = this.row();
    return row ? statGroups(row, this.charts()?.keys ?? []) : [];
  });

  // ---- Charts -------------------------------------------------------------------------------

  protected readonly maxSec = computed(
    () => (this.load.record()?.playback.duration_ticks ?? 0) / TICKS_PER_SECOND,
  );

  /** The chart chrome from the tokens, read when the Round loads (ADR-0045). */
  protected readonly theme = computed<ChartTheme>(() => {
    this.load.record();
    const muted = this.color('--lf-text-muted');
    return {
      text: muted,
      grid: this.color('--lf-border'),
      cap: muted,
      font: readToken('--lf-font-body'),
    };
  });

  /**
   * The player's own marks drop their name, which the page already says: their Specials and Nukes
   * are bare lines and their Elimination reads "Out". Anyone else's keep the name.
   */
  protected readonly overlays = computed<DrawnOverlay[]>(() => {
    const own = this.row()?.name;
    const colors = new Map(OVERLAY_KINDS.map((k) => [k.kind, this.color(k.token)]));
    return (this.charts()?.overlays ?? []).map(({ sec, kind, label }) => ({
      sec,
      label: label !== own ? label : kind === 'elimination' ? 'Out' : '',
      color: colors.get(kind) ?? '',
    }));
  });

  protected readonly cards = computed(() => {
    const charts = this.charts();
    const row = this.row();
    if (!charts || !row) return [];
    const color = this.color(`--lf-side-${row.team_color}`);
    return charts.keys.map((key) => {
      const line: LineSeries = {
        label: row.name,
        color,
        points: charts.series[key].get(row.player_id) ?? [],
      };
      return { key, ...CHART_META[key], datasets: [line] };
    });
  });

  // ---- Movement -----------------------------------------------------------------------------

  protected readonly heatmap = signal<RoundHeatmap | null>(null);
  protected readonly heatmapError = signal<string | null>(null);
  protected readonly occupancy = computed(() => {
    const data = this.heatmap();
    return data
      ? filteredOccupancy(data, { playerId: this.playerId(), role: null, team: null })
      : {};
  });

  // ---- Events -------------------------------------------------------------------------------

  /** Movement starts hidden, as on the Event log. */
  protected readonly showMovement = signal(false);
  protected readonly events = computed<EventRow[]>(() => {
    const id = this.playerId();
    const all = this.timeline()?.events ?? [];
    return all
      .filter(
        (e) => this.showMovement() || !HIDDEN_BY_DEFAULT.includes(eventGroupOf(e.event_type).key),
      )
      .map((event) => ({
        event,
        other: otherPlayer(event, id),
        points:
          event.actor_id === id && event.points !== 0
            ? `${event.points > 0 ? '+' : ''}${whole.format(event.points)}`
            : '',
      }));
  });

  // ---- Export -------------------------------------------------------------------------------

  /** True while the player's PDF is being generated. */
  protected readonly exporting = signal(false);
  protected readonly exportError = signal<string | null>(null);

  /** Fetches the player's PDF (behind the JWT, so not a plain link) and saves it (HX-03). */
  protected exportPdf(roundId: number, playerId: number): void {
    if (this.exporting()) return;
    this.exporting.set(true);
    this.exportError.set(null);
    this.rounds.playerReport(roundId, playerId).subscribe({
      next: (file) => {
        this.exporting.set(false);
        saveBlob(file.blob, file.filename ?? `round-${roundId}-player-${playerId}.pdf`);
      },
      error: () => {
        this.exporting.set(false);
        this.exportError.set('Could not generate the PDF. Try again.');
      },
    });
  }

  constructor() {
    toObservable(this.row)
      .pipe(
        switchMap((row) => {
          this.heatmap.set(null);
          this.heatmapError.set(null);
          this.exportError.set(null);
          const round = this.load.record()?.round;
          if (!row || !round) return EMPTY;
          return this.rounds.heatmap(round.id).pipe(
            catchError((error: unknown) => {
              this.heatmapError.set(apiMessage(error, 'Could not load the heatmap.'));
              return EMPTY;
            }),
          );
        }),
        takeUntilDestroyed(),
      )
      .subscribe((data) => this.heatmap.set(data));
  }

  protected teamName(round: GameRound, row: ScoreboardRow): string {
    return row.team_color === 'red' ? round.team_red_name : round.team_blue_name;
  }

  /** A token as a concrete colour, for the canvas. */
  private color(token: string): string {
    return resolveColor(readToken(token), this.host);
  }
}
