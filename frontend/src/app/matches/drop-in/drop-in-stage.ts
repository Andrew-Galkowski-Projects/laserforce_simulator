import {
  Component,
  DestroyRef,
  ElementRef,
  afterNextRender,
  computed,
  inject,
  input,
  model,
  output,
  signal,
  viewChild,
} from '@angular/core';
import { ROLE_ICON_URLS, iconRole } from '../shared/role-icon';
import { Spot, clamp } from './arena';
import { DropInGame, Hands } from './drop-in-game';
import { DropInPainter, Stick, pull, readPalette } from './drop-in-painter';
import { COMMANDS, Command, DropInSettings, VIEW_FEET, keyLabel, keyOf } from './drop-in-settings';

/** The longest step in seconds: a slow frame plays on slowly, it does not jump. */
const LONGEST_STEP = 0.05;
/** Frames between two reads of the numbers under the arena. */
const HUD_FRAMES = 6;
/** Radians a second the arrow keys turn, for playing without a mouse. */
const TURN_SPEED = 2.8;
/** Feet across the screen that one notch of the wheel adds. */
const WHEEL_FEET = 5;
/** How far a thumb pulls before it aims, sprints and shoots. */
const AIM_PULL = 0.25;
const SHOOT_PULL = 0.7;
const SPRINT_PULL = 0.97;

/** The arena being played: the canvas, the mouse, keys and thumbs, and the numbers under it. */
@Component({
  selector: 'app-drop-in-stage',
  templateUrl: './drop-in-stage.html',
  styleUrl: './drop-in-stage.scss',
  host: {
    '(window:keydown)': 'keyDown($event)',
    '(window:keyup)': 'keyUp($event)',
    '(window:mouseup)': 'release("Mouse" + $event.button)',
    '(window:blur)': 'stopHands()',
    '(document:visibilitychange)': 'stopHands()',
  },
})
export class DropInStage {
  readonly game = input.required<DropInGame>();
  readonly settings = model.required<DropInSettings>();
  readonly paused = model(false);
  /** True while a panel over the arena has the keys. */
  readonly covered = input(false);
  /** The person pressed Leave or Escape. */
  readonly left = output<void>();
  /** Their player is out, or the Round is over. */
  readonly finished = output<void>();

  private readonly host = inject<ElementRef<HTMLElement>>(ElementRef);
  private readonly canvas = viewChild.required<ElementRef<HTMLCanvasElement>>('canvas');
  private readonly held = new Set<string>();
  /** Keys pressed since the last frame, so a click shorter than a frame still shoots. */
  private readonly tapped = new Set<string>();
  private readonly thumbs = new Map<'move' | 'aim', Stick & { id: number }>();
  private cursor: Spot | null = null;
  private painter: DropInPainter | null = null;
  private done = false;
  /** Counts up a few times a second, so the numbers follow the game. */
  private readonly beat = signal(0);

  protected readonly hud = computed(() => {
    this.beat();
    const { me, shots, score } = this.game();
    const { card, row } = me;
    const role = iconRole(card.role);
    return {
      name: card.name,
      slot: `${card.side} ${card.role}`,
      icon: role && ROLE_ICON_URLS[role],
      score,
      numbers: [
        { label: 'lives', value: String(row.lives) },
        { label: 'shots', value: card.role === 'ammo' ? '\u221e' : String(shots) },
        { label: 'shields', value: String(row.shields) },
        ...(card.role === 'commander' || card.role === 'heavy'
          ? [{ label: 'missiles', value: String(row.missiles) }]
          : []),
        ...(card.specialCost === null
          ? []
          : [{ label: 'special', value: `${row.sp}/${card.specialCost}` }]),
        { label: 'your score', value: row.score.toLocaleString('en-US') },
      ],
    };
  });

  protected readonly clock = computed(() => {
    this.beat();
    const left = Math.max(0, Math.ceil(900 - this.game().time));
    return `${Math.floor(left / 60)}:${String(left % 60).padStart(2, '0')}`;
  });

