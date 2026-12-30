// Draws a DropInGame on a canvas: the arena, what the person sees of it, and the marks on top.
import { Spot, bearing, clamp, distance } from './arena';
import { DropInGame, Fighter, Heard, Note, SIGHT_FEET, SoundKind } from './drop-in-game';
import { MarkerPainter } from './drop-in-markers';
import { DropInSettings } from './drop-in-settings';

const FULL_TURN = Math.PI * 2;
/** Pixels a square on the arena's own picture, and the most it may be across. */
const SQUARE_PX = 16;
const PICTURE_PX = 2400;
/** Seconds a player last seen stays marked. */
const GHOST_SECONDS = 4;
/** Seconds a hit shows on the crosshair. */
const MARK_SECONDS = 0.3;
/** A nuke: seconds its light, its shaking, its wave and its words last. */
const BLAST_LIGHT = 0.7;
const BLAST_SHAKE = 0.7;
const BLAST_WAVE = 1.1;
const BLAST_WORDS = 2;

const COLOURS = [
  'void',
  'floor',
  'floor-lit',
  'wall-lit',
  'edge',
  'edge-lit',
  'fleck-1',
  'fleck-2',
  'fleck-3',
  'fleck-4',
  'shadow',
  'ink',
  'red',
  'blue',
  'you',
  'off',
  'hurt',
  'warn',
  'missile',
  'steps',
  'resupply',
  'soft',
  'track',
  'full',
  'mid',
  'low',
  'lap-1',
  'lap-2',
  'lap-3',
] as const;
type Colour = (typeof COLOURS)[number];
export type Palette = Record<Colour, string>;

/** The `--lf-arena-*` tokens as canvas colours. */
export function readPalette(element: Element): Palette {
  const style = getComputedStyle(element);
  return Object.fromEntries(
    COLOURS.map((name) => [name, style.getPropertyValue(`--lf-arena-${name}`).trim()]),
  ) as Palette;
}

const HEARD: Partial<Record<SoundKind, { name: string; colour: Colour }>> = {
  shot: { name: 'Shot', colour: 'ink' },
  down: { name: 'Pack down', colour: 'warn' },
  steps: { name: 'Footsteps', colour: 'steps' },
  resupply: { name: 'Resupply', colour: 'resupply' },
  missile: { name: 'Missile', colour: 'missile' },
  base: { name: 'Base taken', colour: 'you' },
};
const TONES: Record<Note['tone'], Colour> = {
  plain: 'ink',
  good: 'you',
  bad: 'hurt',
  red: 'red',
  blue: 'blue',
};

/** A thumb on a touch screen: where it landed and how far it pulls, -1 to 1 each way. */
export interface Stick extends Spot {
  dx: number;
  dy: number;
}

/** What the page adds to the game: its cursor, thumbs and pause. */
export interface View {
  /** In canvas pixels; `null` on a touch screen or before the first move. */
  cursor: Spot | null;
  sticks: Stick[];
  /** Words across the middle, such as the paused line. */
  banner: string | null;
}

export class DropInPainter {
  private readonly dim: HTMLCanvasElement;
  private readonly lit: HTMLCanvasElement;
  private width = 1;
  private height = 1;
  private ratio = 1;
  /** Pixels a square. */
  private scale = 1;
  private readonly camera: Spot;
  private readonly lead: Spot = { x: 0, y: 0 };
  private readonly markers: MarkerPainter;

  constructor(
    private readonly g: CanvasRenderingContext2D,
    private readonly game: DropInGame,
    private readonly settings: () => DropInSettings,
    private readonly palette: Palette,
    private readonly font: string,
    /** The person asked their system for less motion: no shaking, a softer flash. */
    private readonly calm = false,
  ) {
    this.markers = new MarkerPainter(g, game, palette);
    this.camera = { x: game.me.x, y: game.me.y };
    this.dim = this.picture(false);
    this.lit = this.picture(true);
  }

  resize(width: number, height: number, ratio: number): void {
    [this.width, this.height, this.ratio] = [Math.max(1, width), Math.max(1, height), ratio];
    this.g.canvas.width = this.width * ratio;
    this.g.canvas.height = this.height * ratio;
  }

