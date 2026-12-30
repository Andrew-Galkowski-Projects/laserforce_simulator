// How Drop in feels: the person's own settings and keys, kept in this browser.

export type Command =
  | 'up'
  | 'left'
  | 'down'
  | 'right'
  | 'shoot'
  | 'sprint'
  | 'sneak'
  | 'resupply'
  | 'special'
  | 'lock'
  | 'ping'
  | 'pause';

/** Each command's name in Settings, in the order it lists them. */
export const COMMANDS: readonly { command: Command; label: string }[] = [
  { command: 'up', label: 'Move up' },
  { command: 'left', label: 'Move left' },
  { command: 'down', label: 'Move down' },
  { command: 'right', label: 'Move right' },
  { command: 'shoot', label: 'Shoot' },
  { command: 'sprint', label: 'Sprint' },
  { command: 'sneak', label: 'Sneak' },
  { command: 'resupply', label: 'Request resupply' },
  { command: 'special', label: 'Use special' },
  { command: 'lock', label: 'Missile lock (hold)' },
  { command: 'ping', label: 'Ping' },
  { command: 'pause', label: 'Pause' },
];

/** A `KeyboardEvent.code` with the left and right modifiers merged, or `Mouse0` to `Mouse4`. */
export type Keys = Record<Command, string>;

export interface DropInSettings {
  /** The sight cone, in degrees. */
  cone: number;
  /** Seen all round within this many feet. */
  near: number;
  /** Running speed, in feet a second. */
  speed: number;
  /** How many feet fit across the screen. */
  view: number;
  /** How far the camera sits toward the cursor, in percent. */
  lead: number;
  arrows: boolean;
  audio: boolean;
  fog: boolean;
  keys: Keys;
}

/** The least and most `view` can be. */
export const VIEW_FEET = [30, 110] as const;

/** Z sneaks, not Ctrl: a browser closes the tab on Ctrl+W. */
export const DEFAULT_SETTINGS: DropInSettings = {
  cone: 150,
  near: 3,
  speed: 9,
  view: 60,
  lead: 40,
  arrows: true,
  audio: true,
  fog: true,
  keys: {
    up: 'KeyW',
    left: 'KeyA',
    down: 'KeyS',
    right: 'KeyD',
    shoot: 'Mouse0',
    sprint: 'Shift',
    sneak: 'KeyZ',
    resupply: 'KeyE',
    special: 'KeyQ',
    lock: 'Mouse2',
    ping: 'KeyF',
    pause: 'KeyP',
  },
};

const STORE = 'lf-drop-in';

export function loadSettings(): DropInSettings {
  try {
    const saved = JSON.parse(localStorage.getItem(STORE) ?? '{}') as Partial<DropInSettings>;
    return { ...DEFAULT_SETTINGS, ...saved, keys: { ...DEFAULT_SETTINGS.keys, ...saved.keys } };
  } catch {
    return DEFAULT_SETTINGS;
  }
}

export function saveSettings(settings: DropInSettings): void {
  try {
    localStorage.setItem(STORE, JSON.stringify(settings));
  } catch {
    // A browser that keeps nothing still plays; the settings last until the page closes.
  }
}

/** The key an event names, as `Keys` holds it. */
export function keyOf(event: KeyboardEvent): string {
  return event.code.replace(/^(Shift|Control|Alt)(Left|Right)$/, '$1');
}

const MOUSE = ['Left click', 'Middle click', 'Right click'];

/** A key's name on a button: `KeyW` is W. */
export function keyLabel(key: string): string {
  if (key.startsWith('Mouse')) return MOUSE[Number(key.slice(5))] ?? key;
  return key
    .replace(/^(Key|Digit)/, '')
    .replace(/^Arrow/, 'Arrow ')
    .replace('Control', 'Ctrl');
}

/** `keys` with `command` on `key`; a key already in use swaps places. */
export function rebind(keys: Keys, command: Command, key: string): Keys {
  const next = { ...keys, [command]: key };
  const holder = COMMANDS.find((c) => c.command !== command && keys[c.command] === key);
  if (holder) next[holder.command] = keys[command];
  return next;
}
