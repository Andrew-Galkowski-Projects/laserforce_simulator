import { oauthErrorMessage, providerName } from './oauth-messages';

describe('oauth messages', () => {
  it.each([
    ['cancelled', 'Discord sign-in was cancelled.'],
    ['expired', 'That sign-in took too long or was started in another browser. Try again.'],
    ['provider', 'Could not reach Discord. Try again.'],
    ['linked_elsewhere', 'That Discord account is already linked to another Account.'],
    ['already_linked', 'This Account already has a Discord account linked. Unlink it first.'],
    // Decision 16: the same words as a refused password sign-in.
    ['inactive', 'No active account found with the given credentials'],
  ])('maps %s to its message', (code, message) => {
    expect(oauthErrorMessage(code, 'discord')).toBe(message);
  });

  it('has no not_linked message: #648 made an unlinked identity sign-up', () => {
    expect(oauthErrorMessage('not_linked', 'discord')).toBe('Could not reach Discord. Try again.');
  });

  it('reads an unknown code as provider', () => {
    expect(oauthErrorMessage('teapot', 'google')).toBe('Could not reach Google. Try again.');
  });

  it('shows an unknown provider id as it came', () => {
    expect(providerName('myspace')).toBe('myspace');
    expect(oauthErrorMessage('cancelled', 'myspace')).toBe('myspace sign-in was cancelled.');
  });

  it('names the known providers', () => {
    expect(['discord', 'google', 'steam'].map(providerName)).toEqual([
      'Discord',
      'Google',
      'Steam',
    ]);
  });
});