  toWorld(spot: Spot): Spot {
    return {
      x: this.camera.x + (spot.x - this.width / 2) / this.scale,
      y: this.camera.y + (spot.y - this.height / 2) / this.scale,
    };
  }

  private toScreen(spot: Spot): Spot {
    return {
      x: this.width / 2 + (spot.x - this.camera.x) * this.scale,
      y: this.height / 2 + (spot.y - this.camera.y) * this.scale,
    };
  }

  /** Sets the camera `lead` of the way from the person to the cursor. */
  follow(cursor: Spot | null, seconds: number): void {
    const { me } = this.game;
    const { view, lead } = this.settings();
    this.scale = Math.max(this.width, this.height * 1.3) / this.game.squares(view);
    const share = lead / 100;
    const want = { x: 0, y: 0 };
    if (cursor) {
      const pull = share / (1 - share) / this.scale;
      want.x = (clamp(cursor.x, 0, this.width) - this.width / 2) * pull;
      want.y = (clamp(cursor.y, 0, this.height) - this.height / 2) * pull;
    } else {
      const reach = (Math.min(this.width, this.height) / this.scale) * share * 0.6;
      want.x = Math.cos(me.heading) * reach;
      want.y = Math.sin(me.heading) * reach;
    }
    const ease = 1 - Math.exp(-7 * seconds);
    this.lead.x += (want.x - this.lead.x) * ease;
    this.lead.y += (want.y - this.lead.y) * ease;
    this.camera.x = me.x + this.lead.x;
    this.camera.y = me.y + this.lead.y;
  }

  draw(view: View): void {
    const { g, game, palette } = this;
    const { arena, me } = game;
    const { fog } = this.settings();
    g.setTransform(this.ratio, 0, 0, this.ratio, 0, 0);
    g.globalAlpha = 1;
    g.fillStyle = palette.void;
    g.fillRect(0, 0, this.width, this.height);
    g.save();
    g.translate(this.width / 2, this.height / 2);
    g.scale(this.scale, this.scale);
    const shake = this.shake();
    g.translate(shake.x - this.camera.x, shake.y - this.camera.y);
    g.drawImage(this.dim, 0, 0, arena.cols, arena.rows);
    g.globalAlpha = 0.35;
    this.drawBases();
    g.globalAlpha = 1;
    if (fog) this.drawGhosts();
    g.save();
    if (fog) {
      this.sightPath();
      g.clip();
    }
    g.drawImage(this.lit, 0, 0, arena.cols, arena.rows);
    if (fog) this.drawDusk();
    this.drawBases();
    for (const fighter of game.standing) {
      if (!game.sees(fighter)) continue;
      this.drawFighter(fighter);
      if (me.row.locking === fighter.row.tag) this.drawLock(fighter);
    }
    this.drawBeams();
    g.restore();
    this.drawFighter(me);
    this.drawWave();
    g.restore();
    this.drawMarks(view);
  }

  // --- the arena -----------------------------------------------------------

  /** The arena's floor and walls, drawn once. */
  private picture(lit: boolean): HTMLCanvasElement {
    const { arena } = this.game;
    const { palette } = this;
    const px = Math.min(SQUARE_PX, PICTURE_PX / Math.max(arena.cols, arena.rows));
    const canvas = document.createElement('canvas');
    canvas.width = Math.round(arena.cols * px);
    canvas.height = Math.round(arena.rows * px);
    const x = canvas.getContext('2d');
    if (!x) return canvas;
    x.fillStyle = lit ? palette['floor-lit'] : palette.floor;
    x.fillRect(0, 0, canvas.width, canvas.height);
    this.flecks(x, lit);
    const walls: [number, number][] = [];
    for (let row = 0; row < arena.rows; row++) {
      for (let col = 0; col < arena.cols; col++) if (arena.wall(row, col)) walls.push([row, col]);
    }
    x.fillStyle = palette.shadow;
    for (const [row, col] of walls) x.fillRect((col + 0.3) * px, (row + 0.45) * px, px, px);
    x.fillStyle = lit ? palette['wall-lit'] : palette.void;
    for (const [row, col] of walls) x.fillRect(col * px, row * px, px + 0.5, px + 0.5);
    x.strokeStyle = lit ? palette['edge-lit'] : palette.edge;
    x.lineWidth = lit ? 3 : 2;
    x.beginPath();
    const edge = (row: number, col: number, toRow: number, toCol: number): void => {
      x.moveTo(col * px, row * px);
      x.lineTo(toCol * px, toRow * px);
    };
    for (const [row, col] of walls) {
      if (!arena.wall(row - 1, col)) edge(row, col, row, col + 1);
      if (!arena.wall(row + 1, col)) edge(row + 1, col, row + 1, col + 1);
      if (!arena.wall(row, col - 1)) edge(row, col, row + 1, col);
      if (!arena.wall(row, col + 1)) edge(row, col + 1, row + 1, col + 1);
    }
    x.stroke();
    return canvas;
  }

