import {
  DEFAULT_SETTINGS,
  keyLabel,
  keyOf,
  loadSettings,
  rebind,
  saveSettings,
} from './drop-in-settings';

describe('Drop in settings', () => {
  beforeEach(() => localStorage.clear());

  it('keeps what was saved and fills in what was not', () => {
    localStorage.setItem('lf-drop-in', JSON.stringify({ cone: 200, keys: { ping: 'KeyG' } }));
    const settings = loadSettings();
    expect(settings.cone).toBe(200);
    expect(settings.keys.ping).toBe('KeyG');
    expect(settings.keys.sneak).toBe('KeyZ');
    saveSettings({ ...settings, cone: 90 });
    expect(loadSettings().cone).toBe(90);
  });

  it('starts from the defaults when the store is broken', () => {
    localStorage.setItem('lf-drop-in', '{');
    expect(loadSettings()).toEqual(DEFAULT_SETTINGS);
  });

  it('swaps places with the command that had the key', () => {
    const keys = rebind(DEFAULT_SETTINGS.keys, 'ping', 'KeyE');
    expect(keys.ping).toBe('KeyE');
    expect(keys.resupply).toBe('KeyF');
  });

  it('names keys as the keyboard does', () => {
    expect(keyOf(new KeyboardEvent('keydown', { code: 'ControlLeft' }))).toBe('Control');
    expect(['KeyW', 'Mouse2', 'Control', 'ArrowUp'].map(keyLabel)).toEqual([
      'W',
      'Right click',
      'Ctrl',
      'Arrow Up',
    ]);
  });
});
