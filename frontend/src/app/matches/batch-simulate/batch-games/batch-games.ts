import { DecimalPipe } from '@angular/common';
import { Component, computed, input, linkedSignal, output, signal } from '@angular/core';
import { MatAnchor, MatButton } from '@angular/material/button';
import { MatFormField, MatLabel } from '@angular/material/form-field';
import { MatInput } from '@angular/material/input';
import { MatPaginator, PageEvent } from '@angular/material/paginator';
import { RouterLink } from '@angular/router';
import { BatchAggregate } from '../../../api/batch.models';

/** One game of the batch; `diff` is the Red Team's lead (negative when it lost). */
interface BatchGame {
  game: number;
  red: number;
  blue: number;
  diff: number;
  seed: string;
}

type SortKey = 'game' | 'red' | 'blue' | 'diff';

interface SortState {
  key: SortKey;
  dir: 'asc' | 'desc';
}

const PAGE_SIZE = 10;

const DEFAULT_SORT: SortState = { key: 'game', dir: 'asc' };

/** How far the nearer of the game's two scores is from `score`. */
const distance = (game: BatchGame, score: number): number =>
  Math.min(Math.abs(game.red - score), Math.abs(game.blue - score));

/**
 * Every game of a finished Batch run with its end score and RNG seed, sortable by either Team's
 * score or searched by one, ten to a page. A row's button asks the page to re-create that game.
 */
@Component({
  selector: 'app-batch-games',
  imports: [
    DecimalPipe,
    MatAnchor,
    MatButton,
    MatFormField,
    MatInput,
    MatLabel,
    MatPaginator,
    RouterLink,
  ],
  templateUrl: './batch-games.html',
  styleUrl: './batch-games.scss',
})
export class BatchGames {
  readonly aggregate = input.required<BatchAggregate>();
  readonly redName = input.required<string>();
  readonly blueName = input.required<string>();
  /** A save is running: every Re-create button is disabled. */
  readonly saving = input(false);
  /** The Rounds re-created so far, by game number. */
  readonly recreated = input<ReadonlyMap<number, number>>(new Map());
  /** The number of the game to re-create. */
  readonly recreate = output<number>();

  protected readonly pageSize = PAGE_SIZE;

  private readonly sort = signal<SortState>(DEFAULT_SORT);
  /** The score searched for; null sorts by the picked column instead. */
  private readonly target = signal<number | null>(null);

  protected readonly columns = computed<{ key: SortKey; label: string }[]>(() => [
    { key: 'game', label: 'Game' },
    { key: 'red', label: this.redName() },
    { key: 'blue', label: this.blueName() },
    { key: 'diff', label: 'Difference' },
  ]);

  private readonly games = computed<BatchGame[]>(() => {
    const { red_scores, blue_scores, game_seeds } = this.aggregate();
    return game_seeds.map(([seed], i) => ({
      game: i + 1,
      red: red_scores[i],
      blue: blue_scores[i],
      diff: red_scores[i] - blue_scores[i],
      seed,
    }));
  });

  private readonly ordered = computed<BatchGame[]>(() => {
    const target = this.target();
    if (target !== null) {
      return [...this.games()].sort((a, b) => distance(a, target) - distance(b, target));
    }
    const { key, dir } = this.sort();
    const sign = dir === 'asc' ? 1 : -1;
    return [...this.games()].sort((a, b) => (a[key] - b[key]) * sign);
  });

  protected readonly total = computed(() => this.games().length);
  /** Back to the first page whenever the order changes. */
  protected readonly pageIndex = linkedSignal({ source: this.ordered, computation: () => 0 });
  protected readonly rows = computed(() => {
    const start = this.pageIndex() * PAGE_SIZE;
    return this.ordered().slice(start, start + PAGE_SIZE);
  });

  /** Orders the games by closeness to the typed score; an empty box goes back to the sort. */
  protected find(box: HTMLInputElement): void {
    const score = box.valueAsNumber;
    this.target.set(Number.isNaN(score) ? null : score);
  }

  /** Sorts by a column (scores high first) and drops the score search. */
  protected toggleSort(key: SortKey, box: HTMLInputElement): void {
    const searching = this.target() !== null;
    box.value = '';
    this.target.set(null);
    this.sort.update((current) => {
      if (current.key === key && !searching) {
        return { key, dir: current.dir === 'asc' ? 'desc' : 'asc' };
      }
      return { key, dir: key === 'game' ? 'asc' : 'desc' };
    });
  }

  protected ariaSort(key: SortKey): 'ascending' | 'descending' | 'none' {
    const { key: current, dir } = this.sort();
    if (this.target() !== null || current !== key) return 'none';
    return dir === 'asc' ? 'ascending' : 'descending';
  }

  protected arrow(key: SortKey): string {
    return { none: '↕', ascending: '▲', descending: '▼' }[this.ariaSort(key)];
  }

  protected turnPage(event: PageEvent): void {
    this.pageIndex.set(event.pageIndex);
  }
}
