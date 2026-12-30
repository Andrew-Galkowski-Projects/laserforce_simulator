// A Live round as the person plays it: their movement, aim and Shots, and the other eleven as the
// simulator moves them. No DOM: the page feeds it keys and frames, and draws what it holds.
import { RoundLive, Side } from '../../api/rounds.models';
import { TICKS_PER_SECOND } from '../shared/clock';
import { Arena, Spot, bearing, clamp, distance, turn } from './arena';
import { DropInSettings } from './drop-in-settings';
import { LiveAction, LiveEvent, LiveFrame, LivePlayerRow } from './live-protocol';

export const TICK_SECONDS = 1 / TICKS_PER_SECOND;
/** Seconds a downed player stays down, and the first part in which nobody can tag them. */
const RESET_SECONDS = 8;
const SAFE_SECONDS = 4;
/** Seconds between Shots; a Heavy and rapid fire have their own. */
const SHOT_GAP = 0.5;
const HEAVY_SHOT_GAP = 1;
const RAPID_SHOT_GAP = 0.15;
/** Shots at a Base that capture it. */
const BASE_SHOTS = 3;
/** Nothing is seen past this many feet. */
export const SIGHT_FEET = 75;
const SPRINT = 1.45;
const SNEAK = 0.45;
/** Sprinting narrows the cone to this part of it. */
const SPRINT_CONE = 0.65;

/** What a Medic or an Ammo can give each role, as the simulator's own charts have it. */
const GIVES: Readonly<Record<string, readonly string[]>> = {
  medic: ['commander', 'heavy', 'scout', 'ammo'],
  ammo: ['commander', 'heavy', 'scout', 'medic'],
};
export const SPECIAL_NAMES: Readonly<Record<string, string>> = {
  commander: 'Nuke',
  scout: 'Rapid fire',
  medic: 'Lives for the team',
  ammo: 'Shots for the team',
};

export type SoundKind =
  'shot' | 'missile' | 'down' | 'steps' | 'resupply' | 'base' | 'hurt' | 'hit' | 'dry';

/** How many feet away each sound still reaches the person. */
const HEARD_FEET: Partial<Record<SoundKind, number>> = {
  shot: 55,
  down: 60,
  steps: 20,
  resupply: 32,
  missile: 90,
  base: 200,
};

/** What the Round's data says of a player: it does not change while playing. */
export interface PlayerCard {
  id: number;
  name: string;
  side: Side;
  role: string;
  maxLives: number;
  maxShots: number;
  /** `null` for a Heavy. */
  specialCost: number | null;
}

/** One of the twelve, as drawn. */
export interface Fighter extends Spot {
  card: PlayerCard;
  row: LivePlayerRow;
  heading: number;
  /** The way walked in the last tick, drawn over the next half second. */
  way: { spots: Spot[]; length: number; from: number } | null;
  /** Someone they turn to for a moment: the player they shot at or resupplied. */
  facing: { at: Spot; until: number } | null;
  stepped: number;
  /** Down for the first time in the last frame. */
  justDowned: boolean;
}

/** A Shot's line across the arena. */
export interface Beam {
  from: Spot;
  to: Spot;
  side: Side;
  at: number;
  missile: boolean;
}

/** Words that rise off a spot. */
export interface Note extends Spot {
  text: string;
  at: number;
  tone: 'plain' | 'good' | 'bad' | Side;
}

/** A sound the person heard and did not see. */
export interface Heard extends Spot {
  id: string;
  kind: SoundKind;
  at: number;
  /** 0 beside them, 1 at the edge of hearing. */
  far: number;
  /** How wrong the arrow points, in radians: the farther off, the vaguer. */
  blur: number;
}

export interface Ping extends Spot {
  label: string;
  at: number;
}

/** What the person holds down now. */
export interface Hands {
  /** -1 to 1 each way. */
  x: number;
  y: number;
  shoot: boolean;
  sprint: boolean;
  sneak: boolean;
  lock: boolean;
  /** Where they point, or `null` to keep their heading. */
  aim: Spot | null;
}

export interface GameHooks {
  /** Sends half a second of play to the simulator. */
  send: (action: LiveAction) => void;
  /** Plays a sound: `loudness` 0 to 1, `pan` -1 (left) to 1. */
  sound: (kind: SoundKind, loudness: number, pan: number) => void;
}

