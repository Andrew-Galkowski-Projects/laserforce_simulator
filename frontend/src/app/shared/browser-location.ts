import { DOCUMENT } from '@angular/common';
import { InjectionToken, inject } from '@angular/core';

/** The one part of `window.location` the app uses: leaving it for another site. */
export interface BrowserLocation {
  assign(url: string): void;
}

/**
 * The page's `location` (UX-03: off to a provider's sign-in page). Specs provide a fake, because
 * jsdom cannot navigate.
 */
export const BROWSER_LOCATION = new InjectionToken<BrowserLocation>('BROWSER_LOCATION', {
  providedIn: 'root',
  factory: () => inject(DOCUMENT).location,
});
