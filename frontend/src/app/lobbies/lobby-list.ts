import { Component, DestroyRef, inject, signal } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { MatButton } from '@angular/material/button';
import { MatDialog } from '@angular/material/dialog';
import { filter } from 'rxjs';
import { HostedLobby, LobbiesService, ManagedLobbies } from '../api/lobbies.service';
import { apiMessage } from '../shared/api-message';
import { ConfirmDialog, ConfirmDialogData } from '../shared/confirm-dialog';
import { GENERIC_ERROR_MESSAGE } from '../shared/form-errors';

/** `/lobbies`, for staff: the games players host on their own PCs, and a way to take one down. */
@Component({
  selector: 'app-lobby-list',
  imports: [MatButton],
  templateUrl: './lobby-list.html',
  styleUrl: './lobby-list.scss',
})
export class LobbyList {
  private readonly api = inject(LobbiesService);
  private readonly dialog = inject(MatDialog);
  private readonly destroyRef = inject(DestroyRef);

  /** `null` until they came. */
  protected readonly data = signal<ManagedLobbies | null>(null);
  protected readonly error = signal<string | null>(null);
  protected readonly done = signal<string | null>(null);

  constructor() {
    this.load();
  }

  protected load(): void {
    this.api
      .managed()
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: (data) => {
          this.data.set(data);
          this.error.set(null);
        },
        error: (error: unknown) => this.error.set(apiMessage(error, GENERIC_ERROR_MESSAGE)),
      });
  }

  protected host(lobby: HostedLobby): string {
    return lobby.kind === 'dedicated' ? 'Dedicated server' : `Hosted by ${lobby.hosted_by}`;
  }

  protected takeDown(lobby: HostedLobby, block: boolean): void {
    const data: ConfirmDialogData = {
      title: block ? 'Remove and block' : 'Remove lobby',
      message: block
        ? `Remove “${lobby.name}” and block its host? Nobody at that address can list or join ` +
          'a lobby until you delete the block in the Admin.'
        : `Remove “${lobby.name}” from the list? Its host can open another one.`,
      confirm: block ? 'Remove and block' : 'Remove',
    };
    this.dialog
      .open<ConfirmDialog, ConfirmDialogData, boolean>(ConfirmDialog, { data })
      .afterClosed()
      .pipe(filter((yes) => yes === true))
      .subscribe(() => this.send(lobby, block));
  }

  private send(lobby: HostedLobby, block: boolean): void {
    this.done.set(null);
    this.api.takeDown(lobby.id, block).subscribe({
      next: () => {
        this.done.set(
          block
            ? `Removed “${lobby.name}” and blocked its host.`
            : `Removed “${lobby.name}” from the list.`,
        );
        this.load();
      },
      error: (error: unknown) => this.error.set(apiMessage(error, GENERIC_ERROR_MESSAGE)),
    });
  }
}