const middle = ([row, col]: readonly [number, number]): Spot => ({ x: col + 0.5, y: row + 0.5 });
const emptyAction = (): LiveAction => ({ path: [], shots: [] });
const capital = (word: string): string => word.charAt(0).toUpperCase() + word.slice(1);

export class DropInGame {
  readonly arena: Arena;
  readonly bases: RoundLive['bases'];
  readonly feet: number;
  /** A player's radius in squares: about a foot, never too small to see. */
  readonly body: number;
  readonly others: Fighter[] = [];
  readonly me: Fighter;
  /** The person's player when they dropped in, for the result. */
  readonly start: LivePlayerRow;

  /** Seconds into the Round. */
  time: number;
  over = false;
  beams: Beam[] = [];
  notes: Note[] = [];
  heard: Heard[] = [];
  pings: Ping[] = [];
  /** Where each enemy Shot that hit came from. */
  wounds: { angle: number; at: number }[] = [];
  /** Where each player was last in sight. */
  readonly lastSeen = new Map<number, Spot & { at: number }>();
  fired = 0;
  downs = 0;
  sprinting = false;
  /** Waiting for a called Medic or Ammo since this moment. */
  asked: number | null = null;

  private frame: LiveFrame;
  /** When the last frame came in. */
  private frameAt: number;
  private action = emptyAction();
  /** Shots sent and not answered yet, so the counter does not jump back. */
  private pendingShots = 0;
  private waiting = false;
  private nextTick: number;
  private nextShot = 0;
  private readonly baseShots = new Map<string, number>();
  private due: { at: number; event: LiveEvent }[] = [];
  private lastSquare: string;

  constructor(
    round: RoundLive,
    cards: ReadonlyMap<number, PlayerCard>,
    frame: LiveFrame,
    playerId: number,
    private readonly settings: () => DropInSettings,
    private readonly hooks: GameHooks,
    private readonly random: () => number = Math.random,
  ) {
    this.arena = new Arena(round.map.zones);
    this.bases = round.bases;
    this.feet = round.map.feet_per_square;
    this.body = clamp(1 / this.feet, 0.42, 1);
    this.time = this.nextTick = this.frameAt = frame.tick * TICK_SECONDS;
    this.frame = frame;
    let me: Fighter | null = null;
    for (const row of frame.players) {
      const card = cards.get(row.id);
      if (!card) continue;
      const fighter: Fighter = {
        ...middle(row.cell),
        card,
        row,
        heading: card.side === 'red' ? 0 : Math.PI,
        way: null,
        facing: null,
        stepped: 0,
        justDowned: false,
      };
      if (row.id === playerId) me = fighter;
      else this.others.push(fighter);
    }
    if (!me) throw new Error('That player is not in this Round.');
    this.me = me;
    this.start = me.row;
    this.lastSquare = String(me.row.cell);
  }

  // --- what the page shows -------------------------------------------------

  /** Seconds until the person's pack is back on; 0 when it is. */
  get resetLeft(): number {
    return Math.max(0, this.me.row.reset * TICK_SECONDS - (this.time - this.frameAt));
  }

  /** Whether nobody can tag the person now. */
  get safe(): boolean {
    return this.resetLeft > RESET_SECONDS - SAFE_SECONDS;
  }

  get active(): boolean {
    return this.me.row.lives > 0 && this.resetLeft === 0;
  }

  get shots(): number {
    return Math.max(0, this.me.row.shots - this.pendingShots - this.action.shots.length);
  }

  get score(): Record<Side, number> {
    const total = { red: 0, blue: 0 };
    for (const f of [this.me, ...this.others]) total[f.card.side] += f.row.score;
    return total;
  }

  /** The line that matters most: a lock on the person, an enemy nuke. */
  get warning(): string | null {
    const enemies = this.others.filter((f) => f.card.side !== this.me.card.side);
    if (enemies.some((f) => f.row.locking === this.me.row.tag)) {
      return 'Missile lock on you! Break their line of sight';
    }
    const nuke = enemies.find((f) => f.row.nuke !== null)?.row.nuke;
    return nuke == null ? null : `Enemy nuke in ${this.secondsTo(nuke)}s, tag their Commander`;
  }

  get status(): string | null {
    const { row } = this.me;
    if (row.locking) return 'Locking on, hold it';
    if (row.nuke !== null) return `Nuke in ${this.secondsTo(row.nuke)}s, don't get tagged`;
    if (this.asked !== null) return 'Resupply is on the way';
    return row.rapid ? 'Rapid fire' : null;
  }

