import { HttpInterceptorFn } from '@angular/common/http';
import { Injectable, computed, inject, signal } from '@angular/core';
import { finalize } from 'rxjs';

/** How many reads are on their way, for the Shell's loading bar. */
@Injectable({ providedIn: 'root' })
export class LoadingState {
  private readonly pending = signal(0);
  readonly loading = computed(() => this.pending() > 0);

  started(): void {
    this.pending.update((n) => n + 1);
  }

  ended(): void {
    this.pending.update((n) => n - 1);
  }
}

/** Counts each GET from its start to its answer, failure or cancellation. */
export const loadingInterceptor: HttpInterceptorFn = (req, next) => {
  if (req.method !== 'GET') return next(req);
  const state = inject(LoadingState);
  state.started();
  return next(req).pipe(finalize(() => state.ended()));
};
