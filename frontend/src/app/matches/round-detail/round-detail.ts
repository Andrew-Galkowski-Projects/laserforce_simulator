import { DatePipe, DecimalPipe } from '@angular/common';
import { Component, DestroyRef, computed, inject, signal } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { MatAnchor, MatButton } from '@angular/material/button';
import { MatDialog } from '@angular/material/dialog';
import { RouterLink } from '@angular/router';
import { forkJoin } from 'rxjs';
import { GameRound, ScoreboardRow, ScoreboardSide, Side } from '../../api/rounds.models';
import { RoundsService } from '../../api/rounds.service';
import { AuthService } from '../../auth/auth.service';
import { apiMessage } from '../../shared/api-message';
import { saveBlob } from '../../shared/save-blob';
import { HitDialog, HitDialogData, RoundLog } from '../breakdowns/hit-dialog';
import { MvpDialog } from '../breakdowns/mvp-dialog';
import { PlayerTrack } from '../player-track/player-track';
import { TICKS_PER_SECOND, tickClock } from '../shared/clock';
import { highlightLabel } from '../shared/highlight-label';
import { RecordNotFound } from '../shared/record-not-found';
import { roleLabel } from '../shared/role-label';
import { endedPlayback } from '../shared/round-end';
import { playedInLink } from '../shared/played-in-link';
import { loadRouteRecord } from '../shared/route-record';
import { RoundTabs } from '../shared/round-tabs/round-tabs';
import { sideTag } from '../shared/side-tag';

type SortDir = 'asc' | 'desc';

interface SortState {
  key: string;
  dir: SortDir;
}

interface Column {
  key: string;
  label: string;
  /** Numeric columns are centred, tabular, and sort descending first. */
  num: boolean;
  value: (row: ScoreboardRow) => number | string;
}

/**
 * The tick past a 0-1800 round: `was_eliminated_at` / `eliminated_at` at or above it mean nobody
 * was eliminated (the server's TIME-01 survived sentinel). Survivors sort last on Elim with it.
 */
const SURVIVED_TICK = 1801;

/** SP spent (specials used x cost) and earned (spent plus the special left at the end). */
function specialSpent(row: ScoreboardRow): number {
  return row.specials_used * row.special_cost;
}

/** Tags made per time tagged; a player never tagged sorts above everyone. */
function hitDiff(row: ScoreboardRow): number {
  return row.times_tagged > 0 ? row.tags_made / row.times_tagged : Number.POSITIVE_INFINITY;
}

const COLUMNS: Column[] = [
  { key: 'callsign', label: 'Callsign', num: false, value: (r) => r.name },
  { key: 'pos', label: 'Pos', num: false, value: (r) => roleLabel(r.role) },
  { key: 'score', label: 'Score', num: true, value: (r) => r.points_scored },
  { key: 'mvp', label: 'MVP', num: true, value: (r) => r.mvp },
  { key: 'hitDiff', label: 'Hit Diff', num: true, value: hitDiff },
  { key: 'acc', label: 'Acc %', num: true, value: (r) => r.accuracy },
  { key: 'medic', label: 'Medic Hits', num: true, value: (r) => r.final_medic_hits },
  { key: 'lives', label: 'Lives', num: true, value: (r) => r.final_lives },
  { key: 'shots', label: 'Shots', num: true, value: (r) => r.final_shots },
  { key: 'msls', label: 'Msls', num: true, value: (r) => r.missiles_landed },
  { key: 'msld', label: 'Msld', num: true, value: (r) => r.times_missiled },
  { key: 'shotTeam', label: 'Shot Team', num: true, value: (r) => r.team_hits },
  { key: 'sp', label: 'SP', num: true, value: specialSpent },
  {
    key: 'elim',
    label: 'Elim',
    num: true,
    value: (r) => (r.is_eliminated ? (r.was_eliminated_at ?? 0) : SURVIVED_TICK),
  },
];

/** A Highlight's replay starts this many seconds before it, to show what led up to it. */
const REPLAY_LEAD_SECONDS = 5;

const DEFAULT_SORT: SortState = { key: 'score', dir: 'desc' };

/** `m:ss` for a tick count. */
const clock = (ticks: number): string => tickClock(ticks);

const columnFor = (key: string): Column | undefined => COLUMNS.find((c) => c.key === key);