  /** Half the sight cone, in radians. */
  get halfCone(): number {
    return ((this.settings().cone * Math.PI) / 360) * (this.sprinting ? SPRINT_CONE : 1);
  }

  /** Everyone still in the Round but the person. */
  get standing(): Fighter[] {
    return this.others.filter((f) => f.row.lives > 0);
  }

  squares(feet: number): number {
    return feet / this.feet;
  }

  sees(target: Spot): boolean {
    const { fog, near } = this.settings();
    if (!fog) return true;
    const far = distance(this.me, target);
    if (far > this.squares(SIGHT_FEET)) return false;
    const angle = bearing(this.me, target);
    const inCone =
      Math.abs(turn(angle - this.me.heading)) < this.halfCone + Math.min(0.3, 0.8 / far);
    if (!inCone && far > this.squares(near) + 0.8) return false;
    const side = { x: -Math.sin(angle) * 0.7 * this.body, y: Math.cos(angle) * 0.7 * this.body };
    return [0, 1, -1].some((k) =>
      this.arena.clear(this.me, { x: target.x + side.x * k, y: target.y + side.y * k }),
    );
  }

  // --- what the person does ------------------------------------------------

  /** Asks the Medic and the Ammo the person needs to come over. */
  callResupply(): void {
    const { card, row } = this.me;
    const givers = this.standing.filter(
      (f) => f.card.side === card.side && GIVES[f.card.role]?.includes(card.role),
    );
    if (!givers.length) return this.say('No Medic or Ammo left');
    const needed = (role: string): boolean =>
      role === 'ammo' ? row.shots < card.maxShots : row.lives < card.maxLives;
    if (!givers.some((f) => needed(f.card.role))) return this.say('Already full');
    this.action.call = true;
    this.asked = this.time;
    this.hooks.sound('resupply', 0.6, 0);
    this.say('Resupply!', 'good');
  }

  useSpecial(): void {
    const { card, row } = this.me;
    if (card.specialCost === null) return this.say('A Heavy has no special');
    if (!this.active) return this.say('Your pack is off');
    if (row.rapid || row.nuke !== null || this.action.special) return this.say('Already running');
    if (row.sp < card.specialCost) {
      return this.say(`Special needs ${card.specialCost}, you have ${row.sp}`);
    }
    this.action.special = true;
  }

  /** Marks what the person points at; teammates nearby look there. */
  ping(aim: Spot): void {
    const spot = { x: clamp(aim.x, 0, this.arena.cols), y: clamp(aim.y, 0, this.arena.rows) };
    const close = (target: Spot): boolean => distance(spot, target) < 3 * this.body;
    const fighter = this.standing.find((f) => close(f) && this.sees(f));
    const base = this.bases.find(close);
    let label = 'Look here';
    if (fighter) {
      const enemy = fighter.card.side !== this.me.card.side;
      label = `${enemy ? 'Enemy ' : ''}${capital(fighter.card.role)}`;
    } else if (base) label = 'Base';
    const { x, y } = fighter ?? base ?? spot;
    this.pings = [...this.pings.slice(-2), { x, y, label, at: this.time }];
    this.hooks.sound('hit', 0.6, 0);
    for (const f of this.standing) {
      if (f.card.side === this.me.card.side && distance(f, this.me) < this.squares(50)) {
        f.facing = { at: { x, y }, until: this.time + 1.5 };
      }
    }
  }

  /** Plays `seconds` on. It stands still while the simulator's answer is late. */
  step(seconds: number, hands: Hands): void {
    if (this.over) return;
    if (this.time + seconds >= this.nextTick) {
      if (this.waiting) return;
      this.sendTick(hands);
    }
    this.time += seconds;
    const { time } = this;
    this.beams = this.beams.filter((b) => time - b.at < 0.22);
    this.notes = this.notes.filter((n) => time - n.at < 1.1);
    this.heard = this.heard.filter((h) => time - h.at < 1.5);
    this.pings = this.pings.filter((p) => time - p.at < 6);
    this.wounds = this.wounds.filter((w) => time - w.at < 1.2);
    for (const f of this.standing) this.moveOther(f, seconds);
    this.showDue(time);
    this.moveMe(seconds, hands);
    if (hands.shoot) this.shoot();
  }