  /** Buttons for the commands a thumb needs, with their key. */
  protected readonly buttons = computed(() =>
    (
      [
        ['resupply', 'Resupply'],
        ['special', 'Special'],
        ['ping', 'Ping'],
      ] as const
    ).map(([command, label]) => ({
      command,
      label: `${label} (${keyLabel(this.settings().keys[command])})`,
    })),
  );

  constructor() {
    const destroyed = inject(DestroyRef);
    afterNextRender(() => {
      const canvas = this.canvas().nativeElement;
      const context = canvas.getContext('2d');
      if (!context) return;
      const painter = new DropInPainter(
        context,
        this.game(),
        this.settings,
        readPalette(canvas),
        getComputedStyle(canvas).fontFamily || 'monospace',
        typeof matchMedia === 'function' && matchMedia('(prefers-reduced-motion: reduce)').matches,
      );
      this.painter = painter;
      const fit = (): void =>
        painter.resize(canvas.clientWidth, canvas.clientHeight, Math.min(2, devicePixelRatio || 1));
      fit();
      const resized = new ResizeObserver(fit);
      resized.observe(canvas);
      canvas.focus({ preventScroll: true });
      this.host.nativeElement.scrollIntoView?.({ block: 'nearest' });
      let before = performance.now();
      let frames = 0;
      const next = (now: number): void => {
        this.frame(Math.min(LONGEST_STEP, (now - before) / 1000));
        before = now;
        if (++frames % HUD_FRAMES === 0) this.beat.update((n) => n + 1);
        asked = requestAnimationFrame(next);
      };
      let asked = requestAnimationFrame(next);
      destroyed.onDestroy(() => {
        cancelAnimationFrame(asked);
        resized.disconnect();
      });
    });
  }

  /** Plays and draws one frame. */
  private frame(seconds: number): void {
    const game = this.game();
    const { painter } = this;
    if (!painter) return;
    // A shared game goes on without the person: a panel only takes their hands off it.
    const still = this.paused() || this.covered();
    if (still && game.shared) this.letGo();
    if ((!still || game.shared) && !game.over) {
      this.turnWithKeys(game, seconds);
      painter.follow(this.cursor, seconds);
      game.step(seconds, this.hands(painter));
      this.tapped.clear();
    }
    const pauseKey = keyLabel(this.settings().keys.pause);
    painter.draw({
      cursor: this.cursor,
      sticks: [...this.thumbs.values()],
      banner:
        this.paused() && !this.covered() ? `Paused. Click or press ${pauseKey} to go on` : null,
    });
    if (game.over && !this.done) {
      this.done = true;
      this.finished.emit();
    }
  }

  private hands(painter: DropInPainter): Hands {
    const on = (command: Command): boolean => this.held.has(this.settings().keys[command]);
    const move = this.thumbs.get('move');
    const aim = this.thumbs.get('aim');
    const me = this.game().me;
    const pulled = aim ? Math.hypot(aim.dx, aim.dy) : 0;
    let pointed = this.cursor && painter.toWorld(this.cursor);
    if (aim && pulled > AIM_PULL) pointed = { x: me.x + aim.dx * 20, y: me.y + aim.dy * 20 };
    return {
      x: move?.dx ?? Number(on('right')) - Number(on('left')),
      y: move?.dy ?? Number(on('down')) - Number(on('up')),
      shoot:
        on('shoot') ||
        this.tapped.has(this.settings().keys.shoot) ||
        pulled > SHOOT_PULL ||
        (this.held.has('Space') && !this.bound('Space')),
      sprint: on('sprint') || (!!move && !aim && Math.hypot(move.dx, move.dy) > SPRINT_PULL),
      sneak: on('sneak'),
      lock: on('lock'),
      aim: pointed,
    };
  }

  private turnWithKeys(game: DropInGame, seconds: number): void {
    const on = (key: string): number => Number(this.held.has(key) && !this.bound(key));
    const way = on('ArrowRight') - on('ArrowLeft');
    if (!way) return;
    this.cursor = null;
    game.me.heading += way * TURN_SPEED * seconds;
  }

  private bound(key: string): boolean {
    return Object.values(this.settings().keys).includes(key);
  }

  // --- keys and mouse buttons ----------------------------------------------

