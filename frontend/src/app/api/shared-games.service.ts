import { Injectable, inject } from '@angular/core';
import { Observable, map } from 'rxjs';
import { ApiClient } from './api-client';

/** One player someone played in a Shared game (LIVE-09), with the game. */
export interface SharedGameResult {
  id: number;
  ended_at: string;
  team_red_name: string;
  team_blue_name: string;
  arena_map_name: string;
  red_points: number;
  blue_points: number;
  /** False when everybody left before the end. */
  finished: boolean;
  player_name: string;
  side: 'red' | 'blue';
  role: string;
  /** How long they played. */
  seconds: number;
  points: number;
  tags: number;
  shots_missed: number;
  times_tagged: number;
}

/** `/api/shared-games/`: open to guests, whom the server knows by a cookie it sets. */
@Injectable({ providedIn: 'root' })
export class SharedGamesService {
  private readonly api = inject(ApiClient);

  /** The person's own results, newest first. */
  results(): Observable<SharedGameResult[]> {
    return this.api.get<SharedGameResult[]>('shared-games/');
  }

  /** Tells the game server whose results a game's are. */
  pass(): Observable<string> {
    return this.api.post<{ pass: string }>('shared-games/pass/', {}).pipe(map((d) => d.pass));
  }
}
