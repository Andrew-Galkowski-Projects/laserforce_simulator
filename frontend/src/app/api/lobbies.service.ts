import { Injectable, inject } from '@angular/core';
import { Observable } from 'rxjs';
import { ApiClient } from './api-client';

/** A game someone hosts on their own PC (ADR-0056). The server never sends its address. */
export interface HostedLobby {
  id: string;
  name: string;
  kind: 'listen' | 'dedicated';
  /** The host's callsign; empty for a dedicated server. */
  hosted_by: string;
  map: string;
  players: number;
  max_players: number;
  lobby_mode: string;
  phase: string;
  build: string;
  protocol: number;
}

export interface ManagedLobbies {
  lobbies: HostedLobby[];
  /** Requests refused since the server started, as they named an address not their own. */
  address_mismatches: number;
}

/** `/api/lobbies/manage/` and `take-down/`, for staff. The rest of `/api/lobbies/` is the game's. */
@Injectable({ providedIn: 'root' })
export class LobbiesService {
  private readonly api = inject(ApiClient);

  managed(): Observable<ManagedLobbies> {
    return this.api.get<ManagedLobbies>('lobbies/manage/');
  }

  /** Removes a lobby. `block` also keeps its host's address from listing or joining again. */
  takeDown(id: string, block: boolean): Observable<{ id: string }> {
    return this.api.post<{ id: string }>(`lobbies/${encodeURIComponent(id)}/take-down/`, { block });
  }
}
