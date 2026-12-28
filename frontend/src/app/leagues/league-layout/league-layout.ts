import {
  Component,
  DestroyRef,
  TemplateRef,
  effect,
  inject,
  signal,
  viewChild,
} from '@angular/core';
import { takeUntilDestroyed, toObservable } from '@angular/core/rxjs-interop';
import { MatAnchor, MatButton } from '@angular/material/button';
import {
  ActivatedRoute,
  Router,
  RouterLink,
  RouterLinkActive,
  RouterOutlet,
} from '@angular/router';
import { Subject, combineLatest, skip, startWith, switchMap, tap } from 'rxjs';
import { LeagueNav } from '../../api/leagues.models';
import { LeaguesService } from '../../api/leagues.service';
import { notFoundOrError } from '../../shared/not-found-or-error';
import {
  LEAGUE_NAV_ENTRIES,
  LEAGUE_NAV_SECTION_LABELS,
  LeagueNavEntry,
  LeagueNavSection,
} from '../league-nav';
import { PlayRun, keepsOnPlayChange } from '../play/play-run';
import { SidebarMenu } from '../../shared/sidebar-menu';
import { SoonBadge } from '../../shared/soon-badge/soon-badge';
import { LeagueContext } from '../stats-shared/league-context';
import { WatchState } from '../watch/watch-state';

/** One nav group: its heading (null for the top entry) and entries. */
interface NavGroup {
  section: LeagueNavSection;
  heading: string | null;
  entries: LeagueNavEntry[];
}

/** `LEAGUE_NAV_ENTRIES` split into its sections, keeping their order. */
const GROUPS: readonly NavGroup[] = LEAGUE_NAV_ENTRIES.reduce<NavGroup[]>((groups, entry) => {
  const last = groups.at(-1);
  if (last?.section === entry.section) last.entries.push(entry);
  else
    groups.push({
      section: entry.section,
      heading: LEAGUE_NAV_SECTION_LABELS[entry.section],
      entries: [entry],
    });
  return groups;
}, []);

/**
 * `/leagues/:id/...` (spec #409 F4): loads the League's nav and puts it in the Shell's sidebar, in
 * place of the main menu, around the routed screen. A 404 shows not-found and any other failure
 * the error box with Retry, both in place of the screen.
 */
@Component({
  selector: 'app-league-layout',
  imports: [MatAnchor, MatButton, RouterLink, RouterLinkActive, RouterOutlet, SoonBadge],
  templateUrl: './league-layout.html',
  styleUrl: './league-layout.scss',
  // The routed screens read the loaded nav from here (League name, displayed Season), and share
  // one WatchState, so a Watch flag toggled on one screen stays toggled on the next (spec #428 F3).
  providers: [LeagueContext, WatchState],
})
export class LeagueLayout {
  private readonly context = inject(LeagueContext);
  protected readonly nav = this.context.nav;
  protected readonly notFound = signal(false);
  protected readonly loadError = signal<string | null>(null);
  protected readonly groups = GROUPS;
  protected readonly sidebar = inject(SidebarMenu);
  private readonly menu = viewChild.required<TemplateRef<unknown>>('menu');

  /**
   * Bumped on each `PlayRun.screenStale` tick, unless the open screen is marked
   * `KEEP_ON_PLAY_CHANGE`; the template re-creates the routed screen on it. This is the only
   * place a play change re-creates a screen.
   */
  protected readonly generation = signal(0);

  private readonly reloads = new Subject<void>();

  constructor() {
    const leagues = inject(LeaguesService);
    const run = inject(PlayRun);
    const router = inject(Router);
    // A League that did not load has no menu: the main one stays.
    effect(() => {
      this.sidebar.template.set(this.notFound() || this.loadError() ? null : this.menu());
    });
    inject(DestroyRef).onDestroy(() => this.sidebar.template.set(null));
    // Spec #454 "Reload on change": after a play action or a finished run the nav loads again,
    // and a stale open screen too (Django's `window.location.reload()`). A screen the action
    // just landed on is not stale: the router created it. The first value is not a change.
    toObservable(run.changed)
      .pipe(skip(1), takeUntilDestroyed())
      .subscribe(() => this.reloads.next());
    toObservable(run.screenStale)
      .pipe(skip(1), takeUntilDestroyed())
      .subscribe(() => {
        if (!keepsOnPlayChange(router.routerState.snapshot.root)) {
          this.generation.update((n) => n + 1);
        }
      });
    combineLatest([inject(ActivatedRoute).paramMap, this.reloads.pipe(startWith(undefined))])
      .pipe(
        tap(([params]) => {
          this.context.leagueId.set(Number(params.get('id')));
          this.notFound.set(false);
          this.loadError.set(null);
        }),
        switchMap(([params]) =>
          leagues
            .nav(Number(params.get('id')))
            .pipe(notFoundOrError<LeagueNav>(this.notFound, this.loadError)),
        ),
        takeUntilDestroyed(inject(DestroyRef)),
      )
      .subscribe((loaded) => this.nav.set(loaded));
  }

  protected retry(): void {
    this.reloads.next();
  }
}