  /** Takes in the simulator's answer to the last half second. */
  receive(frame: LiveFrame): void {
    this.waiting = false;
    this.pendingShots = 0;
    this.frame = frame;
    this.frameAt = this.time;
    for (const row of frame.players) {
      const fighter =
        row.id === this.me.row.id ? this.me : this.others.find((f) => f.row.id === row.id);
      if (!fighter) continue;
      fighter.justDowned = row.reset > 0 && fighter.row.reset < row.reset;
      fighter.row = row;
      if (fighter !== this.me) fighter.way = this.wayTo(fighter, row);
    }
    if (this.asked !== null && !frame.called.length && this.time - this.asked > 0.6) {
      const came = frame.events.some(
        (e) => e.target === this.me.row.id && e.type.includes('resupply'),
      );
      if (!came) this.say('Nobody could come');
      this.asked = null;
    }
    for (const event of frame.events) {
      const mine = event.actor === this.me.row.id || event.target === this.me.row.id;
      this.due.push({ at: this.time + (mine ? 0 : this.random() * 0.35), event });
    }
    if (frame.over || this.me.row.lives <= 0) {
      this.showDue(Infinity);
      this.over = true;
    }
  }

  // --- inside a tick -------------------------------------------------------

  private sendTick(hands: Hands): void {
    if (hands.lock && !this.action.shots.length) {
      this.action.lock = this.lockTarget(hands.aim)?.row.tag ?? null;
    }
    this.pendingShots = this.action.shots.length;
    this.waiting = true;
    this.nextTick += TICK_SECONDS;
    const action = this.action;
    this.action = emptyAction();
    this.hooks.send(action);
  }

  private lockTarget(aim: Spot | null): Fighter | null {
    if (!this.me.row.missiles || !this.active) return null;
    let best: Fighter | null = null;
    let bestOff = 2.5 * this.body;
    for (const f of this.standing) {
      if (f.card.side === this.me.card.side || f.row.reset || !this.sees(f)) continue;
      const off = aim ? distance(f, aim) : (this.offLine(f)?.off ?? Infinity);
      if (off < bestOff) [best, bestOff] = [f, off];
    }
    return best;
  }

  /** How far along the person's aim a spot is, and how far off it; `null` behind them. */
  private offLine(target: Spot): { along: number; off: number } | null {
    const [cos, sin] = [Math.cos(this.me.heading), Math.sin(this.me.heading)];
    const [dx, dy] = [target.x - this.me.x, target.y - this.me.y];
    const along = dx * cos + dy * sin;
    return along > 0 ? { along, off: Math.abs(dy * cos - dx * sin) } : null;
  }

  private shoot(): void {
    if (this.time < this.nextShot || !this.active) return;
    const { card, row } = this.me;
    this.nextShot =
      this.time + (row.rapid ? RAPID_SHOT_GAP : card.role === 'heavy' ? HEAVY_SHOT_GAP : SHOT_GAP);
    if (this.shots <= 0 && card.role !== 'ammo') {
      this.hooks.sound('dry', 1, 0);
      return this.say('No shots');
    }
    this.fired++;
    this.hooks.sound('shot', 0.7, 0);
    const wall = this.arena.cast(this.me, this.me.heading, this.squares(90));
    let target: Fighter | null = null;
    let reach = wall;
    for (const f of this.standing) {
      const line = this.offLine(f);
      if (!line || line.off >= this.body || line.along >= reach + 0.5) continue;
      if (f.row.reset > SAFE_SECONDS * TICKS_PER_SECOND || !this.arena.clear(this.me, f)) continue;
      [target, reach] = [f, line.along];
    }
    const base = target ? null : this.baseInLine(wall);
    this.beams.push({
      from: { x: this.me.x, y: this.me.y },
      to: {
        x: this.me.x + Math.cos(this.me.heading) * reach,
        y: this.me.y + Math.sin(this.me.heading) * reach,
      },
      side: card.side,
      at: this.time,
      missile: false,
    });
    if (base) this.shootBase(base);
    else if (target?.card.side === card.side) this.give(target);
    else {
      this.action.shots.push(target?.row.tag ?? null);
      if (target) this.hooks.sound('hit', 0.8, 0);
    }
  }

  private give(mate: Fighter): void {
    if (GIVES[this.me.card.role]?.includes(mate.card.role) && !mate.row.reset) {
      this.action.resupply = mate.row.tag;
    } else this.say('Teammate', 'plain', mate);
  }

