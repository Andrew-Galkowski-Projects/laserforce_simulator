/** UX-03: a provider the server has credentials for (`GET accounts/oauth/providers/`). */
export interface OAuthProvider {
  /** `discord`, `google` or `steam`. */
  id: string;
  /** Its display name: `Discord`. */
  name: string;
}

/** Why a provider round trip starts. Sign-in (`signin`) arrives with #647. */
export type OAuthPurpose = 'link';

/** `POST accounts/oauth/<provider>/start/`: where to send the browser. */
export interface OAuthStart {
  url: string;
}

/** One of the signed-in Account's Linked identities (`GET accounts/links/`). */
export interface LinkedIdentity {
  provider: string;
  display_name: string;
  /** ISO 8601 datetime. */
  linked_at: string;
}