  /** The blacklight carpet: the same flecks every time. */
  private flecks(x: CanvasRenderingContext2D, lit: boolean): void {
    const { palette } = this;
    const colours = [
      palette['fleck-1'],
      palette['fleck-2'],
      palette['fleck-3'],
      palette['fleck-4'],
    ];
    let seed = 7;
    const next = (): number => (seed = (seed * 16807) % 2147483647) / 2147483647;
    x.globalAlpha = lit ? 0.5 : 0.1;
    for (let i = 0; i < 2600; i++) {
      x.fillStyle = colours[i % colours.length];
      x.save();
      x.translate(next() * x.canvas.width, next() * x.canvas.height);
      x.rotate(next() * 3);
      x.fillRect(0, 0, 4 + next() * 9, 2);
      x.restore();
    }
    x.globalAlpha = 1;
  }

  /** The outline of what the person can see: the cone, and a little all round. */
  private sightPath(): void {
    const { g, game } = this;
    const { arena, me } = game;
    const half = game.halfCone;
    const far = game.squares(SIGHT_FEET);
    const near = game.squares(this.settings().near);
    const to = (angle: number, reach: number): void => {
      // A little into the wall, so its lit edge shows.
      const d = reach ? Math.min(reach, arena.cast(me, angle, reach) + 0.45) : 0;
      g.lineTo(me.x + Math.cos(angle) * d, me.y + Math.sin(angle) * d);
    };
    g.beginPath();
    const rays = Math.ceil((half * 2) / 0.005);
    for (let i = 0; i <= rays; i++) to(me.heading - half + (i / rays) * 2 * half, far);
    const rest = FULL_TURN - 2 * half;
    const around = Math.max(1, Math.ceil(rest / 0.06));
    for (let i = 0; i <= around; i++) to(me.heading + half + (i / around) * rest, near);
    g.closePath();
  }

  /** Sight fades with distance. */
  private drawDusk(): void {
    const { g, game, palette } = this;
    const { me, arena } = game;
    const fade = g.createRadialGradient(
      me.x,
      me.y,
      game.squares(8),
      me.x,
      me.y,
      game.squares(SIGHT_FEET),
    );
    fade.addColorStop(0, `color-mix(in srgb, ${palette.void} 0%, transparent)`);
    fade.addColorStop(1, `color-mix(in srgb, ${palette.void} 85%, transparent)`);
    g.fillStyle = fade;
    g.fillRect(0, 0, arena.cols, arena.rows);
  }

  private drawBases(): void {
    const { g, palette } = this;
    const size = this.game.body;
    for (const base of this.game.bases) {
      g.save();
      g.translate(base.x, base.y);
      g.rotate(Math.PI / 4);
      g.fillStyle =
        base.type === 'red' ? palette.red : base.type === 'blue' ? palette.blue : palette.you;
      g.fillRect(-size, -size, 2 * size, 2 * size);
      g.strokeStyle = palette.ink;
      g.lineWidth = 0.18 * size;
      g.strokeRect(-size, -size, 2 * size, 2 * size);
      g.restore();
    }
  }