  /** The Base the person can capture from here, when they aim at it. A Base can sit in a wall. */
  private baseInLine(wall: number): RoundLive['bases'][number] | null {
    if (this.frame.base === null) return null;
    return (
      this.bases.find((base) => {
        const line = base.type === this.me.card.side ? null : this.offLine(base);
        return line !== null && line.off < 1.8 && line.along < wall + 2.6;
      }) ?? null
    );
  }

  /** Counts a Shot at a Base; the simulator spends them all when it is captured. */
  private shootBase(base: RoundLive['bases'][number]): void {
    const hits = (this.baseShots.get(base.type) ?? 0) + 1;
    this.baseShots.set(base.type, hits % BASE_SHOTS);
    this.hooks.sound('hit', 0.8, 0);
    if (hits >= BASE_SHOTS) this.action.base = true;
    else this.say(`Base ${hits} of ${BASE_SHOTS}`, 'good', base);
  }

  private moveMe(seconds: number, hands: Hands): void {
    if (hands.aim) this.me.heading = bearing(this.me, hands.aim);
    const push = Math.hypot(hands.x, hands.y);
    this.sprinting = hands.sprint && !hands.sneak && push > 0.1;
    if (push <= 0.1) return;
    const pace = this.sprinting ? SPRINT : hands.sneak ? SNEAK : 1;
    const step = (this.squares(this.settings().speed) * pace * seconds) / Math.max(1, push);
    const to = this.arena.walk(this.me, hands.x * step, hands.y * step);
    this.me.stepped += distance(this.me, to);
    Object.assign(this.me, to);
    const square: [number, number] = [Math.floor(to.y), Math.floor(to.x)];
    if (String(square) !== this.lastSquare) {
      this.lastSquare = String(square);
      this.action.path.push(square);
    }
    if (this.me.stepped > this.squares(4.5)) {
      this.me.stepped = 0;
      if (!hands.sneak) this.hooks.sound('steps', 0.5, 0);
    }
  }

  private wayTo(fighter: Fighter, row: LivePlayerRow): Fighter['way'] {
    const spots = [{ x: fighter.x, y: fighter.y }, ...row.path.map(middle)];
    if (!row.path.length) spots.push(middle(row.cell));
    let length = 0;
    for (let i = 1; i < spots.length; i++) length += distance(spots[i - 1], spots[i]);
    return { spots, length, from: this.time };
  }

  private moveOther(f: Fighter, seconds: number): void {
    if (!f.way) return;
    let left = f.way.length * clamp((this.time - f.way.from) / TICK_SECONDS, 0, 1);
    let ahead = f.heading;
    for (let i = 1; i < f.way.spots.length; i++) {
      const [a, b] = [f.way.spots[i - 1], f.way.spots[i]];
      const part = distance(a, b);
      if (left > part && i < f.way.spots.length - 1) {
        left -= part;
        continue;
      }
      const share = part ? clamp(left / part, 0, 1) : 1;
      f.x = a.x + (b.x - a.x) * share;
      f.y = a.y + (b.y - a.y) * share;
      if (part) ahead = bearing(a, b);
      break;
    }
    if (f.facing && f.facing.until > this.time) ahead = bearing(f, f.facing.at);
    f.heading += turn(ahead - f.heading) * Math.min(1, seconds * 9);
    if (this.time - f.way.from < TICK_SECONDS) {
      f.stepped += (f.way.length / TICK_SECONDS) * seconds;
    }
    if (f.stepped > this.squares(5)) {
      f.stepped = 0;
      this.hear('steps', f, `steps${f.row.id}`);
    }
    if (this.sees(f)) this.lastSeen.set(f.row.id, { x: f.x, y: f.y, at: this.time });
  }

  // --- what the simulator said happened ------------------------------------

  private showDue(until: number): void {
    const now = this.due.filter((d) => d.at <= until);
    this.due = this.due.filter((d) => d.at > until);
    for (const { event } of now) this.show(event);
  }