  protected keyDown(event: KeyboardEvent): void {
    if (this.covered() || event.metaKey || event.altKey) return;
    const on = event.target instanceof Element ? event.target.closest('button, a, input') : null;
    const key = keyOf(event);
    if (on && (key === 'Space' || key === 'Enter' || on instanceof HTMLInputElement)) return;
    if (key === 'Escape') return this.left.emit();
    if (this.bound(key) || key === 'Space' || key.startsWith('Arrow')) event.preventDefault();
    if (!event.repeat) this.press(key);
  }

  protected keyUp(event: KeyboardEvent): void {
    this.release(keyOf(event));
  }

  private press(key: string): void {
    if (this.held.has(key)) return;
    this.held.add(key);
    this.tapped.add(key);
    const { keys } = this.settings();
    const found = COMMANDS.find(({ command }) => keys[command] === key);
    if (found) this.command(found.command);
  }

  protected release(key: string): void {
    this.held.delete(key);
  }

  /** The commands that happen once a press; the rest are held. */
  protected command(command: Command): void {
    if (command === 'pause') {
      if (!this.game().shared) this.paused.update((paused) => !paused);
      return;
    }
    if (this.paused() || this.covered()) return;
    const game = this.game();
    if (command === 'resupply') game.callResupply();
    else if (command === 'special') game.useSpecial();
    else if (command === 'ping') game.ping(this.pointedAt(game));
  }

  /** A button did a command: the keys go back to the arena. */
  protected tap(command: Command): void {
    this.command(command);
    this.canvas().nativeElement.focus({ preventScroll: true });
  }

  private pointedAt(game: DropInGame): Spot {
    if (this.cursor && this.painter) return this.painter.toWorld(this.cursor);
    const { me } = game;
    const reach = game.squares(14);
    return { x: me.x + Math.cos(me.heading) * reach, y: me.y + Math.sin(me.heading) * reach };
  }

  /** The window lost the keys: nothing stays held, and the game waits. */
  protected stopHands(): void {
    this.letGo();
    if (!this.done && !this.game().shared) this.paused.set(true);
  }

  private letGo(): void {
    this.held.clear();
    this.tapped.clear();
    this.thumbs.clear();
  }

  // --- the pointer ---------------------------------------------------------

  protected pointerDown(event: PointerEvent): void {
    const canvas = this.canvas().nativeElement;
    canvas.focus({ preventScroll: true });
    if (this.paused()) return this.paused.set(false);
    const at = this.spot(event);
    if (event.pointerType !== 'touch') {
      this.cursor = at;
      return;
    }
    this.cursor = null;
    canvas.setPointerCapture(event.pointerId);
    const side = at.x < canvas.clientWidth / 2 ? 'move' : 'aim';
    this.thumbs.set(side, { ...at, dx: 0, dy: 0, id: event.pointerId });
  }

  /** Every mouse button is a key, so any of them can be bound. */
  protected mouseDown(event: MouseEvent): void {
    if (event.button === 1) event.preventDefault();
    if (!this.paused() && !this.thumbs.size) this.press(`Mouse${event.button}`);
  }

  protected pointerMove(event: PointerEvent): void {
    const at = this.spot(event);
    if (event.pointerType !== 'touch') {
      this.cursor = at;
      return;
    }
    for (const [side, stick] of this.thumbs) {
      if (stick.id === event.pointerId) {
        this.thumbs.set(side, { ...pull(stick, at), id: stick.id });
      }
    }
  }

  protected pointerUp(event: PointerEvent): void {
    for (const [side, stick] of this.thumbs) {
      if (stick.id === event.pointerId) this.thumbs.delete(side);
    }
  }

  /** The wheel zooms. */
  protected wheel(event: WheelEvent): void {
    event.preventDefault();
    const step = Math.sign(event.deltaY) * WHEEL_FEET;
    this.settings.update((s) => ({ ...s, view: clamp(s.view + step, ...VIEW_FEET) }));
  }

  private spot(event: PointerEvent): Spot {
    const box = this.canvas().nativeElement.getBoundingClientRect();
    return {
      x: clamp(event.clientX - box.left, 0, box.width),
      y: clamp(event.clientY - box.top, 0, box.height),
    };
  }
}
