import { HttpContextToken } from '@angular/common/http';

/** Path prefix (relative to `apiBaseUrl`) of the JWT endpoints: cookie, no Bearer, no refresh. */
export const TOKEN_PATH = 'token/';

/**
 * Path prefix (relative to `apiBaseUrl`) of the UX-03 provider endpoints: Bearer as usual, plus
 * credentials, because `start/` sets the `oauth_nonce` cookie the provider's callback needs.
 */
export const OAUTH_PATH = 'accounts/oauth/';

/**
 * Set on a request to have `authInterceptor` pass its 401 straight through: no
 * refresh, no replay, no redirect to `/login`. The Bearer is still attached.
 */
export const SKIP_AUTH_REFRESH = new HttpContextToken<boolean>(() => false);

/** LIVE-09: sets or reads the `lf_guest` cookie; signing up reads it as well. */
export const GUEST_PATHS = ['shared-games/', 'accounts/register/'];
