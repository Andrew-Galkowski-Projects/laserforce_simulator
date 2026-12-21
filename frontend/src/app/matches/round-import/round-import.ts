import { Component, DestroyRef, inject, signal } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { MatAnchor, MatButton } from '@angular/material/button';
import { MatError } from '@angular/material/form-field';
import { Router, RouterLink } from '@angular/router';
import { ApiError } from '../../api/api-client';
import { RoundsService } from '../../api/rounds.service';
import { GENERIC_ERROR_MESSAGE } from '../../shared/form-errors';

/** The upload form's one control; an error item with this `field` belongs to it. */
const FILE_FIELD = 'tdf_file';

/**
 * `/rounds/import`: uploads one `.tdf` game log and opens the Playback of the Round it is, new or
 * already imported (IMPORT-04).
 */
@Component({
  selector: 'app-round-import',
  imports: [MatAnchor, MatButton, MatError, RouterLink],
  templateUrl: './round-import.html',
  styleUrl: './round-import.scss',
})
export class RoundImport {
  private readonly rounds = inject(RoundsService);
  private readonly router = inject(Router);
  private readonly destroyRef = inject(DestroyRef);

  protected readonly file = signal<File | null>(null);
  /** True while the upload is in flight. */
  protected readonly busy = signal(false);
  /** Why the file was refused, shown under the picker. */
  protected readonly fileErrors = signal<string[]>([]);
  /** Any other failure, shown above the form. */
  protected readonly alertErrors = signal<string[]>([]);

  /** The hidden input's `change`: keep the File and clear the input so the same name re-fires. */
  protected choose(event: Event): void {
    const input = event.target as HTMLInputElement;
    this.file.set(input.files?.[0] ?? null);
    input.value = '';
    this.clearErrors();
  }

  protected submit(): void {
    const file = this.file();
    if (!file || this.busy()) return;
    this.clearErrors();
    this.busy.set(true);
    this.rounds
      .importLog(file)
      // Cancel leaves the page; a late answer must not pull the person to Playback.
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: ({ round_id }) => void this.router.navigate(['/rounds', round_id, 'playback']),
        error: (error: unknown) => {
          this.busy.set(false);
          this.showError(error);
        },
      });
  }

  private showError(error: unknown): void {
    if (!(error instanceof ApiError)) {
      this.alertErrors.set([GENERIC_ERROR_MESSAGE]);
      return;
    }
    const messages = (ofFile: boolean): string[] =>
      error.errors.filter((e) => (e.field === FILE_FIELD) === ofFile).map((e) => e.message);
    this.fileErrors.set(messages(true));
    this.alertErrors.set(messages(false));
  }

  private clearErrors(): void {
    this.fileErrors.set([]);
    this.alertErrors.set([]);
  }
}
