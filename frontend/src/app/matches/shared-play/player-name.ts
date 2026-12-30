import { inject } from '@angular/core';
import { AuthService } from '../../auth/auth.service';

const STORED = 'lf-play-name';

/** The name to play under: the one used last here, else the Account's Username. */
export function injectPlayerName(): { get: () => string; keep: (name: string) => void } {
  const auth = inject(AuthService);
  return {
    get: () => localStorage.getItem(STORED) ?? auth.currentUser()?.username ?? '',
    keep: (name) => localStorage.setItem(STORED, name),
  };
}
