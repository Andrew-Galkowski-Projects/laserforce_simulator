// Production settings, swapped in for environment.ts by the production build.
// The SPA is served on the same origin as the API (ANG-07), so the base is relative.
export const environment = {
  production: true,
  apiBaseUrl: '/api',
  /** The game server (LIVE-08): an address, or a path on this page's own host. */
  liveUrl: '/live/',
};
