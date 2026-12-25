import { Injectable, inject } from '@angular/core';
import { Observable } from 'rxjs';
import { ApiClient, ListParams, Page } from './api-client';
import {
  PlayJobRef,
  PlayJobStatus,
  PlayNextResult,
  PoolEntry,
  PoolGenerateInput,
  Tournament,
  TournamentCreateInput,
  TournamentDetail,
  TournamentListParams,
  TournamentTemplate,
} from './tournaments.models';

/**
 * `/api/tournaments/` (ANG-01f): list, detail, create, the participant CSV import, the Player
 * pool (list, add, remove, generate, CSV import), Seeding, lock, the draw and play.
 */
@Injectable({ providedIn: 'root' })
export class TournamentsService {
  private readonly api = inject(ApiClient);

  /** Newest first by default (`-id`). In-League Tournaments are listed too. */
  list(params?: TournamentListParams): Observable<Page<Tournament>> {
    return this.api.list<Tournament>('tournaments/', params);
  }

  get(id: number): Observable<TournamentDetail> {
    return this.api.get<TournamentDetail>(`tournaments/${id}/`);
  }

  create(body: TournamentCreateInput): Observable<TournamentDetail> {
    return this.api.post<TournamentDetail>('tournaments/', body);
  }

  /** The past events a Tournament can start from, newest first. */
  templates(): Observable<TournamentTemplate[]> {
    return this.api.get<TournamentTemplate[]>('tournaments/templates/');
  }

  /** A past event's Tournament in setup, with its Teams and Players. */
  createFromTemplate(key: string): Observable<TournamentDetail> {
    return this.api.post<TournamentDetail>('tournaments/from-template/', { template: key });
  }

  /** One page of the Player pool (server page size 20 by default). */
  pool(id: number, params?: ListParams): Observable<Page<PoolEntry>> {
    return this.api.list<PoolEntry>(`tournaments/${id}/pool/`, params);
  }

  /** Adds existing Players; the response holds the new entries. */
  addPoolPlayers(id: number, playerIds: number[]): Observable<PoolEntry[]> {
    return this.api.post<PoolEntry[]>(`tournaments/${id}/pool/players/`, {
      player_ids: playerIds,
    });
  }

  removePoolPlayer(id: number, playerId: number): Observable<void> {
    return this.api.delete(`tournaments/${id}/pool/players/${playerId}/`);
  }

  generatePool(id: number, body: PoolGenerateInput): Observable<PoolEntry[]> {
    return this.api.post<PoolEntry[]>(`tournaments/${id}/pool/generate/`, body);
  }

  /** Pool CSV import (multipart): the file under `csv_file`. */
  importPool(id: number, file: File): Observable<PoolEntry[]> {
    return this.api.upload<PoolEntry[]>(`tournaments/${id}/pool/import/`, csvForm(file));
  }

  /** Participant CSV import (multipart, preset Tournaments): the file under `csv_file`. */
  importParticipants(id: number, file: File): Observable<TournamentDetail> {
    return this.api.upload<TournamentDetail>(
      `tournaments/${id}/import-participants/`,
      csvForm(file),
    );
  }

  /** Every participant's Bracket seed (Team id -> seed); the server requires exactly 1..N. */
  saveSeeds(id: number, seeds: Record<number, number>): Observable<TournamentDetail> {
    return this.api.put<TournamentDetail>(`tournaments/${id}/seeds/`, { seeds });
  }

  /** Lock & Build Bracket: setup -> active. A format rule failing is a 400 `invalid`. */
  lock(id: number): Observable<TournamentDetail> {
    return this.api.post<TournamentDetail>(`tournaments/${id}/lock/`, {});
  }

  /** Draw (or re-roll) the Player pool into Teams, or into trios / duos. A bad pool size is a 400 `invalid`. */
  draw(id: number): Observable<TournamentDetail> {
    return this.api.post<TournamentDetail>(`tournaments/${id}/draw/`, {});
  }

  /** Trios / Duos: put pool Players together. Without a `name` the server joins theirs. */
  addSubGroup(id: number, playerIds: number[], name: string): Observable<TournamentDetail> {
    return this.api.post<TournamentDetail>(`tournaments/${id}/sub-groups/`, {
      player_ids: playerIds,
      name,
    });
  }

  /** Split a trio / duo up; its Players stay in the pool. */
  removeSubGroup(id: number, subGroupId: number): Observable<void> {
    return this.api.delete(`tournaments/${id}/sub-groups/${subGroupId}/`);
  }

  /** Set a drawn Player's Tier (1-6). */
  editDrawEntry(id: number, playerId: number, body: { tier: number }): Observable<PoolEntry> {
    return this.api.patch<PoolEntry>(`tournaments/${id}/draw/entries/${playerId}/`, body);
  }

  /** Play the next ready Match synchronously. */
  playNext(id: number): Observable<PlayNextResult> {
    return this.api.post<PlayNextResult>(`tournaments/${id}/play-next/`, {});
  }

  /**
   * Start the background run of every remaining Match. A run already going is a 409
   * `play_in_progress` whose error `field` is `job:<id>`; a broker that's down is a 503.
   */
  playAll(id: number): Observable<PlayJobRef> {
    return this.api.post<PlayJobRef>(`tournaments/${id}/play-all/`, {});
  }

  playJob(id: number, jobId: string): Observable<PlayJobStatus> {
    return this.api.get<PlayJobStatus>(`tournaments/${id}/play-jobs/${jobId}/`);
  }
}

function csvForm(file: File): FormData {
  const form = new FormData();
  form.append('csv_file', file);
  return form;
}
