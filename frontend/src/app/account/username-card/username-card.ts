import { Component, inject, signal } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { NonNullableFormBuilder, ReactiveFormsModule } from '@angular/forms';
import { MatButton } from '@angular/material/button';
import { MatError, MatFormField, MatHint, MatLabel } from '@angular/material/form-field';
import { MatInput } from '@angular/material/input';
import { AuthService } from '../../auth/auth.service';
import {
  USERNAME_MAX,
  USERNAME_MIN,
  USERNAME_PATTERN,
  USERNAME_REQUIRED_MESSAGE,
  USERNAME_RULE_MESSAGE,
  USERNAME_VALIDATORS,
  breaksUsernameRule,
} from '../../auth/username';
import { applyApiErrors } from '../../shared/form-errors';

/**
 * UX-03 (#646): the Account screen's Username card. One field and Save (`PATCH accounts/me/`,
 * `UsernameForm`); on success `AuthService` holds the returned Account, so the header shows the
 * new name at once.
 */
@Component({
  imports: [ReactiveFormsModule, MatButton, MatError, MatFormField, MatHint, MatInput, MatLabel],
  selector: 'app-username-card',
  styleUrl: './username-card.scss',
  templateUrl: './username-card.html',
})
export class UsernameCard {
  private readonly auth = inject(AuthService);

  protected readonly rule = {
    min: USERNAME_MIN,
    max: USERNAME_MAX,
    pattern: USERNAME_PATTERN,
    ruleMessage: USERNAME_RULE_MESSAGE,
    requiredMessage: USERNAME_REQUIRED_MESSAGE,
    breaksRule: breaksUsernameRule,
  };
  protected readonly saved = signal(false);
  protected readonly errors = signal<string[]>([]);
  protected readonly busy = signal(false);
  protected readonly form = inject(NonNullableFormBuilder).group({
    username: [this.auth.currentUser()?.username ?? '', USERNAME_VALIDATORS],
  });

  constructor() {
    // The confirmation is about the last save; editing again starts a new change.
    this.form.valueChanges.pipe(takeUntilDestroyed()).subscribe(() => this.saved.set(false));
  }

  protected submit(): void {
    if (this.busy()) {
      return;
    }
    if (this.form.invalid) {
      this.form.markAllAsTouched();
      return;
    }
    this.errors.set([]);
    this.busy.set(true);
    this.auth.setUsername(this.form.getRawValue().username).subscribe({
      next: () => {
        this.busy.set(false);
        this.saved.set(true);
      },
      error: (error: unknown) => {
        this.busy.set(false);
        this.errors.set(applyApiErrors(this.form, error));
      },
    });
  }
}