  // --- the players ---------------------------------------------------------

  private drawFighter(fighter: Fighter): void {
    const { g, game } = this;
    g.save();
    g.translate(fighter.x, fighter.y);
    g.scale(game.body, game.body);
    this.markers.draw(fighter, game.body * this.scale);
    g.restore();
  }

  // --- a nuke going off ----------------------------------------------------

  /** Seconds since the last nuke went off; `null` once the Round is over. */
  private blastAge(): number | null {
    const { blast, over, time } = this.game;
    return blast && !over ? time - blast.at : null;
  }

  private shake(): Spot {
    const age = this.blastAge();
    if (age === null || age > BLAST_SHAKE || this.calm) return { x: 0, y: 0 };
    const reach = (16 * (1 - age / BLAST_SHAKE) ** 2) / this.scale;
    return { x: Math.sin(age * 71) * reach, y: Math.cos(age * 57) * reach };
  }

  /** A ring that runs out from the Commander over the whole arena, through walls and dark. */
  private drawWave(): void {
    const { g, game, palette } = this;
    const age = this.blastAge();
    if (age === null || !game.blast || age > BLAST_WAVE) return;
    const share = age / BLAST_WAVE;
    g.save();
    g.globalAlpha = 1 - share;
    g.beginPath();
    const reach = Math.hypot(game.arena.cols, game.arena.rows);
    g.arc(game.blast.x, game.blast.y, 1 + share * reach, 0, FULL_TURN);
    g.strokeStyle = palette[game.blast.side];
    g.lineWidth = 3.5;
    g.stroke();
    g.strokeStyle = palette.ink;
    g.lineWidth = 1;
    g.stroke();
    g.restore();
  }

  private drawBlast(): void {
    const { g, game, palette } = this;
    const age = this.blastAge();
    if (age === null || !game.blast || age > BLAST_WORDS) return;
    const { side, lost } = game.blast;
    if (age < BLAST_LIGHT) {
      const light = (1 - age / BLAST_LIGHT) * (this.calm ? 0.25 : 0.65);
      g.globalAlpha = light;
      g.fillStyle = age < 0.08 && !this.calm ? palette.ink : palette[side];
      g.fillRect(0, 0, this.width, this.height);
      g.globalAlpha = 1;
    }
    const alpha = clamp((BLAST_WORDS - age) / 0.6, 0, 1);
    const [x, y] = [this.width / 2, this.height * 0.26];
    this.words(`${side === 'red' ? 'Red' : 'Blue'} nuke`, x, y, palette[side], 44, alpha);
    if (lost) {
      this.words(
        `You lost ${lost} ${lost === 1 ? 'life' : 'lives'}`,
        x,
        y + 42,
        palette.ink,
        20,
        alpha,
      );
    }
  }

  private disc(x: number, y: number, radius: number, colour: string): void {
    this.g.fillStyle = colour;
    this.g.beginPath();
    this.g.arc(x, y, radius, 0, FULL_TURN);
    this.g.fill();
  }

  private dashedRing(at: Spot, radius: number, colour: string, turned = 0): void {
    const { g } = this;
    g.strokeStyle = colour;
    g.lineWidth = 0.12 * radius;
    g.setLineDash([0.45 * radius, 0.3 * radius]);
    g.beginPath();
    g.arc(at.x, at.y, radius, turned, turned + FULL_TURN);
    g.stroke();
    g.setLineDash([]);
  }

  private drawLock(target: Fighter): void {
    this.dashedRing(target, 1.9 * this.game.body, this.palette.missile, this.game.time * 4);
  }

  /** Where someone was a moment ago. */
  private drawGhosts(): void {
    const { g, game, palette } = this;
    for (const fighter of game.standing) {
      const last = game.lastSeen.get(fighter.row.id);
      const age = last ? game.time - last.at : Infinity;
      if (!last || age > GHOST_SECONDS || age < 0.05) continue;
      g.globalAlpha = (1 - age / GHOST_SECONDS) * 0.8;
      this.dashedRing(last, 1.1 * game.body, palette[fighter.card.side]);
      g.globalAlpha = 1;
    }
  }

