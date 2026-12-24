/** UX-03: a provider the server has credentials for (`GET accounts/oauth/providers/`). */
export interface OAuthProvider {
  /** `discord`, `google` or `steam`. */
  id: string;
  /** Its display name: `Discord`. */
  name: string;
}

/** Why a provider round trip starts: link to the signed-in Account, or sign in (anonymous). */
export type OAuthPurpose = 'link' | 'signin';

/** `POST accounts/oauth/<provider>/start/`: where to send the browser. */
export interface OAuthStart {
  url: string;
}

/**
 * UX-03e: the pending sign-up (`GET accounts/oauth/pending/`) a sign-in with an unlinked identity
 * leaves in the `oauth_pending` cookie.
 */
export interface OAuthPending {
  provider: string;
  display_name: string;
  /** The provider's verified email, or null (Steam never gives one). */
  email: string | null;
}

/** `ProviderSignupForm` fields (`POST accounts/oauth/complete/`). */
export interface ProviderSignupInput {
  username: string;
  email: string;
  invite: string;
}

/** One of the signed-in Account's Linked identities (`GET accounts/links/`). */
export interface LinkedIdentity {
  provider: string;
  display_name: string;
  /** ISO 8601 datetime. */
  linked_at: string;
}
