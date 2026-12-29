import { Component, DestroyRef, computed, inject, signal } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { MatAnchor } from '@angular/material/button';
import { ActivatedRoute, RouterLink } from '@angular/router';
import { EMPTY, catchError, combineLatest, switchMap } from 'rxjs';
import { ApiError } from '../../api/api-client';
import { CareerStatRow, CareerStats } from '../../api/players.models';
import { PlayersService } from '../../api/players.service';
import { AuthService } from '../../auth/auth.service';
import { apiMessage } from '../../shared/api-message';
import { GENERIC_ERROR_MESSAGE } from '../../shared/form-errors';
import { ChartTheme, LineChart, LineSeries } from '../../shared/line-chart';
import { readToken } from '../../shared/read-token';
import { BenchmarkFilter, benchmarkParams } from '../shared/benchmark-filter';
import { DASH, capitalise, fixed } from '../shared/benchmark-format';

/** The trend lines' labels, each its chart's name and y-axis title too. */
const POINTS_LABEL = 'Avg points (rolling 10)';
const MVP_LABEL = 'Avg MVP score (rolling 10)';
const ELO_LABEL = 'Elo';

/** Ticks to whole seconds plus "s" (the Django `div:2|floatformat:0` filter, TIME-01). */
const seconds = (ticks: number): string => `${fixed(ticks / 2, 0)}s`;

/** The five benchmark cells of a per-role row, as shown; all a dash when there is no benchmark. */
interface BenchmarkCells {
  mean: string;
  median: string;
  delta: string;
  percentile: string;
  n: string;
}

/** One chart of the career by round number. */
interface TrendChart {
  label: string;
  datasets: LineSeries[];
  /** Whether the y-axis starts at 0. */
  fromZero: boolean;
}

/** A per-role table row as shown: the Player value and the benchmark cells. */
interface StatCells {
  key: string;
  label: string;
  value: string;
  benchmark: BenchmarkCells;
}

/**
 * `/players/:id/stats`: a Player's career (ANG-06-8, `player_career_stats.html`): the totals,
 * one table per role against the role benchmarks, and the points, MVP score and Elo charts. The filters live in the
 * URL (`?threshold=&display=`) and reload the career when they change.
 */
@Component({
  selector: 'app-player-career',
  imports: [BenchmarkFilter, LineChart, MatAnchor, RouterLink],
  templateUrl: './player-career.html',
  styleUrl: '../shared/benchmark-page.scss',
  styles: `
    .bp-actions {
      display: flex;
      flex-wrap: wrap;
      gap: 0.5rem;
    }
  `,
})
export class PlayerCareer {
  private readonly auth = inject(AuthService);

  protected readonly career = signal<CareerStats | null>(null);
  protected readonly notFound = signal(false);
  protected readonly loadError = signal<string | null>(null);

  /** I4: this Player is the signed-in Account's Self-insert. */
  protected readonly isSelf = computed(() => {
    const selfId = this.auth.currentUser()?.self_insert?.id;
    return selfId !== undefined && this.career()?.player.id === selfId;
  });
  protected readonly capitalise = capitalise;

  protected readonly totals = computed(() => {
    const c = this.career()?.career;
    if (!c) return [];
    return [
      String(c.games),
      fixed(c.avg_points, 1),
      fixed(c.tag_ratio, 2),
      seconds(c.avg_survival_ticks),
      `${fixed(c.avg_accuracy_pct, 0)}%`,
      fixed(c.avg_sp_earned, 1),
    ];
  });

  protected readonly roles = computed(() => {
    const c = this.career();
    if (!c) return [];
    return c.per_role_with_benchmarks.map((r) => ({
      role: r.role,
      games: r.games,
      rows: r.stat_rows.map((s) => this.cells(s, c)),
    }));
  });

  /** The chart chrome from the tokens, read when the career loads (ADR-0045). */
  protected readonly theme = computed<ChartTheme>(() => {
    this.career();
    const muted = readToken('--lf-text-muted');
    return {
      text: muted,
      grid: readToken('--lf-border'),
      cap: muted,
      font: readToken('--lf-font-body'),
    };
  });