  private drawBeams(): void {
    const { g, game, palette } = this;
    g.lineCap = 'round';
    for (const beam of game.beams) {
      const width = game.body * (beam.missile ? 2.4 : 1);
      g.globalAlpha = clamp(1 - (game.time - beam.at) / 0.22, 0, 1);
      g.strokeStyle = beam.missile ? palette.missile : palette[beam.side];
      g.lineWidth = 0.42 * width;
      g.beginPath();
      g.moveTo(beam.from.x, beam.from.y);
      g.lineTo(beam.to.x, beam.to.y);
      g.stroke();
      g.strokeStyle = palette.ink;
      g.lineWidth = 0.13 * width;
      g.stroke();
    }
    g.globalAlpha = 1;
  }

  // --- on top, in pixels ---------------------------------------------------

  private drawMarks(view: View): void {
    const { g, game, palette } = this;
    const me = this.toScreen(game.me);
    const ring = Math.min(this.width, this.height) * 0.3;
    this.drawBlast();
    const { arrows, fog } = this.settings();
    if (arrows && fog) this.drawHeard(me, ring);
    for (const wound of game.wounds) {
      g.globalAlpha = clamp(1 - (game.time - wound.at) / 1.2, 0, 1);
      g.strokeStyle = palette.hurt;
      g.lineWidth = 12;
      g.lineCap = 'round';
      g.beginPath();
      g.arc(me.x, me.y, ring * 0.62, wound.angle - 0.45, wound.angle + 0.45);
      g.stroke();
    }
    g.globalAlpha = 1;
    for (const note of game.notes) {
      const age = game.time - note.at;
      const at = this.toScreen(note);
      const alpha = clamp(1.6 - age * 1.5, 0, 1);
      this.words(note.text, at.x, at.y - age * 28, palette[TONES[note.tone]], 16, alpha);
    }
    this.drawPings();
    this.drawCrosshair(view.cursor ?? this.ahead(me, ring * 0.8));
    this.drawDownWords(me);
    this.drawStatus(view.banner);
    this.drawMiniMap();
    for (const stick of view.sticks) this.drawStick(stick);
  }

  private ahead(from: Spot, reach: number): Spot {
    const { heading } = this.game.me;
    return { x: from.x + Math.cos(heading) * reach, y: from.y + Math.sin(heading) * reach };
  }

  /** An arrow at the rim for each sound out of sight, named unless names would overlap. */
  private drawHeard(me: Spot, ring: number): void {
    const { game, palette } = this;
    const named: Spot[] = [];
    const nearest = [...game.heard].sort((a, b) => a.far - b.far);
    for (const heard of nearest) {
      const look = HEARD[heard.kind];
      if (!look || game.sees(heard)) continue;
      const angle = bearing(game.me, heard) + heard.blur;
      const at = {
        x: clamp(me.x + Math.cos(angle) * ring, 46, this.width - 46),
        y: clamp(me.y + Math.sin(angle) * ring, 40, this.height - 44),
      };
      const alpha = this.heardAlpha(heard);
      this.drawArrow(at, angle, palette[look.colour], 20 - heard.far * 9, alpha);
      const word = { x: at.x, y: at.y + (Math.sin(angle) < -0.3 ? -26 : 26) };
      const taken = named.some((n) => Math.abs(n.x - word.x) < 80 && Math.abs(n.y - word.y) < 17);
      if (taken) continue;
      named.push(word);
      this.words(look.name, word.x, word.y, palette[look.colour], 14, alpha);
    }
  }

  private heardAlpha(heard: Heard): number {
    const age = this.game.time - heard.at;
    return clamp((1.5 - age) / 0.8, 0, 1) * (1 - heard.far * 0.45);
  }

  private drawArrow(at: Spot, angle: number, colour: string, size: number, alpha: number): void {
    const { g } = this;
    g.save();
    g.translate(at.x, at.y);
    g.rotate(angle);
    g.globalAlpha = alpha;
    g.fillStyle = colour;
    g.strokeStyle = this.palette.void;
    g.lineWidth = 3;
    g.beginPath();
    g.moveTo(size, 0);
    g.lineTo(-size * 0.7, -size * 0.95);
    g.lineTo(-size * 0.25, 0);
    g.lineTo(-size * 0.7, size * 0.95);
    g.closePath();
    g.stroke();
    g.fill();
    g.restore();
  }

