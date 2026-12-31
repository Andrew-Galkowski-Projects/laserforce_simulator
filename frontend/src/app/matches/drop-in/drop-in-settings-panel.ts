import { Component, model, output, signal } from '@angular/core';
import {
  COMMANDS,
  Command,
  DEFAULT_SETTINGS,
  DropInSettings,
  VIEW_FEET,
  keyLabel,
  keyOf,
  rebind,
} from './drop-in-settings';

type Dial = 'cone' | 'near' | 'speed' | 'view' | 'lead';
type Switch = 'arrows' | 'audio' | 'fog';

const DIALS: readonly {
  name: Dial;
  label: string;
  unit: string;
  min: number;
  max: number;
  step: number;
}[] = [
  { name: 'cone', label: 'Sight cone', unit: '\u00b0', min: 90, max: 270, step: 10 },
  { name: 'near', label: 'See all round within', unit: ' ft', min: 0, max: 12, step: 1 },
  { name: 'speed', label: 'Run speed', unit: ' ft/s', min: 4, max: 14, step: 1 },
  {
    name: 'view',
    label: 'Width of view',
    unit: ' ft',
    min: VIEW_FEET[0],
    max: VIEW_FEET[1],
    step: 5,
  },
  { name: 'lead', label: 'Camera reaches toward cursor', unit: '%', min: 0, max: 50, step: 5 },
];
const SWITCHES: readonly { name: Switch; label: string }[] = [
  { name: 'arrows', label: "Arrows for sounds you can't see" },
  { name: 'audio', label: 'Play sounds' },
  { name: 'fog', label: 'Fog of war' },
];

/** Drop in's settings: how it feels, and which key does what. */
@Component({
  selector: 'app-drop-in-settings-panel',
  templateUrl: './drop-in-settings-panel.html',
  styleUrl: './drop-in-settings-panel.scss',
  host: {
    '(window:keydown)': 'keyDown($event)',
    '(window:mousedown)': 'mouseDown($event)',
    '(window:contextmenu)': 'menu($event)',
  },
})
export class DropInSettingsPanel {
  readonly settings = model.required<DropInSettings>();
  readonly closed = output<void>();

  protected readonly dials = DIALS;
  protected readonly switches = SWITCHES;
  protected readonly commands = COMMANDS;
  protected readonly keyLabel = keyLabel;
  /** The command waiting for its new key. */
  protected readonly waiting = signal<Command | null>(null);
  /** The mouse button just bound also clicks what is under it: that click is not a new wait. */
  private boundByMouse = false;

  protected change<K extends keyof DropInSettings>(name: K, value: DropInSettings[K]): void {
    this.settings.update((settings) => ({ ...settings, [name]: value }));
  }

  protected reset(): void {
    this.waiting.set(null);
    this.settings.set(DEFAULT_SETTINGS);
  }

  protected wait(command: Command): void {
    if (this.boundByMouse) this.boundByMouse = false;
    else this.waiting.set(command);
  }

  protected keyDown(event: KeyboardEvent): void {
    if (this.waiting()) {
      event.preventDefault();
      if (event.code === 'Escape') this.waiting.set(null);
      else this.bind(keyOf(event));
    } else if (event.code === 'Escape') this.closed.emit();
  }

  protected mouseDown(event: MouseEvent): void {
    this.boundByMouse = false;
    if (!this.waiting()) return;
    event.preventDefault();
    this.bind(`Mouse${event.button}`);
    this.boundByMouse =
      event.button === 0 && event.target instanceof Element && !!event.target.closest('.dp-key');
  }

  protected menu(event: Event): void {
    if (event.target instanceof Element && event.target.closest('.dp-key')) event.preventDefault();
  }

  private bind(key: string): void {
    const command = this.waiting();
    if (!command) return;
    this.waiting.set(null);
    this.change('keys', rebind(this.settings().keys, command, key));
  }
}
