import { Player } from '../api/players.models';

/** The Account, as `GET accounts/me/` (`MeSerializer`) sends it. */
export interface User {
  id: number;
  email: string;
  /** ISO 8601 datetime. */
  date_joined: string;
  is_staff: boolean;
  /** The linked Self-insert Player, or null. */
  self_insert: Player | null;
  /** DESK-01: true only in the Desktop App, which hides Sign out and Change password. */
  desktop: boolean;
  /** DESK-01: the Desktop App's notice after an upgrade reset the saved data; else null. */
  desktop_notice: string | null;
  /** DESK-04: the Desktop App's build label (`v0.1.0`, `latest abc1234`, `dev`); null on Hosted. */
  desktop_version: string | null;
  /** UX-03: the Username (GLOSSARY), or null for an Account made before UX-03 that set none. */
  username: string | null;
  /** UX-03: false for an Account made through a provider until it sets a password. */
  has_password: boolean;
}

/** `RegisterForm` fields: an invite code and a Username are required. */
export interface RegisterInput {
  email: string;
  username: string;
  password1: string;
  password2: string;
  invite: string;
}

/** UX-03e: `StyledSetPasswordForm` fields (no current password). */
export interface PasswordSetInput {
  new_password1: string;
  new_password2: string;
}

/** `StyledPasswordChangeForm` fields. */
export interface PasswordChangeInput {
  old_password: string;
  new_password1: string;
  new_password2: string;
}
