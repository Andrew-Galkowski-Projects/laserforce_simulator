import { HttpErrorResponse, HttpInterceptorFn, HttpRequest } from '@angular/common/http';
import { inject } from '@angular/core';
import { Router } from '@angular/router';
import { Observable, catchError, switchMap, throwError } from 'rxjs';
import { environment } from '../../environments/environment';
import { AuthService } from './auth.service';
import { GUEST_PATHS, OAUTH_PATH, SKIP_AUTH_REFRESH, TOKEN_PATH } from './auth.tokens';

const API_PREFIX = `${environment.apiBaseUrl}/`;

function withBearer<T>(req: HttpRequest<T>, token: string | null): HttpRequest<T> {
  return token ? req.clone({ setHeaders: { Authorization: `Bearer ${token}` } }) : req;
}

function isUnauthorized(error: unknown): error is HttpErrorResponse {
  return error instanceof HttpErrorResponse && error.status === 401;
}

/**
 * ADR-0041 on the client:
 * - `token/*` calls carry the refresh cookie (`withCredentials`) and no Bearer.
 * - `accounts/oauth/*` calls carry credentials as well as the Bearer (UX-03's nonce cookie).
 * - `shared-games/*` and `accounts/register/` carry credentials for a guest's cookie (LIVE-09).
 * - Other `apiBaseUrl` calls carry `Authorization: Bearer <token>` when one is held.
 * - A 401 refreshes once (single-flight, shared by concurrent 401s) and replays
 *   the request once; a failed refresh or a second 401 signs out and lands on
 *   `/login?returnUrl=...`, and the caller still sees the 401.
 * - A request carrying `SKIP_AUTH_REFRESH` gets its 401 back as-is.
 * - Anything outside `apiBaseUrl` passes through untouched.
 */
export const authInterceptor: HttpInterceptorFn = (req, next) => {
  if (!req.url.startsWith(API_PREFIX)) {
    return next(req);
  }
  const path = req.url.slice(API_PREFIX.length);
  if (path.startsWith(TOKEN_PATH)) {
    // The refresh cookie (Path=/api/token/) only needs to travel here.
    return next(req.clone({ withCredentials: true }));
  }
  if (path.startsWith(OAUTH_PATH)) {
    // UX-03: `start/` sets the oauth_nonce cookie, which a cross-origin response keeps only
    // when the request carries credentials.
    req = req.clone({ withCredentials: true });
  }

  if (GUEST_PATHS.some((guest) => path.startsWith(guest))) {
    req = req.clone({ withCredentials: true });
  }

  const auth = inject(AuthService);
  const router = inject(Router);

  const sendToLogin = (error: HttpErrorResponse): Observable<never> => {
    auth.clearSession();
    const onLogin = router.url === '/login' || router.url.startsWith('/login?');
    // Already on /login: stay there with its query, rather than a returnUrl pointing at /login.
    void (onLogin
      ? router.navigateByUrl(router.url)
      : router.navigate(['/login'], { queryParams: { returnUrl: router.url } }));
    return throwError(() => error);
  };

  return next(withBearer(req, auth.accessToken())).pipe(
    catchError((error: unknown) => {
      if (!isUnauthorized(error) || req.context.get(SKIP_AUTH_REFRESH)) {
        return throwError(() => error);
      }
      return auth.refresh().pipe(
        catchError(() => sendToLogin(error)),
        switchMap((token) =>
          next(withBearer(req, token)).pipe(
            catchError((replayError: unknown) =>
              isUnauthorized(replayError)
                ? sendToLogin(replayError)
                : throwError(() => replayError),
            ),
          ),
        ),
      );
    }),
  );
};
