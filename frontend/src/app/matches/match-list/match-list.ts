import { DatePipe, NgTemplateOutlet } from '@angular/common';
import { Component, DestroyRef, computed, inject, signal } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { MatAnchor } from '@angular/material/button';
import { MatPaginator, PageEvent } from '@angular/material/paginator';
import { MatTableModule } from '@angular/material/table';
import { RouterLink } from '@angular/router';
import { Page } from '../../api/api-client';
import { Match } from '../../api/matches.models';
import { MatchesService } from '../../api/matches.service';
import { GameRoundListItem, ImportedGame, ImportedGameRound } from '../../api/rounds.models';
import { RoundsService } from '../../api/rounds.service';
import { matchResult, roundResult } from '../shared/result';
import { ResultChip } from '../shared/result-chip';

/** Rows per page in each section; a paginator appears only when there are more. */
const PAGE_SIZE = 20;

/** `Round` with no number, else `prefix` and the number: `R1`, `Round 1`. */
function roundNumber(round: ImportedGameRound, prefix: string): string {
  return round.round_in_game === null ? 'Round' : `${prefix}${round.round_in_game}`;
}

/** An Imported game's round as its link shows it: `R1`, or `Round` with no number. */
export function importedRoundLabel(round: ImportedGameRound): string {
  return roundNumber(round, 'R');
}

/** The round link's accessible name: `Round 1: 12312 - 9800, Red Team`. */
export function importedRoundName(round: ImportedGameRound): string {
  const which = roundNumber(round, 'Round ');
  return `${which}: ${round.red_points} - ${round.blue_points}, ${roundResult(round).label}`;
}

/**
 * `/matches`: Match History. Matches, Imported Games (IMPORT-07, hidden while there are none)
 * and Single Rounds (Imported rounds left out), each section paged apart.
 */
@Component({
  selector: 'app-match-list',
  imports: [
    DatePipe,
    MatAnchor,
    MatPaginator,
    MatTableModule,
    NgTemplateOutlet,
    ResultChip,
    RouterLink,
  ],
  templateUrl: './match-list.html',
  styleUrl: './match-list.scss',
})
export class MatchList {
  private readonly matches = inject(MatchesService);
  private readonly rounds = inject(RoundsService);
  private readonly destroyRef = inject(DestroyRef);

  protected readonly matchPage = signal<Page<Match> | null>(null);
  protected readonly roundPage = signal<Page<GameRoundListItem> | null>(null);
  protected readonly gamePage = signal<Page<ImportedGame> | null>(null);

  /** Every section loaded and empty: one centred empty state replaces them. */
  protected readonly nothingPlayed = computed(
    () =>
      this.matchPage()?.meta.count === 0 &&
      this.roundPage()?.meta.count === 0 &&
      this.gamePage()?.meta.count === 0,
  );

  protected readonly matchColumns = ['teams', 'winner', 'score', 'rounds', 'date'];
  protected readonly matchResult = matchResult;
  protected readonly roundColumns = ['teams', 'winner', 'score', 'date'];
  protected readonly roundResult = roundResult;
  protected readonly gameColumns = ['game', 'gameRounds', 'date'];
  protected readonly importedRoundLabel = importedRoundLabel;
  protected readonly importedRoundName = importedRoundName;

  constructor() {
    this.loadMatches();
    this.loadGames();
    this.loadRounds();
  }

  protected pageMatches(event: PageEvent): void {
    this.loadMatches(event.pageIndex + 1);
  }

  protected pageGames(event: PageEvent): void {
    this.loadGames(event.pageIndex + 1);
  }

  protected pageRounds(event: PageEvent): void {
    this.loadRounds(event.pageIndex + 1);
  }

  /** `page` is 1-based; the first page is fetched without one. The server orders newest first. */
  private loadMatches(page?: number): void {
    this.matches
      .list({ page, page_size: PAGE_SIZE })
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe((result) => this.matchPage.set(result));
  }

  private loadGames(page?: number): void {
    this.rounds
      .importedGames({ page, page_size: PAGE_SIZE })
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe((result) => this.gamePage.set(result));
  }

  private loadRounds(page?: number): void {
    this.rounds
      .list({ single_round: true, imported: false, page, page_size: PAGE_SIZE })
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe((result) => this.roundPage.set(result));
  }
}