  private drawPings(): void {
    const { g, game, palette } = this;
    for (const ping of game.pings) {
      const age = game.time - ping.at;
      const spot = this.toScreen(ping);
      const x = clamp(spot.x, 50, this.width - 50);
      const y = clamp(spot.y, 40, this.height - 50);
      const beat = (age % 1.2) / 1.2;
      const alpha = clamp(6 - age, 0, 1);
      g.globalAlpha = alpha * (1 - beat);
      g.strokeStyle = palette.you;
      g.lineWidth = 3;
      g.beginPath();
      g.arc(x, y, 10 + beat * 26, 0, FULL_TURN);
      g.stroke();
      g.globalAlpha = alpha;
      g.fillStyle = palette.you;
      g.beginPath();
      g.moveTo(x, y);
      g.lineTo(x - 9, y - 16);
      g.lineTo(x + 9, y - 16);
      g.closePath();
      g.fill();
      this.words(ping.label, x, y - 28, palette.ink, 15, alpha);
    }
  }

  /** The crosshair: red on someone a Shot would tag, dim on someone it would not, and a cross
   * over it for what the last Shot did. */
  private drawCrosshair({ x, y }: Spot): void {
    const { g, game, palette } = this;
    const { aimed, mark } = game;
    const on = aimed !== null && game.canTag(aimed);
    const gap = on ? 4 : 6;
    g.globalAlpha = game.active && (on || !aimed) ? 1 : 0.4;
    g.strokeStyle = on ? palette.hurt : palette.you;
    g.lineWidth = on ? 3.5 : 2.5;
    g.lineCap = 'round';
    g.beginPath();
    for (const [u, v] of [
      [1, 0],
      [-1, 0],
      [0, 1],
      [0, -1],
    ]) {
      g.moveTo(x + u * gap, y + v * gap);
      g.lineTo(x + u * (gap + 8), y + v * (gap + 8));
    }
    g.stroke();
    if (game.active && game.loaded < 1) {
      g.globalAlpha = 0.7;
      g.lineWidth = 2;
      g.beginPath();
      g.arc(x, y, 19, -Math.PI / 2, -Math.PI / 2 + FULL_TURN * game.loaded);
      g.stroke();
    }
    const age = mark ? (game.time - mark.at) / MARK_SECONDS : 1;
    if (mark && age < 1) {
      const colours = {
        tag: palette.hurt,
        shield: palette.warn,
        blocked: palette.soft,
        missile: palette.missile,
      };
      const reach = mark.kind === 'blocked' ? 11 : 24 - age * 6;
      g.globalAlpha = 1 - age * age;
      for (const [colour, width] of [
        [palette.void, 8],
        [colours[mark.kind], 4.5],
      ] as const) {
        g.strokeStyle = colour;
        g.lineWidth = width;
        g.beginPath();
        for (const [u, v] of [
          [1, 1],
          [-1, 1],
          [1, -1],
          [-1, -1],
        ]) {
          g.moveTo(x + u * 6, y + v * 6);
          g.lineTo(x + u * reach, y + v * reach);
        }
        g.stroke();
      }
    }
    g.globalAlpha = 1;
  }

  /** What a phaser's screen says while its pack is off: down, and by whom. No seconds: the clock
   * on the player closes as the time runs out. */
  private drawDownWords(me: Spot): void {
    const { game, palette } = this;
    if (!game.isDown(game.me)) return;
    const y = me.y + 3.2 * game.body * this.scale + 14;
    this.words('DOWN', me.x, y, game.safe ? palette.ink : palette.warn, 26);
    if (game.downedBy) this.words(game.downedBy, me.x, y + 25, palette.warn, 16);
  }

