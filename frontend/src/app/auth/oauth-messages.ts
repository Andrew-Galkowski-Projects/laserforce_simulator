/**
 * UX-03 (spec #643): what a provider callback's `?error=<code>` says, with `<Provider>` the
 * provider's display name. The Account screen and the login screen use it.
 */
const ERROR_MESSAGES: Record<string, (name: string) => string> = {
  cancelled: (name) => `${name} sign-in was cancelled.`,
  expired: () => 'That sign-in took too long or was started in another browser. Try again.',
  provider: (name) => `Could not reach ${name}. Try again.`,
  linked_elsewhere: (name) => `That ${name} account is already linked to another Account.`,
  already_linked: (name) => `This Account already has a ${name} account linked. Unlink it first.`,
  // simplejwt's message for a refused password sign-in (decision 16).
  inactive: () => 'No active account found with the given credentials',
  // Placeholder until #648 makes an unlinked identity sign-up.
  not_linked: (name) => `No Account is linked to this ${name} account.`,
};

/** Display names, for a callback message that arrives before (or without) the provider list. */
const PROVIDER_NAMES: Record<string, string> = {
  discord: 'Discord',
  google: 'Google',
  steam: 'Steam',
};

/** `Discord` for `discord`; an unknown id is shown as it came. */
export function providerName(provider: string): string {
  return PROVIDER_NAMES[provider] ?? provider;
}

/** The message for a callback `code` at `provider`; an unknown code reads as `provider`. */
export function oauthErrorMessage(code: string, provider: string): string {
  const message = ERROR_MESSAGES[code] ?? ERROR_MESSAGES['provider'];
  return message(providerName(provider));
}
