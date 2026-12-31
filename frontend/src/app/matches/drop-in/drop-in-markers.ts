// One player on the Drop in canvas: the pack, and round it what the Playback map's markers show
// (RV-07): lives on the left, shots on the right, missiles and the special under them. Drawn in
// body lengths: the caller has moved the canvas to the player and scaled it to their body.
import { MAX_SP, gaugeColour, lapColour, parseRgb } from '../playback/playback-map/playback-gauges';
import { iconRole, tintedRoleIcon } from '../shared/role-icon';
import { DropInGame, Fighter } from './drop-in-game';
import type { Palette } from './drop-in-painter';

const FULL_TURN = Math.PI * 2;
const TOP = -Math.PI / 2;
const SHIELD_RING = 1.28;
const GAUGE_RING = 1.68;
const GAUGE_WIDTH = 0.24;
/** Each gauge starts just beside the bottom and sweeps up its side, as on the Playback map. */
const LIVES_FROM = 0.55 * Math.PI;
const SHOTS_FROM = 0.45 * Math.PI;
const GAUGE_SWEEP = 0.9 * Math.PI;
/** Seconds each flash lasts. */
const FLASH_SECONDS = { tag: 0.3, shield: 0.25, down: 0.4, up: 0.4, supplied: 0.5 } as const;

export class MarkerPainter {
  constructor(
    private readonly g: CanvasRenderingContext2D,
    private readonly game: DropInGame,
    private readonly palette: Palette,
  ) {}

  /** `size` is the body's radius in pixels: the lines never get thinner than they can be seen. */
  draw(fighter: Fighter, size: number): void {
    const { g, game, palette } = this;
    const off = game.isDown(fighter);
    const own = fighter.card.side === game.me.card.side;
    const colour = palette[fighter.card.side];
    this.disc(0.2, 0.3, 1.05, palette.shadow);
    g.save();
    g.rotate(fighter.heading);
    g.fillStyle = off ? palette.off : colour;
    g.fillRect(0.6, -0.22, 1.25, 0.44);
    g.restore();
    // A pack that is off is dark; the rim lights up again once a Shot can tag its wearer.
    const barred = !own && fighter.row.barred === 'chased';
    const lit = !barred && (!off || (!own && game.canTag(fighter)));
    this.disc(0, 0, 1.02, lit ? colour : palette.off);
    this.disc(0, 0, 0.8, off ? palette.void : palette.ink);
    const role = iconRole(fighter.card.role);
    const icon = role && tintedRoleIcon(role, colour);
    if (icon) {
      g.save();
      g.globalAlpha *= off ? 0.55 : 1;
      g.drawImage(icon, -0.62, -0.62, 1.24, 1.24);
      g.restore();
    }
    if (off && own) this.drawDown(fighter);
    else if (!off) this.drawShields(fighter);
    if (own) {
      g.save();
      g.globalAlpha *= off ? 0.5 : 1;
      this.drawGauges(fighter, size);
      g.restore();
    }
    if (barred) this.drawBarred();
    this.drawFlash(fighter);
  }

  /** The person followed them, so a Shot passes: a broken ring, there after they are up too. */
  private drawBarred(): void {
    this.g.lineCap = 'butt';
    for (let i = 0; i < 6; i++) {
      this.ring(GAUGE_RING, (i * FULL_TURN) / 6, FULL_TURN / 12, this.palette.warn, 0.2);
    }
  }

  /** The time down as a clock that closes: grey while nobody can tag them, then amber. */
  private drawDown(fighter: Fighter): void {
    const { g, game, palette } = this;
    const share = game.downShare(fighter);
    const [middle, width] = [1.04, 0.52];
    g.lineCap = 'butt';
    this.ring(middle, TOP, FULL_TURN, palette.off, width);
    this.ring(middle, TOP, FULL_TURN * share, share < 0.5 ? palette.soft : palette.warn, width);
    // Where the safe half ends.
    g.fillStyle = palette.ink;
    g.fillRect(-0.06, middle - width / 2, 0.12, width);
  }

  /** One slice a shield; the person's own ring is there even with one. */
  private drawShields(fighter: Fighter): void {
    const { game, palette } = this;
    const most = game.maxShields(fighter);
    const me = fighter === game.me;
    if (most < 2 && !me) return;
    const colour = me ? palette.you : palette.ink;
    const left = game.shieldsOf(fighter);
    const step = FULL_TURN / most;
    const gap = most > 1 ? 0.3 : 0;
    this.g.lineCap = 'butt';
    for (let i = 0; i < most; i++) {
      const from = TOP + i * step + gap / 2;
      this.ring(SHIELD_RING, from, step - gap, i < left ? colour : palette.track, 0.14);
    }
  }