function sortRows(rows: readonly ScoreboardRow[], state: SortState): ScoreboardRow[] {
  const col = columnFor(state.key) ?? columnFor(DEFAULT_SORT.key);
  if (!col) return [...rows];
  const sign = state.dir === 'asc' ? 1 : -1;
  return [...rows].sort((a, b) => {
    const va = col.value(a);
    const vb = col.value(b);
    const cmp =
      typeof va === 'number' && typeof vb === 'number'
        ? va === vb
          ? 0
          : va < vb
            ? -1
            : 1
        : String(va).localeCompare(String(vb));
    return cmp * sign;
  });
}

/**
 * `/rounds/:id`: the Round detail in ADR-0043 layout B. A page head, one strip per Side (base
 * score, muted elim bonus, badges, players and survivors) and one sortable **Round scoreboard**
 * table per Side, from the API's `scoreboard`. Export PDF downloads the Round report.
 *
 * HX-05, after LFstats: a row's arrow opens the player's Round over time under it, its MVP and
 * Hit Diff open their breakdowns, and the Highlights link into Playback. The charts and the hits
 * need the Event log, which is large, so it loads the first time one of them is opened.
 */
@Component({
  selector: 'app-round-detail',
  imports: [
    DatePipe,
    DecimalPipe,
    MatAnchor,
    MatButton,
    PlayerTrack,
    RecordNotFound,
    RoundTabs,
    RouterLink,
  ],
  templateUrl: './round-detail.html',
  styleUrl: './round-detail.scss',
})
export class RoundDetail {
  private readonly rounds = inject(RoundsService);
  private readonly auth = inject(AuthService);
  private readonly dialog = inject(MatDialog);
  private readonly destroyRef = inject(DestroyRef);

  protected readonly load = loadRouteRecord('Round', (id) => this.rounds.get(id));
  protected readonly sides: Side[] = ['red', 'blue'];
  protected readonly columns = COLUMNS;
  protected readonly clock = clock;
  protected readonly roleLabel = roleLabel;
  protected readonly sideTag = sideTag;
  protected readonly playedInLink = playedInLink;
  protected readonly specialSpent = specialSpent;

  /** The signed-in Account's Self-insert Player id, for the "You" badge. */
  protected readonly selfId = computed(() => this.auth.currentUser()?.self_insert?.id ?? null);

  private readonly sort = signal<Record<Side, SortState>>({
    red: DEFAULT_SORT,
    blue: DEFAULT_SORT,
  });

  /** The highest MVP score across both Sides' rows (every tied player gets the star). */
  protected readonly topMvp = computed(() => {
    const board = this.load.record()?.scoreboard;
    if (!board) return null;
    const all = [...board.red.players, ...board.blue.players];
    return all.length ? Math.max(...all.map((r) => r.mvp)) : null;
  });

  // ---- The Event log, for the player charts and the hit breakdown --------------------------

  /** The log and the Round it belongs to; `log` is null while they are not this Round's. */
  private readonly loadedLog = signal<{ round: number; log: RoundLog } | null>(null);
  private readonly failedLog = signal<{ round: number; message: string } | null>(null);
  /** The Round whose log is on its way. */
  private loadingLog: number | null = null;

  protected readonly log = computed<RoundLog | null>(() => {
    const loaded = this.loadedLog();
    return loaded && loaded.round === this.load.record()?.id ? loaded.log : null;
  });
  protected readonly logError = computed<string | null>(() => {
    const failed = this.failedLog();
    return failed && failed.round === this.load.record()?.id ? failed.message : null;
  });

