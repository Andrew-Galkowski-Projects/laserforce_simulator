import { Injectable, inject } from '@angular/core';
import { Observable } from 'rxjs';
import { ApiClient, DownloadedFile, ListParams, Page } from './api-client';
import {
  GameEvent,
  GameEventListParams,
  GameRound,
  GameRoundListItem,
  ImportedGame,
  LiveEngine,
  NewGame,
  NewGameParams,
  MatchFileImportResult,
  RoundImportResult,
  RoundInput,
  RoundHeatmap,
  RoundListParams,
  RoundLive,
  RoundMissileLog,
  RoundPlayback,
  RoundTimeline,
} from './rounds.models';

/**
 * `/api/rounds/`: list, detail, create, game log import, the report PDF, the paged event
 * list, the whole timeline, the Playback snapshots, the Missile log and the heatmap. No edit or delete.
 */
@Injectable({ providedIn: 'root' })
export class RoundsService {
  private readonly api = inject(ApiClient);

  list(params?: RoundListParams): Observable<Page<GameRoundListItem>> {
    return this.api.list<GameRoundListItem>('rounds/', params);
  }

  /** IMPORT-07: the Account's Imported games, newest first, paged by game. */
  importedGames(params?: ListParams): Observable<Page<ImportedGame>> {
    return this.api.list<ImportedGame>('imported-games/', params);
  }

  get(id: number): Observable<GameRound> {
    return this.api.get<GameRound>(`rounds/${id}/`);
  }

  /** Simulates the Round synchronously; resolves to the full Round (201). */
  create(body: RoundInput): Observable<GameRound> {
    return this.api.post<GameRound>('rounds/', body);
  }

  /** Imports a `.tdf` game log (`POST rounds/import/`, multipart): the file under `tdf_file`. */
  importLog(file: File): Observable<RoundImportResult> {
    const form = new FormData();
    form.append('tdf_file', file);
    return this.api.upload<RoundImportResult>('rounds/import/', form);
  }

  /** Imports an `fps_sm5` match file (`POST match-files/`, multipart): the file under `match_file`. */
  importMatchFile(file: File): Observable<MatchFileImportResult> {
    const form = new FormData();
    form.append('match_file', file);
    return this.api.upload<MatchFileImportResult>('match-files/', form);
  }

  /**
   * The Round report PDF (raw, not enveloped; the server upgrades the Round to full fidelity)
   * with the server's file name, `round-<id>-<red>-vs-<blue>.pdf`.
   */
  report(id: number): Observable<DownloadedFile> {
    return this.api.getFile(`rounds/${id}/report/`);
  }

  /**
   * One player's stat sheet PDF for the Round (HX-03), raw like `report`, with the server's file
   * name, `round-<id>-<player>.pdf`.
   */
  playerReport(id: number, playerId: number): Observable<DownloadedFile> {
    return this.api.getFile(`rounds/${id}/players/${playerId}/report/`);
  }

  /** The Round's event log in `(timestamp, id)` order, filtered and paged. */
  events(roundId: number, params?: GameEventListParams): Observable<Page<GameEvent>> {
    return this.api.list<GameEvent>(`rounds/${roundId}/events/`, params);
  }

  /** The Round's whole **Event log** (movement included), unpaged; full fidelity server-side. */
  timeline(roundId: number): Observable<RoundTimeline> {
    return this.api.get<RoundTimeline>(`rounds/${roundId}/timeline/`);
  }

  /** The Round's **Playback snapshots** per player plus the beta map; full fidelity server-side. */
  playback(roundId: number): Observable<RoundPlayback> {
    return this.api.get<RoundPlayback>(`rounds/${roundId}/playback/`);
  }

  /** What the browser needs to play the Round live (LIVE-03); 400 says why it cannot. */
  live(roundId: number): Observable<RoundLive> {
    return this.api.get<RoundLive>(`rounds/${roundId}/live/`);
  }

  /** Two Teams and a map to play from the start (LIVE-07); saves nothing. */
  newGame(params: NewGameParams): Observable<NewGame> {
    return this.api.get<NewGame>('rounds/new-game/', { ...params });
  }

  /** A ticket to host a game on the game server (LIVE-08). */
  sharedTicket(setup: NewGameParams & { public: boolean }): Observable<{ ticket: string }> {
    return this.api.post<{ ticket: string }>('rounds/shared-ticket/', setup);
  }

  /** The simulator's source, for the browser to run. */
  liveEngine(): Observable<LiveEngine> {
    return this.api.get<LiveEngine>('rounds/live-engine/');
  }

  /** The Round's **Missile log**; the server upgrades the Round to combat fidelity. */
  missileLog(roundId: number): Observable<RoundMissileLog> {
    return this.api.get<RoundMissileLog>(`rounds/${roundId}/missile-log/`);
  }

  /** The Round's **Movement heatmap** data; full fidelity server-side. */
  heatmap(roundId: number): Observable<RoundHeatmap> {
    return this.api.get<RoundHeatmap>(`rounds/${roundId}/heatmap/`);
  }
}
