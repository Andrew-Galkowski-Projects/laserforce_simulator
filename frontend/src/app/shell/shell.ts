import { BreakpointObserver } from '@angular/cdk/layout';
import { NgTemplateOutlet } from '@angular/common';
import { Component, computed, inject, signal, viewChild } from '@angular/core';
import { takeUntilDestroyed, toSignal } from '@angular/core/rxjs-interop';
import { MatAnchor, MatButton, MatIconButton } from '@angular/material/button';
import { MatListItem, MatNavList } from '@angular/material/list';
import { MatMenu, MatMenuItem, MatMenuTrigger } from '@angular/material/menu';
import { MatProgressBar } from '@angular/material/progress-bar';
import { MatSidenav, MatSidenavContainer, MatSidenavContent } from '@angular/material/sidenav';
import { MatToolbar } from '@angular/material/toolbar';
import { NavigationEnd, Router, RouterLink, RouterOutlet } from '@angular/router';
import { filter, map } from 'rxjs';
import { DesktopUpdate } from '../api/desktop.models';
import { DesktopService } from '../api/desktop.service';
import { APP_TITLE } from '../app-title';
import { AuthService } from '../auth/auth.service';
import { HELP_TABS } from '../help/help-tabs';
import { PlayMenu } from '../leagues/play/play-menu';
import { ROOMY } from '../shared/breakpoints';
import { GENERIC_ERROR_MESSAGE } from '../shared/form-errors';
import { LoadingState } from '../shared/loading/loading-state';
import { injectNotify } from '../shared/notify';
import { SidebarMenu } from '../shared/sidebar-menu';
import { SoonBadge } from '../shared/soon-badge/soon-badge';
import { HELP_MENU, TOOLS_MENU } from './stub-menus';

/** At this width and wider the sidebar sits beside the page; below it is a drawer (ADR-0043). */
const WIDE = '(min-width: 768px)';

/** The sidebar, in order. */
const NAV = [
  { label: 'Leagues', path: '/leagues' },
  { label: 'Teams', path: '/teams' },
  { label: 'Players', path: '/players' },
  { label: 'Matches', path: '/matches' },
  { label: 'Tournaments', path: '/tournaments' },
  { label: 'Maps', path: '/maps' },
  { label: 'Help', path: '/help' },
] as const;

/** ADR-0043 layout B: the signed-in frame (header + sidebar) around every page but `/login`. */
@Component({
  imports: [
    MatAnchor,
    MatButton,
    MatIconButton,
    MatListItem,
    MatMenu,
    MatMenuItem,
    MatMenuTrigger,
    MatNavList,
    MatProgressBar,
    MatSidenav,
    MatSidenavContainer,
    MatSidenavContent,
    MatToolbar,
    NgTemplateOutlet,
    PlayMenu,
    RouterLink,
    RouterOutlet,
    SoonBadge,
  ],
  selector: 'app-shell',
  styleUrl: './shell.scss',
  templateUrl: './shell.html',
})
export class Shell {
  private readonly auth = inject(AuthService);
  private readonly notify = injectNotify();
  private readonly desktopApi = inject(DesktopService);

  protected readonly title = APP_TITLE;
  protected readonly nav = NAV;
  /** An open area's own menu, shown in place of the main one (the League menu). */
  protected readonly sidebar = inject(SidebarMenu);
  private readonly drawer = viewChild.required(MatSidenav);
  protected readonly loading = inject(LoadingState).loading;
  private readonly router = inject(Router);
  private readonly url = toSignal(
    this.router.events.pipe(
      filter((event) => event instanceof NavigationEnd),
      map((event) => event.urlAfterRedirects),
    ),
    { initialValue: this.router.url },
  );
  /** The sidebar entry of the open page. Rounds have no entry: they are reached from Matches. */
  protected readonly area = computed(() => {
    const first = '/' + this.url().split(/[/?#]/)[1];
    return first === '/rounds' ? '/matches' : first;
  });
  protected readonly toolsMenu = TOOLS_MENU;
  protected readonly helpTabs = HELP_TABS;
  protected readonly helpMenu = HELP_MENU;
  protected readonly user = this.auth.currentUser;
  protected readonly wide = toSignal(
    inject(BreakpointObserver)
      .observe(WIDE)
      .pipe(map((state) => state.matches)),
    { initialValue: false },
  );

  /** At 600px and wider the account button shows the name; below it, just its initial. */
  protected readonly roomy = toSignal(
    inject(BreakpointObserver)
      .observe(ROOMY)
      .pipe(map((state) => state.matches)),
    { initialValue: false },
  );
  /** UX-03: the Username, or the email for an Account that has none. The title stays the email. */
  protected readonly displayName = computed(() => {
    const user = this.user();
    return user ? (user.username ?? user.email) : '';
  });
  protected readonly initial = computed(() => this.displayName().charAt(0).toUpperCase());

  /** DESK-01: the Desktop App hides Change password and Sign out (one Local Account, no password). */
  protected readonly desktop = computed(() => this.user()?.desktop ?? false);
  /** In the Desktop App the menu holds only the Self-insert items, so with none it is not shown. */
  protected readonly showAccount = computed(() => !this.desktop() || !!this.user()?.self_insert);
  private readonly noticeDismissed = signal(false);
  /** The Desktop App's reset notice, until dismissed (dismissal lasts until a reload). */
  protected readonly notice = computed(() =>
    this.noticeDismissed() ? null : (this.user()?.desktop_notice ?? null),
  );

  private readonly newerBuild = signal<DesktopUpdate | null>(null);
  private readonly updateDismissed = signal(false);
  /**
   * DESK-04: the Update notice, a newer build of this Desktop build's channel, asked for once per
   * Shell; dismissed on its own, apart from the reset notice, until a reload.
   */
  protected readonly update = computed(() => (this.updateDismissed() ? null : this.newerBuild()));

  constructor() {
    this.sidebar.chosen.pipe(takeUntilDestroyed()).subscribe(() => {
      if (!this.wide()) void this.drawer().close();
    });
    if (this.desktop()) {
      // A failed check shows nothing: the notice only ever adds, never errors (DESK-04).
      this.desktopApi.update().subscribe({
        next: (update) => this.newerBuild.set(update),
        error: () => undefined,
      });
    }
  }

  protected dismissNotice(): void {
    this.noticeDismissed.set(true);
  }

  protected dismissUpdate(): void {
    this.updateDismissed.set(true);
  }

  protected unlinkSelfInsert(): void {
    this.auth.unlinkSelfInsert().subscribe({
      next: () => this.notify('Self-insert unlinked.'),
      error: () => this.notify(GENERIC_ERROR_MESSAGE),
    });
  }

  protected signOut(): void {
    // AuthService.logout() forgets the session and navigates to /login itself.
    this.auth.logout().subscribe();
  }
}
