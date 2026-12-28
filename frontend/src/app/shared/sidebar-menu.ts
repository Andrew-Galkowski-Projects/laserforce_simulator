import { Injectable, TemplateRef, signal } from '@angular/core';
import { Subject } from 'rxjs';

/**
 * A menu an area puts in the Shell's sidebar in place of the main one (the League menu). The
 * area sets its template while it is open and clears it when it goes.
 */
@Injectable({ providedIn: 'root' })
export class SidebarMenu {
  /** null shows the Shell's own menu. */
  readonly template = signal<TemplateRef<unknown> | null>(null);
  /** Ticks when an entry is chosen, so the Shell can close the drawer on a phone. */
  readonly chosen = new Subject<void>();
}
