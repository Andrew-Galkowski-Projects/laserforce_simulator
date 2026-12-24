import { Component, computed, inject, signal } from '@angular/core';
import { MatButton } from '@angular/material/button';
import { MatDialog } from '@angular/material/dialog';
import { ActivatedRoute } from '@angular/router';
import { filter, finalize, forkJoin, switchMap } from 'rxjs';
import { LinkedIdentity, OAuthProvider } from '../../api/linked-accounts.models';
import { LinkedAccountsService } from '../../api/linked-accounts.service';
import { oauthErrorMessage, providerName } from '../../auth/oauth-messages';
import { apiMessage } from '../../shared/api-message';
import { BROWSER_LOCATION } from '../../shared/browser-location';
import { ConfirmDialog, ConfirmDialogData } from '../../shared/confirm-dialog';
import { GENERIC_ERROR_MESSAGE } from '../../shared/form-errors';

/** One configured provider and the Account's identity there, if linked. */
interface Row {
  provider: OAuthProvider;
  link: LinkedIdentity | undefined;
}

/**
 * UX-03 (spec #643): the Account's Linked identities, one row per configured provider. Link
 * starts a round trip and leaves for the provider; Unlink asks first. The callback lands back
 * here with `?linked=<p>` or `?error=<code>&provider=<p>`. No configured provider hides the card.
 */
@Component({
  imports: [MatButton],
  selector: 'app-linked-accounts',
  styleUrl: './linked-accounts.scss',
  templateUrl: './linked-accounts.html',
})
export class LinkedAccounts {
  private readonly service = inject(LinkedAccountsService);
  private readonly dialog = inject(MatDialog);
  private readonly location = inject(BROWSER_LOCATION);

  private readonly providers = signal<OAuthProvider[]>([]);
  private readonly links = signal<LinkedIdentity[]>([]);
  protected readonly loadError = signal<string | null>(null);
  protected readonly error = signal<string | null>(null);
  protected readonly notice = signal<string | null>(null);
  protected readonly busy = signal(false);

  protected readonly rows = computed<Row[]>(() =>
    this.providers().map((provider) => ({
      provider,
      link: this.links().find((link) => link.provider === provider.id),
    })),
  );
  protected readonly shown = computed(
    () => this.providers().length > 0 || this.loadError() !== null,
  );

  constructor() {
    const query = inject(ActivatedRoute).snapshot.queryParamMap;
    const linked = query.get('linked');
    const code = query.get('error');
    if (linked) {
      this.notice.set(`${providerName(linked)} linked.`);
    } else if (code) {
      this.error.set(oauthErrorMessage(code, query.get('provider') ?? ''));
    }
    forkJoin([this.service.providers(), this.service.links()]).subscribe({
      next: ([providers, links]) => {
        this.providers.set(providers);
        this.links.set(links);
      },
      error: (failure: unknown) => this.loadError.set(apiMessage(failure, GENERIC_ERROR_MESSAGE)),
    });
  }

  protected link(provider: OAuthProvider): void {
    if (this.busy()) return;
    this.busy.set(true);
    this.error.set(null);
    this.service.start(provider.id, 'link').subscribe({
      // The busy flag stays on: the page is leaving for the provider.
      next: ({ url }) => this.location.assign(url),
      error: (failure: unknown) => {
        this.busy.set(false);
        this.error.set(apiMessage(failure, GENERIC_ERROR_MESSAGE));
      },
    });
  }

  protected unlink(provider: OAuthProvider): void {
    if (this.busy()) return;
    const data: ConfirmDialogData = {
      title: `Unlink ${provider.name}`,
      message: `Unlink ${provider.name}? You will no longer be able to sign in with it.`,
      confirm: 'Unlink',
    };
    this.busy.set(true);
    this.error.set(null);
    this.notice.set(null);
    this.dialog
      .open<ConfirmDialog, ConfirmDialogData, boolean>(ConfirmDialog, { data })
      .afterClosed()
      .pipe(
        filter((yes) => yes === true),
        switchMap(() => this.service.unlink(provider.id)),
        finalize(() => this.busy.set(false)),
      )
      .subscribe({
        next: () =>
          this.links.update((links) => links.filter((link) => link.provider !== provider.id)),
        error: (failure: unknown) => this.error.set(apiMessage(failure, GENERIC_ERROR_MESSAGE)),
      });
  }
}