  /** The charts, top to bottom: points, MVP score and Elo (STAT-03). */
  protected readonly trends = computed<TrendChart[]>(() => {
    const c = this.career();
    if (!c) return [];
    const color = readToken('--lf-accent');
    const chart = (
      label: string,
      pairs: readonly [number, number][],
      { dashed, fromZero }: { dashed: boolean; fromZero: boolean },
    ): TrendChart => ({
      label,
      fromZero,
      datasets: [
        {
          label,
          color,
          dashed,
          pointRadius: 2,
          points: pairs.map(([round, value]) => ({ sec: round, value })),
        },
      ],
    });
    return [
      chart(POINTS_LABEL, c.trend, { dashed: true, fromZero: true }),
      chart(MVP_LABEL, c.mvp_trend, { dashed: true, fromZero: true }),
      chart(ELO_LABEL, c.elo_trend, { dashed: false, fromZero: false }),
    ];
  });

  /** The Elo now and at its highest, as whole numbers; null before the first Round. */
  protected readonly elo = computed(() => {
    const values = (this.career()?.elo_trend ?? []).map(([, elo]) => elo);
    const now = values.at(-1);
    return now === undefined ? null : { now: fixed(now, 0), best: fixed(Math.max(...values), 0) };
  });

  /** The last round number: the x-axis's end. */
  protected readonly lastRound = computed(() => this.career()?.trend.at(-1)?.[0] ?? 0);

  constructor() {
    const route = inject(ActivatedRoute);
    const players = inject(PlayersService);
    combineLatest([route.paramMap, route.queryParamMap])
      .pipe(
        switchMap(([params, query]) => {
          this.career.set(null);
          this.notFound.set(false);
          this.loadError.set(null);
          return players.career(Number(params.get('id')), benchmarkParams(query)).pipe(
            catchError((error: unknown) => {
              if (error instanceof ApiError && error.status === 404) this.notFound.set(true);
              else this.loadError.set(apiMessage(error, GENERIC_ERROR_MESSAGE));
              return EMPTY;
            }),
          );
        }),
        takeUntilDestroyed(inject(DestroyRef)),
      )
      .subscribe((loaded) => this.career.set(loaded));
  }

  /** One stat row, formatted as `player_career_stats.html` does. */
  private cells(stat: CareerStatRow, c: CareerStats): StatCells {
    const b = stat.benchmark;
    const dash: BenchmarkCells = {
      mean: DASH,
      median: DASH,
      delta: DASH,
      percentile: DASH,
      n: DASH,
    };
    if (!b) return { key: stat.key, label: stat.label, value: playerValue(stat), benchmark: dash };
    const accuracy = stat.key === 'avg_accuracy_pct';
    const benchmarkValue = (v: number | null): string =>
      v === null ? DASH : accuracy ? `${fixed(v, 0)}%` : fixed(v, 2);
    const delta = c.display === 'median' ? b.delta_median : b.delta_mean;
    let deltaCell: string;
    if (!b.qualified) deltaCell = `${DASH} (need ${c.min_rounds}+ rounds)`;
    else if (delta === null) deltaCell = DASH;
    else deltaCell = `(${delta >= 0 ? '+' : ''}${fixed(delta, 2)})`;
    return {
      key: stat.key,
      label: stat.label,
      value: playerValue(stat),
      benchmark: {
        mean: benchmarkValue(b.benchmark_mean),
        median: benchmarkValue(b.benchmark_median),
        delta: deltaCell,
        percentile: b.percentile === null ? '' : `p${b.percentile}`,
        n: `n = ${b.n}`,
      },
    };
  }
}

/** The Player value, by stat key (the Django template's `if` chain). */
function playerValue(stat: CareerStatRow): string {
  const v = stat.player_value;
  switch (stat.key) {
    case 'tag_ratio':
    case 'mvp':
      return fixed(v, 2);
    case 'avg_survival_ticks':
      return seconds(v);
    case 'avg_accuracy_pct':
      return `${fixed(v, 0)}%`;
    default:
      // avg_points, avg_sp_earned and every other stat: 1 decimal.
      return fixed(v, 1);
  }
}