  private show(event: LiveEvent): void {
    const actor = this.fighter(event.actor);
    const target = this.fighter(event.target);
    if (!actor) return;
    const mine = actor === this.me;
    if (event.type === 'tag' || event.type === 'miss' || event.type === 'missiled') {
      if (target) this.showShot(event, actor, target);
    } else if (event.type.includes('resupply')) {
      if (target) this.showResupply(event, actor, target);
    } else if (event.type === 'base_capture') {
      const base = this.bases.find((b) => b.type === event.base_type);
      if (mine) this.say(`Base +${event.points}`, 'good');
      this.hear('base', base ?? actor, `base${event.actor}`);
    } else if (event.type === 'special') {
      if (mine) this.say(`${SPECIAL_NAMES[actor.card.role] ?? 'Special'}!`, 'good');
      this.hear('resupply', actor, `special${event.actor}`);
    } else if (!mine) return;
    else if (event.type === 'nuke_cancelled') this.say('Nuke cancelled', 'bad');
    else if (event.type === 'lock_cancelled' && event.reason !== 'shot') this.say('Lock lost');
  }

  private showShot(event: LiveEvent, actor: Fighter, target: Fighter): void {
    const missile = event.type === 'missiled';
    const mine = actor === this.me;
    if (!mine || missile) {
      const miss = event.type === 'miss';
      const wide = miss ? (this.random() < 0.5 ? -1 : 1) * (0.05 + this.random() * 0.08) : 0;
      const angle = bearing(actor, target) + wide;
      const reach = miss
        ? this.arena.cast(actor, angle, this.squares(80))
        : distance(actor, target);
      this.beams.push({
        from: { x: actor.x, y: actor.y },
        to: { x: actor.x + Math.cos(angle) * reach, y: actor.y + Math.sin(angle) * reach },
        side: actor.card.side,
        at: this.time,
        missile,
      });
      if (!mine) actor.facing = { at: { x: target.x, y: target.y }, until: this.time + 0.8 };
      this.hear(missile ? 'missile' : 'shot', actor, `shot${event.actor}`);
    }
    if (event.type === 'miss') return;
    if (target === this.me) {
      this.wounds.push({ angle: bearing(this.me, actor), at: this.time });
      this.hooks.sound('hurt', 1, 0);
    } else if (target.justDowned) this.hear('down', target, `down${target.row.id}`);
    if (!mine) return;
    if (target.justDowned && !missile) this.downs++;
    const word =
      target.row.lives <= 0
        ? 'Eliminated'
        : missile
          ? 'Missile'
          : target.justDowned
            ? 'Down'
            : 'Hit';
    this.say(`${word} +${event.points}`, this.me.card.side, target);
  }

  private showResupply(event: LiveEvent, giver: Fighter, taker: Fighter): void {
    if (giver !== this.me) {
      giver.facing = { at: { x: taker.x, y: taker.y }, until: this.time + 0.8 };
    }
    this.hear('resupply', giver, `resupply${event.actor}`);
    if (giver !== this.me && taker !== this.me) return;
    const what = event.type === 'resupply_ammo' ? 'shots' : 'lives';
    this.say(event.amount ? `+${event.amount} ${what}` : 'Lives and shots', 'good', taker);
  }

  /** A sound at a spot: an arrow when the person cannot see where it came from. */
  private hear(kind: SoundKind, from: Spot, id: string): void {
    const far = distance(this.me, from) / this.squares(HEARD_FEET[kind] ?? 50);
    if (far > 1) return;
    const pan = far === 0 ? 0 : Math.cos(bearing(this.me, from)) * 0.9;
    const muffled = this.arena.clear(this.me, from) ? 1 : 0.6;
    this.hooks.sound(kind, (1 - far * 0.85) * muffled, pan);
    if (from === this.me || this.sees(from)) return;
    const known = this.heard.find((h) => h.id === id);
    const spot = { x: from.x, y: from.y, at: this.time, far };
    if (known) Object.assign(known, spot);
    else this.heard.push({ ...spot, id, kind, blur: (this.random() - 0.5) * far * 0.7 });
  }

  /** Words over a spot; the newest takes the place of an older note there. */
  private say(text: string, tone: Note['tone'] = 'plain', over: Spot = this.me): void {
    const spot = { x: over.x, y: over.y - 2 * this.body };
    this.notes = this.notes.filter((n) => distance(n, spot) > 1.5 * this.body);
    this.notes.push({ ...spot, text, tone, at: this.time });
  }

  private fighter(id: number | null): Fighter | undefined {
    return id === this.me.row.id ? this.me : this.others.find((f) => f.row.id === id);
  }

  private secondsTo(tick: number): number {
    return Math.max(0, Math.ceil(tick * TICK_SECONDS - this.time));
  }
}