  /** Fetches the Round's log unless it is here or on its way; after a failure, tries again. */
  private needLog({ id: round, eliminated_at }: GameRound): void {
    if (this.loadingLog === round || this.loadedLog()?.round === round) return;
    this.loadingLog = round;
    this.failedLog.set(null);
    forkJoin({ timeline: this.rounds.timeline(round), playback: this.rounds.playback(round) })
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: (log) => {
          // The page may have moved on to another Round meanwhile.
          if (this.loadingLog !== round) return;
          this.loadingLog = null;
          const playback = endedPlayback({ eliminated_at }, log.playback);
          this.loadedLog.set({ round, log: { ...log, playback } });
        },
        error: (error: unknown) => {
          if (this.loadingLog !== round) return;
          this.loadingLog = null;
          const message = apiMessage(error, 'Could not load the event log.');
          this.failedLog.set({ round, message });
        },
      });
  }

  /** The open rows, as `<round>:<player>`. */
  private readonly openRows = signal<ReadonlySet<string>>(new Set());

  protected isOpen(round: GameRound, row: ScoreboardRow): boolean {
    return this.openRows().has(`${round.id}:${row.player_id}`);
  }

  protected hasOpenRow(round: GameRound, side: Side): boolean {
    return round.scoreboard[side].players.some((p) => this.isOpen(round, p));
  }

  protected toggleRow(round: GameRound, row: ScoreboardRow): void {
    const key = `${round.id}:${row.player_id}`;
    const open = new Set(this.openRows());
    if (!open.delete(key)) {
      open.add(key);
      this.needLog(round);
    }
    this.openRows.set(open);
  }

  protected openMvp(row: ScoreboardRow): void {
    this.dialog.open<MvpDialog, ScoreboardRow>(MvpDialog, { data: row, width: '26rem' });
  }

  protected openHits(round: GameRound, row: ScoreboardRow): void {
    this.needLog(round);
    this.dialog.open<HitDialog, HitDialogData>(HitDialog, {
      data: { row, log: this.log, error: this.logError },
      width: '38rem',
      maxWidth: '95vw',
    });
  }

  // ---- Highlights --------------------------------------------------------------------------

  /**
   * All but the Medic resets, which would bury the rest here (the Event log lists them). Opening
   * the log can make the Round store its Highlights, so the log's come first.
   */
  protected readonly highlights = computed(() =>
    (this.log()?.timeline.highlights ?? this.load.record()?.highlights ?? []).filter(
      (h) => h.kind !== 'medic_reset',
    ),
  );
  protected readonly highlightLabel = highlightLabel;

  /** Where Playback starts for a Highlight, in seconds. */
  protected replayFrom(tick: number): number {
    return Math.max(0, Math.floor(tick / TICKS_PER_SECOND) - REPLAY_LEAD_SECONDS);
  }

  /** True while the report PDF is being generated. */
  protected readonly exporting = signal(false);
  protected readonly exportError = signal<string | null>(null);

  protected board(round: GameRound, side: Side): ScoreboardSide {
    return round.scoreboard[side];
  }

  protected rows(round: GameRound, side: Side): ScoreboardRow[] {
    return sortRows(round.scoreboard[side].players, this.sort()[side]);
  }

  protected teamName(round: GameRound, side: Side): string {
    return side === 'red' ? round.team_red_name : round.team_blue_name;
  }

  protected points(round: GameRound, side: Side): number {
    return side === 'red' ? round.red_points : round.blue_points;
  }

  /** "Win" / "Loss", or "Tie" for both Sides when there is no winner. */
  protected outcome(round: GameRound, side: Side): 'Win' | 'Loss' | 'Tie' {
    if (round.winner === null) return 'Tie';
    const teamId = side === 'red' ? round.team_red : round.team_blue;
    return round.winner === teamId ? 'Win' : 'Loss';
  }

  protected eliminatedAt(round: GameRound): string | null {
    const ticks = round.eliminated_at;
    return ticks > 0 && ticks < SURVIVED_TICK ? clock(ticks) : null;
  }

  /** Rows that started with missiles read `landed/starting` in the Msls column. */
  protected carriesMissiles(row: ScoreboardRow): boolean {
    return row.starting_missiles > 0;
  }

  protected toggleSort(side: Side, col: Column): void {
    this.sort.update((all) => {
      const cur = all[side];
      const dir: SortDir =
        cur.key === col.key ? (cur.dir === 'asc' ? 'desc' : 'asc') : col.num ? 'desc' : 'asc';
      return { ...all, [side]: { key: col.key, dir } };
    });
  }

  protected ariaSort(side: Side, key: string): 'ascending' | 'descending' | 'none' {
    const s = this.sort()[side];
    if (s.key !== key) return 'none';
    return s.dir === 'asc' ? 'ascending' : 'descending';
  }

  protected arrow(side: Side, key: string): string {
    const s = this.sort()[side];
    if (s.key !== key) return '↕';
    return s.dir === 'asc' ? '▲' : '▼';
  }

  /** Fetches the Round report (behind the JWT, so not a plain link) and saves it. */
  protected exportPdf(id: number): void {
    if (this.exporting()) return;
    this.exporting.set(true);
    this.exportError.set(null);
    this.rounds.report(id).subscribe({
      next: (file) => {
        this.exporting.set(false);
        saveBlob(file.blob, file.filename ?? `round-${id}.pdf`);
      },
      error: () => {
        this.exporting.set(false);
        this.exportError.set('Could not generate the PDF. Try again.');
      },
    });
  }
}