  private drawGauges(fighter: Fighter, size: number): void {
    const { g, palette } = this;
    const { card, row } = fighter;
    const width = Math.max(GAUGE_WIDTH, 3 / size);
    const share = (value: number, most: number): number =>
      most > 0 ? Math.min(1, Math.max(0, value / most)) : 0;
    g.lineCap = 'butt';
    const gauge = (from: number, way: 1 | -1, level: number): void => {
      this.ring(GAUGE_RING, from, way * GAUGE_SWEEP, palette.track, width);
      if (level > 0) {
        this.ring(GAUGE_RING, from, way * GAUGE_SWEEP * level, this.levelColour(level), width);
      }
    };
    const shots = fighter === this.game.me ? this.game.shots : row.shots;
    gauge(LIVES_FROM, 1, share(row.lives, card.maxLives));
    // An Ammo never runs out.
    gauge(SHOTS_FROM, -1, card.role === 'ammo' ? 1 : share(shots, card.maxShots));
    let under = GAUGE_RING + 0.42;
    if (card.maxMissiles > 0) {
      for (let i = 0; i < card.maxMissiles; i++) {
        const lit = i < row.missiles;
        const x = (i - (card.maxMissiles - 1) / 2) * 0.42;
        this.disc(x, under, 0.14, lit ? palette.missile : palette.track);
      }
      under += 0.36;
    }
    if (card.specialCost !== null) this.drawSpecial(fighter, card.specialCost, under, size);
  }

  /** The special bar: a lap for each special banked; stripes while one runs. */
  private drawSpecial(fighter: Fighter, cost: number, top: number, size: number): void {
    const { g, game, palette } = this;
    const { row } = fighter;
    const width = 2.6;
    const height = Math.max(0.3, 4 / size);
    const left = -width / 2;
    if (row.rapid || row.nuke !== null) {
      g.fillStyle = palette.track;
      g.fillRect(left, top, width, height);
      const share = row.nuke === null ? 1 : (game.fuse ?? 1);
      this.stripes(left, top, width * share, height, palette[fighter.card.side]);
      return;
    }
    const sp = Math.min(row.sp, MAX_SP);
    const lap = Math.floor(sp / cost);
    const laps = [palette['lap-1'], palette['lap-2'], palette['lap-3']];
    g.fillStyle = lap > 0 ? lapColour(lap - 1, laps) : palette.track;
    g.fillRect(left, top, width, height);
    g.fillStyle = lapColour(lap, laps);
    g.fillRect(left, top, (width * (sp % cost)) / cost, height);
    if (lap > 0) {
      g.strokeStyle = palette.ink;
      g.lineWidth = Math.max(0.07, 1 / size);
      g.strokeRect(left, top, width, height);
    }
  }

  private stripes(x: number, y: number, width: number, height: number, colour: string): void {
    const { g, palette } = this;
    g.save();
    g.beginPath();
    g.rect(x, y, width, height);
    g.clip();
    g.fillStyle = colour;
    g.fillRect(x, y, width, height);
    g.fillStyle = palette.ink;
    const stripe = height * 1.4;
    const shift = (this.game.time * stripe * 4) % (stripe * 2);
    for (let at = x - stripe * 2 + shift; at < x + width + stripe; at += stripe * 2) {
      g.beginPath();
      g.moveTo(at, y + height);
      g.lineTo(at + stripe, y + height);
      g.lineTo(at + stripe + height, y);
      g.lineTo(at + height, y);
      g.closePath();
      g.fill();
    }
    g.restore();
  }

  /** The pack lights up for a moment when something happens to it. */
  private drawFlash(fighter: Fighter): void {
    const { g, game, palette } = this;
    if (!fighter.flash) return;
    const { kind, at } = fighter.flash;
    const age = (game.time - at) / FLASH_SECONDS[kind];
    if (age < 0 || age >= 1) return;
    const colour = {
      tag: palette.ink,
      shield: palette.warn,
      down: palette[fighter.card.side],
      up: palette.you,
      supplied: palette.resupply,
    }[kind];
    g.save();
    g.globalAlpha *= 1 - age;
    // Going down blinks twice before the pack stays dark.
    if (kind !== 'down' || age % 0.5 < 0.25) this.disc(0, 0, 1.15, colour);
    this.ring(1.2 + age * (kind === 'shield' ? 0.8 : 1.8), 0, FULL_TURN, colour, 0.3);
    g.restore();
  }

  private levelColour(level: number): string {
    const { palette } = this;
    const [full, mid, low] = [palette.full, palette.mid, palette.low].map(parseRgb);
    return full && mid && low ? gaugeColour(level, full, mid, low) : palette.full;
  }

  private ring(radius: number, from: number, sweep: number, colour: string, width: number): void {
    const { g } = this;
    g.strokeStyle = colour;
    g.lineWidth = width;
    g.beginPath();
    g.arc(0, 0, radius, from, from + sweep, sweep < 0);
    g.stroke();
  }

  private disc(x: number, y: number, radius: number, colour: string): void {
    this.g.fillStyle = colour;
    this.g.beginPath();
    this.g.arc(x, y, radius, 0, FULL_TURN);
    this.g.fill();
  }
}