  /** The lines at the top: the person's pack, what they are doing, and a warning. */
  private drawStatus(banner: string | null): void {
    const { game, palette } = this;
    const middle = this.width / 2;
    // On a narrow screen the lines go under the small map.
    let y = this.width < 720 ? this.miniMapSize().height + 40 : 34;
    if (game.status) {
      this.words(game.status, middle, y, palette.you, 17);
      y += 28;
    }
    if (game.warning) {
      this.words(game.warning, middle, y, palette.missile, 19);
      y += 24;
    }
    if (game.fuse !== null) this.drawFuse(middle, y);
    if (banner) this.words(banner, middle, this.height * 0.42, palette.ink, 20);
  }

  /** A nuke's fuse, burning down. */
  private drawFuse(middle: number, y: number): void {
    const { g, game, palette } = this;
    const width = Math.min(260, this.width * 0.5);
    g.fillStyle = palette.track;
    g.fillRect(middle - width / 2, y - 4, width, 8);
    g.fillStyle = palette.missile;
    const left = width * (1 - (game.fuse ?? 0));
    g.fillRect(middle - left / 2, y - 4, left, 8);
  }

  private miniMapSize(): { width: number; height: number; scale: number } {
    const { cols, rows } = this.game.arena;
    const scale = Math.min(Math.min(190, this.width * 0.34) / cols, (this.height * 0.4) / rows);
    return { width: cols * scale, height: rows * scale, scale };
  }

  /** The arena the person knows by heart; only they and their pings are on it. */
  private drawMiniMap(): void {
    const { g, game, palette } = this;
    const { width, height, scale } = this.miniMapSize();
    const at = 12;
    const me = { x: at + game.me.x * scale, y: at + game.me.y * scale };
    g.globalAlpha = 0.9;
    g.drawImage(this.dim, at, at, width, height);
    g.strokeStyle = palette.edge;
    g.lineWidth = 1;
    g.strokeRect(at, at, width, height);
    g.globalAlpha = 0.35;
    g.fillStyle = palette.you;
    g.beginPath();
    g.moveTo(me.x, me.y);
    g.arc(me.x, me.y, 18, game.me.heading - game.halfCone, game.me.heading + game.halfCone);
    g.fill();
    g.globalAlpha = 1;
    this.disc(me.x, me.y, 3.5, palette.you);
    for (const ping of game.pings) {
      this.disc(at + ping.x * scale, at + ping.y * scale, 4, palette.you);
    }
  }

  private drawStick(stick: Stick): void {
    const { g, palette } = this;
    g.globalAlpha = 0.45;
    g.strokeStyle = palette.ink;
    g.lineWidth = 3;
    g.beginPath();
    g.arc(stick.x, stick.y, 50, 0, FULL_TURN);
    g.stroke();
    this.disc(stick.x + stick.dx * 50, stick.y + stick.dy * 50, 22, palette.ink);
    g.globalAlpha = 1;
  }

  /** Outlined words, broken in two when the canvas is too narrow for them. */
  private words(text: string, x: number, y: number, colour: string, size: number, alpha = 1): void {
    const { g } = this;
    g.globalAlpha = alpha;
    g.font = `600 ${size}px ${this.font}`;
    g.textAlign = 'center';
    g.textBaseline = 'middle';
    g.lineWidth = 4;
    g.lineJoin = 'round';
    g.strokeStyle = this.palette.void;
    g.fillStyle = colour;
    const all = text.split(' ');
    const lines =
      g.measureText(text).width > this.width - 24 && all.length > 1
        ? [
            all.slice(0, Math.ceil(all.length / 2)).join(' '),
            all.slice(Math.ceil(all.length / 2)).join(' '),
          ]
        : [text];
    lines.forEach((line, i) => {
      g.strokeText(line, x, y + i * size * 1.25);
      g.fillText(line, x, y + i * size * 1.25);
    });
    g.globalAlpha = 1;
  }
}

/** How far a thumb pulls from where it landed, 1 at 50 pixels. */
export function pull(stick: Stick, to: Spot): Stick {
  const far = Math.max(50, distance(stick, to));
  return { ...stick, dx: (to.x - stick.x) / far, dy: (to.y - stick.y) / far };
}
