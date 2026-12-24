import { Component, computed, inject, signal } from '@angular/core';
import { NonNullableFormBuilder, ReactiveFormsModule, Validators } from '@angular/forms';
import { MatButton } from '@angular/material/button';
import { MatError, MatFormField, MatLabel } from '@angular/material/form-field';
import { MatInput } from '@angular/material/input';
import { RouterLink } from '@angular/router';
import { AuthService } from '../../auth/auth.service';
import { applyApiErrors, clearServerErrors } from '../../shared/form-errors';

/**
 * UX-03e (#648): the Account screen's Password card. An Account with a password gets a link to
 * Change password; one made through a provider, with none, gets Set a password (new and
 * confirm, `POST accounts/me/password/set/`). Once set, `currentUser.has_password` turns true
 * and the card shows the link.
 */
@Component({
  imports: [ReactiveFormsModule, RouterLink, MatButton, MatError, MatFormField, MatInput, MatLabel],
  selector: 'app-password-card',
  styleUrl: './password-card.scss',
  templateUrl: './password-card.html',
})
export class PasswordCard {
  private readonly auth = inject(AuthService);

  protected readonly hasPassword = computed(() => this.auth.currentUser()?.has_password ?? false);
  protected readonly saved = signal(false);
  protected readonly errors = signal<string[]>([]);
  protected readonly busy = signal(false);
  protected readonly form = inject(NonNullableFormBuilder).group({
    new_password1: ['', [Validators.required]],
    new_password2: ['', [Validators.required]],
  });

  protected submit(): void {
    if (this.busy()) {
      return;
    }
    clearServerErrors(this.form);
    if (this.form.invalid) {
      this.form.markAllAsTouched();
      return;
    }
    this.errors.set([]);
    this.busy.set(true);
    this.auth.setPassword(this.form.getRawValue()).subscribe({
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
