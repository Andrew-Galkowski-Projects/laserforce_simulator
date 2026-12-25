// UX-03 (#646): the Username rule, the same as the server's `^[A-Za-z0-9_-]{3,30}$`. Register,
// the Account screen's Username card and the account setup screen (#648) share it.
import { ValidatorFn, Validators } from '@angular/forms';

export const USERNAME_MIN = 3;
export const USERNAME_MAX = 30;

/**
 * The `pattern` attribute's value. The `-` is escaped because browsers read `pattern` with the
 * `v` flag, which refuses a bare `-` in a class; Angular anchors it with `^...$` itself.
 */
export const USERNAME_PATTERN = '[A-Za-z0-9_\\-]{3,30}';

/** The server's message for a malformed Username, shown for the client-side checks too. */
export const USERNAME_RULE_MESSAGE = 'Use 3 to 30 letters, digits, _ or -.';

/** The message for an empty Username field. */
export const USERNAME_REQUIRED_MESSAGE = 'Choose a username.';

export const USERNAME_VALIDATORS: ValidatorFn[] = [
  Validators.required,
  Validators.minLength(USERNAME_MIN),
  Validators.maxLength(USERNAME_MAX),
  Validators.pattern(USERNAME_PATTERN),
];

/** True when the control's value breaks the rule (any check but `required` failed). */
export function breaksUsernameRule(errors: Record<string, unknown> | null): boolean {
  return !!errors && ('minlength' in errors || 'maxlength' in errors || 'pattern' in errors);
}
