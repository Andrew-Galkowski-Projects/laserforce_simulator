// A Live round as the person plays it: their movement, aim and Shots, and the other eleven as the
// simulator moves them. No DOM: the page feeds it keys and frames, and draws what it holds.
import { LiveSetup, Side } from '../../api/rounds.models';
import { TICKS_PER_SECOND } from '../shared/clock';
import { Arena, Spot, bearing, clamp, distance, turn } from './arena';
import { DropInSettings } from './drop-in-settings';
import { LiveAction, LiveEvent, LiveFrame, LivePlayerRow, LiveSpot, Square } from './live-protocol';

export const TICK_SECONDS = 1 / TICKS_PER_SECOND;
/** A shared game (LIVE-08): seconds between two messages to the server. */
const PART_SECONDS = 0.1;
/** A shared game: how far the clocks, and the person's spot, may part before the server's counts. */
const CLOCK_SLACK = 0.3;
const STRAY_FEET = 14;
/** Seconds a person's reported spot is good for. */
const SPOT_SECONDS = 0.6;
/** The sound of each thing the server says was heard. */
const HEARD_KINDS: Readonly<Record<string, SoundKind>> = {
  steps: 'steps',
  tag: 'shot',
  miss: 'shot',
  resupply_lives: 'resupply',
  resupply_ammo: 'resupply',
  missiled: 'missile',
};
/** Seconds a downed player stays down, and the first part in which nobody can tag them. */
const RESET_SECONDS = 8;
const SAFE_SECONDS = 4;
/** Seconds between Shots; a Heavy and rapid fire have their own. */
const SHOT_GAP = 0.5;
const HEAVY_SHOT_GAP = 1;
const RAPID_SHOT_GAP = 0.15;
/** How far off the aim still tags: a cone this wide, and never less than so many bodies. */
const AIM_CONE = (3 * Math.PI) / 180;
const AIM_BODIES = 1.3;
/** Seconds after the aim left someone in which a Shot still tags them, and how far off it may be. */
const AIM_LINGER = 0.15;
const LINGER_BODIES = 2.5;
/** Seconds between two beeps while the aim is on someone the person can tag. */
const AIM_BEEP = 0.5;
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
/** Shields a Shot takes and shields worn, by role, as `role_constants.py` has them. */
const POWER: Readonly<Record<string, number>> = { commander: 2, heavy: 3 };
const SHIELDS: Readonly<Record<string, number>> = { commander: 3, heavy: 3 };
export const SPECIAL_NAMES: Readonly<Record<string, string>> = {
  commander: 'Nuke',
  scout: 'Rapid fire',
  medic: 'Lives for the team',
  ammo: 'Shots for the team',
};

export type SoundKind =
  | 'shot'
  | 'tag'
  | 'shield'
  | 'blocked'
  | 'dry'
  | 'aim'
  | 'hurt'
  | 'down'
  | 'up'
  | 'steps'
  | 'resupply'
  | 'special'
  | 'locked'
  | 'missile'
  | 'basehit'
  | 'base'
  | 'fuse'
  | 'nuke'
  | 'cancel';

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
  /** 0 for a role without missiles. */
  maxMissiles: number;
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
  /** The server does not say where they are: out of sight in a shared game. */
  hidden: boolean;
  /** Another person's own spot, newer than the last tick. */
  spot: { x: number; y: number; heading: number; at: number } | null;
  /** Someone they turn to for a moment: the player they shot at or resupplied. */
  facing: { at: Spot; until: number } | null;
  stepped: number;
  /** Down for the first time in the last frame. */
  justDowned: boolean;
  /** What just happened to their pack, for a moment's light on it. */
  flash: { kind: FlashKind; at: number } | null;
}

/** The Follow rule: they walked ten feet along a downed player's Trail. */
const CHASED = 'You followed them';

export type FlashKind = 'tag' | 'shield' | 'down' | 'up' | 'supplied';

/** What the person's last Shot did, for the crosshair. */
export interface HitMark {
  kind: 'tag' | 'shield' | 'blocked' | 'missile';
  at: number;
}

/** A tag shown at the click, until the simulator's answer confirms it. */
interface Claim {
  target: Fighter;
  down: boolean;
  /** The message it went in; `null` while it waits. */
  sent: number | null;
}

/** A nuke that went off. */
export interface Blast extends Spot {
  side: Side;
  at: number;
  /** Lives it took from the person. */
  lost: number;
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
  /** Sends a stretch of play to the simulator, numbered from 1. */
  send: (action: LiveAction, number: number) => void;
  /**
   * Only in a shared game (LIVE-08): sends where the person is. The game then runs on the
   * server's clock: it never waits for an answer and sends every tenth of a second.
   */
  at?: (x: number, y: number, heading: number) => void;
  /** Plays a sound: `loudness` 0 to 1, `pan` -1 (left) to 1. A fuse burns `seconds`. */
  sound: (kind: SoundKind, loudness: number, pan: number, seconds?: number) => void;
}

const middle = ([row, col]: readonly [number, number]): Spot => ({ x: col + 0.5, y: row + 0.5 });
const emptyAction = (): LiveAction => ({ path: [], shots: [] });
/** A nuke going off is a second `special` of its Commander, the one that scores. */
const isDetonation = (event: LiveEvent): boolean => event.type === 'special' && event.points > 0;
const capital = (word: string): string => word.charAt(0).toUpperCase() + word.slice(1);

export class DropInGame {
  readonly arena: Arena;
  readonly bases: LiveSetup['bases'];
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
  mark: HitMark | null = null;
  blast: Blast | null = null;
  /** The enemy the person's Shot would meet now, whether it can tag them or not. */
  aimed: Fighter | null = null;
  /** What put the person down, while they are. */
  downedBy: string | null = null;
  /** Waiting for a called Medic or Ammo since this moment. */
  asked: number | null = null;

  private frame: LiveFrame;
  /** When the last frame came in. */
  private frameAt: number;
  private action = emptyAction();
  /** Shots sent and not answered yet, by message, so the counter does not jump back. */
  private pending: { sent: number; shots: number }[] = [];
  /** The number of the last message. */
  private sent = 0;
  private lockSent: string | null = null;
  private waiting = false;
  private nextTick: number;
  private nextShot = 0;
  /** A click made while the last Shot reloads: it fires as soon as it can. */
  private clicked = false;
  private wasShooting = false;
  private claims: Claim[] = [];
  /** The last enemy the aim was on that a Shot could tag. */
  private lastAim: { target: Fighter; at: number } | null = null;
  private nextBeep = 0;
  /** When each burning nuke was lit, by its Commander. */
  private readonly lit = new Map<number, number>();
  private wasDown: boolean;
  private readonly baseShots = new Map<string, number>();
  private due: { at: number; event: LiveEvent }[] = [];
  private lastSquare: string;

  constructor(
    round: LiveSetup,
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
        ...middle(row.cell ?? [-1, -1]),
        hidden: !row.cell,
        spot: null,
        card,
        row,
        heading: card.side === 'red' ? 0 : Math.PI,
        way: null,
        facing: null,
        stepped: 0,
        justDowned: false,
        flash: null,
      };
      if (row.id === playerId) me = fighter;
      else this.others.push(fighter);
    }
    if (!me) throw new Error('That player is not in this Round.');
    this.me = me;
    this.start = me.row;
    this.lastSquare = String(me.row.cell);
    this.wasDown = me.row.reset > 0;
  }

  /** Whether others play too, on a server's clock: nobody can pause it. */
  get shared(): boolean {
    return this.hooks.at !== undefined;
  }

  // --- what the page shows -------------------------------------------------

  /** Seconds until the person's pack is back on; 0 when it is. */
  get resetLeft(): number {
    return this.downLeft(this.me);
  }

  /** Seconds until a player's pack is back on; 0 when it is. */
  private downLeft(f: Fighter): number {
    return Math.max(0, f.row.reset * TICK_SECONDS - (this.time - this.frameAt));
  }

  /** How much of their time down is over, 0 to 1; 1 for an Active player. */
  downShare(f: Fighter): number {
    return this.claimed(f) ? 0 : clamp(1 - this.downLeft(f) / RESET_SECONDS, 0, 1);
  }

  isDown(f: Fighter): boolean {
    return this.claimed(f) || this.downLeft(f) > 0;
  }

  /** Whether the person's Shot would tag them now. */
  canTag(f: Fighter): boolean {
    return (
      f.card.side !== this.me.card.side &&
      f.row.lives > 0 &&
      !this.barredFrom(f) &&
      !this.claimed(f) &&
      f.row.reset <= SAFE_SECONDS * TICKS_PER_SECOND
    );
  }

  /** The rule that keeps the person from tagging them, with what they did since the last frame. */
  barredFrom(f: Fighter): LivePlayerRow['barred'] {
    const { barred } = f.row;
    const { base, resupply } = this.action;
    const hitAnother = base || resupply || this.claims.some((c) => c.target !== f);
    return barred === 'last' && hitAnother ? null : barred;
  }

  maxShields(f: Fighter): number {
    return SHIELDS[f.card.role] ?? 1;
  }

  /** Their shields, less the person's Shots the simulator has not answered yet. */
  shieldsOf(f: Fighter): number {
    const hits = this.claims.filter((c) => c.target === f && !c.down).length;
    return Math.max(0, f.row.shields - hits * this.power);
  }

  /** How far the first burning nuke is, 0 to 1; `null` without one. */
  get fuse(): number | null {
    const burning = [this.me, ...this.others].find((f) => f.row.nuke !== null);
    const lit = burning && this.lit.get(burning.row.id);
    if (!burning?.row.nuke || lit === undefined) return null;
    const ends = burning.row.nuke * TICK_SECONDS;
    return clamp((this.time - lit) / Math.max(TICK_SECONDS, ends - lit), 0, 1);
  }

  /** How far the next Shot has loaded, 0 to 1. */
  get loaded(): number {
    return clamp(1 - (this.nextShot - this.time) / this.shotGap, 0, 1);
  }

  private get shotGap(): number {
    const { card, row } = this.me;
    return row.rapid ? RAPID_SHOT_GAP : card.role === 'heavy' ? HEAVY_SHOT_GAP : SHOT_GAP;
  }

  private get power(): number {
    return POWER[this.me.card.role] ?? 1;
  }

  /** Whether a Shot the simulator has not answered yet put them down. */
  private claimed(f: Fighter): boolean {
    return this.claims.some((c) => c.target === f && c.down);
  }

  /** Whether nobody can tag the person now. */
  get safe(): boolean {
    return this.resetLeft > RESET_SECONDS - SAFE_SECONDS;
  }

  get active(): boolean {
    return this.me.row.lives > 0 && this.resetLeft === 0;
  }

  get shots(): number {
    const pending = this.pending.reduce((sum, p) => sum + p.shots, 0);
    return Math.max(0, this.me.row.shots - pending - this.action.shots.length);
  }

  get score(): Record<Side, number> {
    const total = { red: 0, blue: 0 };
    for (const f of [this.me, ...this.others]) total[f.card.side] += f.row.score;
    return total;
  }

  /** The person's MVP score for the whole Round, once it ended for them. */
  get mvp(): number | null {
    return this.frame.mvp;
  }

  /** The line that matters most: a lock on the person, an enemy nuke. */
  get warning(): string | null {
    const enemies = this.others.filter((f) => f.card.side !== this.me.card.side);
    if (enemies.some((f) => f.row.locking === this.me.row.tag)) {
      return 'Missile lock on you! Break their line of sight';
    }
    const nuke = enemies.some((f) => f.row.nuke !== null);
    return nuke ? 'Enemy nuke incoming, tag their Commander' : null;
  }

  get status(): string | null {
    const { row } = this.me;
    if (row.locking) return 'Locking on, hold it';
    if (row.nuke !== null) return "Nuke charging, don't get tagged";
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

  sees(target: Spot | Fighter): boolean {
    if ('hidden' in target && target.hidden) return false;
    const { fog, near } = this.settings();
    if (!fog) return true;
    const far = distance(this.me, target);
    if (far > this.squares(SIGHT_FEET)) return false;
    const angle = bearing(this.me, target);
    const inCone =
      Math.abs(turn(angle - this.me.heading)) < this.halfCone + Math.min(0.3, 0.8 / far);
    if (!inCone && far > this.squares(near) + 0.8) return false;
    return this.inView(target);
  }

  /** Whether no wall hides all of a player standing at `target`. */
  private inView(target: Spot): boolean {
    const angle = bearing(this.me, target);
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
    this.hooks.sound('basehit', 0.6, 0);
    for (const f of this.standing) {
      if (f.card.side === this.me.card.side && distance(f, this.me) < this.squares(50)) {
        f.facing = { at: { x, y }, until: this.time + 1.5 };
      }
    }
  }

  /** Plays `seconds` on. It stands still while the simulator's answer is late. */
  step(seconds: number, hands: Hands): void {
    if (this.over) return;
    this.clicked ||= hands.shoot && !this.wasShooting;
    this.wasShooting = hands.shoot;
    if (this.time + seconds >= this.nextTick) {
      if (this.waiting) return;
      this.sendPart(hands);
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
    this.comeUp();
    this.takeAim();
    if (hands.shoot || this.clicked) this.shoot();
  }

  /** Takes in the simulator's answer, which counts every message up to number `answered`. */
  receive(frame: LiveFrame, answered = this.sent): void {
    this.waiting = false;
    this.pending = this.pending.filter((p) => p.sent > answered);
    this.frame = frame;
    if (this.shared) this.followServer(frame);
    this.frameAt = this.time;
    const livesBefore = this.me.row.lives;
    for (const row of frame.players) {
      const fighter =
        row.id === this.me.row.id ? this.me : this.others.find((f) => f.row.id === row.id);
      if (!fighter) continue;
      const before = fighter.row;
      fighter.justDowned = row.reset > 0 && before.reset < row.reset;
      fighter.row = row;
      if (fighter !== this.me) {
        this.showWay(fighter, row);
        if (fighter.justDowned && !this.claimed(fighter)) this.light(fighter, 'down');
      }
      this.noteNuke(row);
      const locked = (row.locking === this.me.row.tag || fighter === this.me) && row.locking;
      if (locked && locked !== before.locking) this.hooks.sound('locked', 0.9, 0);
    }
    this.settleClaims(frame.events, answered);
    if (this.asked !== null && !frame.called.length && this.time - this.asked > 0.6) {
      const came = frame.events.some(
        (e) => e.target === this.me.row.id && e.type.includes('resupply'),
      );
      if (!came) this.say('Nobody could come');
      this.asked = null;
    }
    for (const event of frame.events) {
      const mine = event.actor === this.me.row.id || event.target === this.me.row.id;
      const now = mine || event.type === 'special' || event.type === 'nuke_cancelled';
      this.due.push({ at: this.time + (now ? 0 : this.random() * 0.35), event });
      if (isDetonation(event)) this.detonate(event, livesBefore - this.me.row.lives);
    }
    for (const { type, cell } of frame.heard ?? []) {
      const kind = HEARD_KINDS[type];
      if (kind) this.hear(kind, middle(cell), `${type}${cell}`, true);
    }
    if (frame.over || this.me.row.lives <= 0) {
      this.showDue(Infinity);
      this.over = true;
    }
  }

  /** Where other people are now, between two ticks of a shared game. */
  place(spots: readonly LiveSpot[]): void {
    for (const [id, x, y, heading] of spots) {
      const fighter = this.others.find((f) => f.row.id === id);
      if (!fighter) continue;
      fighter.spot = { x, y, heading, at: this.time };
      if (fighter.hidden) Object.assign(fighter, { x, y, heading, hidden: false });
    }
  }

  // --- inside a tick -------------------------------------------------------

  /** The server's clock and its word on where the person stands win. */
  private followServer(frame: LiveFrame): void {
    const late = frame.tick * TICK_SECONDS - this.time;
    if (Math.abs(late) > CLOCK_SLACK) {
      this.time += late;
      this.nextTick = Math.min(this.nextTick, this.time + PART_SECONDS);
      this.nextShot = Math.min(this.nextShot, this.time + HEAVY_SHOT_GAP);
      this.nextBeep = Math.min(this.nextBeep, this.time + AIM_BEEP);
    }
    const cell = frame.players.find((row) => row.id === this.me.row.id)?.cell;
    if (!cell) return;
    const spot = middle(cell);
    if (distance(spot, this.me) > Math.max(2, this.squares(STRAY_FEET))) {
      Object.assign(this.me, spot);
      this.lastSquare = String(cell);
      this.action.path = [];
    }
  }

  /** A burning fuse sounds once, for as long as it burns. */
  private noteNuke(row: LivePlayerRow): void {
    if (row.nuke === null) {
      this.lit.delete(row.id);
    } else if (!this.lit.has(row.id)) {
      this.lit.set(row.id, this.time);
      const left = row.nuke * TICK_SECONDS - this.time;
      if (left > 0) this.hooks.sound('fuse', 0.8, 0, left);
    }
  }

  private detonate(event: LiveEvent, lost: number): void {
    const commander = this.fighter(event.actor);
    if (!commander) return;
    const { x, y, card } = commander;
    const enemy = card.side !== this.me.card.side;
    this.blast = { x, y, side: card.side, at: this.time, lost: enemy ? Math.max(0, lost) : 0 };
    this.hooks.sound('nuke', 1, 0);
    if (enemy && this.me.justDowned) this.downedBy = `${card.name}'s nuke`;
  }

  /** Checks the tags shown at the click against what the simulator says happened. */
  private settleClaims(events: LiveEvent[], answered: number): void {
    const landed = events.filter((e) => e.type === 'tag' && e.actor === this.me.row.id);
    const isAnswered = (c: Claim): boolean => c.sent !== null && c.sent <= answered;
    for (const { target } of this.claims.filter(isAnswered)) {
      const at = landed.findIndex((e) => e.target === target.row.id);
      if (at >= 0) landed.splice(at, 1);
      else {
        const word = this.me.justDowned
          ? 'They tagged you first'
          : target.row.barred === 'chased'
            ? CHASED
            : 'Someone else got them first';
        this.say(word, 'plain', target);
      }
    }
    this.claims = this.claims.filter((c) => !isAnswered(c));
  }

  private light(f: Fighter, kind: FlashKind): void {
    f.flash = { kind, at: this.time };
  }

  /** The person's pack comes back on. */
  private comeUp(): void {
    const down = this.resetLeft > 0;
    if (this.wasDown && !down) {
      this.downedBy = null;
      this.light(this.me, 'up');
      this.hooks.sound('up', 0.9, 0);
    }
    this.wasDown = down;
  }

  private sendPart(hands: Hands): void {
    const lock = hands.lock && !this.action.shots.length;
    const locked = (lock && this.lockTarget(hands.aim)?.row.tag) || null;
    if (this.hooks.at) {
      // The server holds a lock until it hears otherwise.
      if (locked !== this.lockSent) this.action.lock = this.lockSent = locked;
      this.nextTick = this.time + PART_SECONDS;
      this.hooks.at(this.me.x, this.me.y, this.me.heading);
      const { path, shots, ...rest } = this.action;
      if (!path.length && !shots.length && !Object.keys(rest).length) return;
    } else {
      if (lock) this.action.lock = locked;
      this.waiting = true;
      this.nextTick += TICK_SECONDS;
    }
    this.sent++;
    if (this.action.shots.length) {
      this.pending.push({ sent: this.sent, shots: this.action.shots.length });
    }
    for (const claim of this.claims) claim.sent ??= this.sent;
    const action = this.action;
    this.action = emptyAction();
    this.hooks.send(action, this.sent);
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

  /** Whether the person's aim is on a player, `reach` bodies wide or as wide as the cone. */
  private onLine(f: Fighter, bodies: number, cone: number): number | null {
    const line = this.offLine(f);
    if (!line || f.hidden || line.along > this.squares(90)) return null;
    const width = Math.max(bodies * this.body, line.along * Math.tan(cone));
    return line.off < width && this.inView(f) ? line.along : null;
  }

  /** Finds who the aim is on, and beeps while a Shot would tag them. */
  private takeAim(): void {
    this.aimed = null;
    if (!this.active) return;
    let nearest = Infinity;
    for (const f of this.standing) {
      if (f.card.side === this.me.card.side) continue;
      const along = this.onLine(f, AIM_BODIES, AIM_CONE);
      if (along === null) continue;
      // A Shot passes someone it cannot tag and meets whoever is behind.
      const rank = along + (this.canTag(f) ? 0 : 1e6);
      if (rank < nearest) [this.aimed, nearest] = [f, rank];
    }
    if (!this.aimed || !this.canTag(this.aimed)) return;
    this.lastAim = { target: this.aimed, at: this.time };
    if (this.time >= this.nextBeep) {
      this.nextBeep = this.time + AIM_BEEP;
      this.hooks.sound('aim', 0.35, 0);
    }
  }

  /** The enemy a Shot tags now: the one under the aim, or the one it left a moment ago. */
  private enemyInLine(): Fighter | null {
    if (this.aimed && this.canTag(this.aimed)) return this.aimed;
    const last = this.lastAim;
    if (!last || this.time - last.at > AIM_LINGER) return null;
    const near = this.onLine(last.target, LINGER_BODIES, AIM_CONE) !== null;
    return near && this.canTag(last.target) ? last.target : null;
  }

  private mateInLine(): Fighter | null {
    let mate: Fighter | null = null;
    let nearest = Infinity;
    for (const f of this.standing) {
      if (f.card.side !== this.me.card.side) continue;
      const along = this.onLine(f, 1, 0);
      if (along !== null && along < nearest) [mate, nearest] = [f, along];
    }
    return mate;
  }

  private canGive(mate: Fighter): boolean {
    return (GIVES[this.me.card.role]?.includes(mate.card.role) && !mate.row.reset) ?? false;
  }

  private shoot(): void {
    if (this.time < this.nextShot) return;
    this.clicked = false;
    if (!this.active) return;
    const { card } = this.me;
    this.nextShot = this.time + this.shotGap;
    if (this.shots <= 0 && card.role !== 'ammo') {
      this.hooks.sound('dry', 1, 0);
      return this.say('No shots');
    }
    this.fired++;
    this.hooks.sound('shot', 0.7, 0);
    const mate = this.mateInLine();
    const enemy = this.enemyInLine();
    const nearer = mate && enemy && distance(this.me, mate) < distance(this.me, enemy);
    const target = mate && (enemy ? nearer && this.canGive(mate) : true) ? mate : enemy;
    const wall = this.arena.cast(this.me, this.me.heading, this.squares(90));
    const base = target ? null : this.baseInLine(wall);
    this.beams.push({
      from: { x: this.me.x, y: this.me.y },
      to: target
        ? { x: target.x, y: target.y }
        : {
            x: this.me.x + Math.cos(this.me.heading) * wall,
            y: this.me.y + Math.sin(this.me.heading) * wall,
          },
      side: card.side,
      at: this.time,
      missile: false,
    });
    if (base) this.shootBase(base);
    else if (target?.card.side === card.side) this.give(target);
    else {
      this.action.shots.push(target?.row.tag ?? null);
      if (target) this.claim(target);
      else if (this.aimed) this.blocked(this.aimed);
    }
  }

  /** Shows a tag at the click. An aimed Shot always lands, so it is almost never taken back. */
  private claim(target: Fighter): void {
    const left = this.shieldsOf(target) - this.power;
    const down = left <= 0;
    this.claims.push({ target, down, sent: null });
    this.mark = { kind: down ? 'tag' : 'shield', at: this.time };
    this.light(target, down ? 'tag' : 'shield');
    this.hooks.sound(down ? 'tag' : 'shield', 1, 0);
    const word = target.row.lives <= 1 ? 'Eliminated +100' : 'Down +100';
    this.say(down ? word : `Shields hit, ${left} left`, this.me.card.side, target);
  }

  /** A Shot at someone who cannot be tagged now: say why. */
  private blocked(target: Fighter): void {
    this.mark = { kind: 'blocked', at: this.time };
    this.hooks.sound('blocked', 0.6, 0);
    const barred = this.barredFrom(target);
    const safe = target.row.reset > SAFE_SECONDS * TICKS_PER_SECOND;
    const word =
      barred === 'chased' ? CHASED : safe || !barred ? 'Still down' : 'You tagged them last';
    this.say(word, 'plain', target);
  }

  private give(mate: Fighter): void {
    if (this.canGive(mate)) {
      this.action.resupply = mate.row.tag;
    } else this.say('Teammate', 'plain', mate);
  }

  /** The Base the person can capture from here, when they aim at it. A Base can sit in a wall. */
  private baseInLine(wall: number): LiveSetup['bases'][number] | null {
    if (this.frame.base === null) return null;
    return (
      this.bases.find((base) => {
        const line = base.type === this.me.card.side ? null : this.offLine(base);
        return line !== null && line.off < 1.8 && line.along < wall + 2.6;
      }) ?? null
    );
  }

  /** Counts a Shot at a Base; the simulator spends them all when it is captured. */
  private shootBase(base: LiveSetup['bases'][number]): void {
    const hits = (this.baseShots.get(base.type) ?? 0) + 1;
    this.baseShots.set(base.type, hits % BASE_SHOTS);
    this.mark = { kind: 'shield', at: this.time };
    this.hooks.sound('basehit', 0.9, 0);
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

  /** The way they walked in the tick, or that they went out of sight or came into it. */
  private showWay(fighter: Fighter, row: LivePlayerRow): void {
    const wasHidden = fighter.hidden;
    fighter.hidden = !row.cell;
    if (!row.cell) {
      fighter.way = fighter.spot = null;
      return;
    }
    if (wasHidden) Object.assign(fighter, middle(row.path[0] ?? row.cell));
    fighter.way = this.wayTo(fighter, row.path, row.cell);
  }

  private wayTo(fighter: Fighter, path: Square[], cell: Square): Fighter['way'] {
    const spots = [{ x: fighter.x, y: fighter.y }, ...path.map(middle)];
    if (!path.length) spots.push(middle(cell));
    let length = 0;
    for (let i = 1; i < spots.length; i++) length += distance(spots[i - 1], spots[i]);
    return { spots, length, from: this.time };
  }

  /** Draws a person after their own spots, which come several times a tick. */
  private moveSpotted(f: Fighter, spot: Spot & { heading: number }, seconds: number): void {
    const share = Math.min(1, seconds * 14);
    const to = { x: f.x + (spot.x - f.x) * share, y: f.y + (spot.y - f.y) * share };
    f.stepped += distance(f, to);
    Object.assign(f, to);
    f.heading += turn(spot.heading - f.heading) * share;
    f.way = null;
  }

  private moveOther(f: Fighter, seconds: number): void {
    if (f.spot && this.time - f.spot.at < SPOT_SECONDS) this.moveSpotted(f, f.spot, seconds);
    else if (f.way) this.moveAlong(f, f.way, seconds);
    else return;
    if (f.stepped > this.squares(5)) {
      f.stepped = 0;
      this.hear('steps', f, `steps${f.row.id}`);
    }
    if (this.sees(f)) this.lastSeen.set(f.row.id, { x: f.x, y: f.y, at: this.time });
  }

  private moveAlong(f: Fighter, way: NonNullable<Fighter['way']>, seconds: number): void {
    let left = way.length * clamp((this.time - way.from) / TICK_SECONDS, 0, 1);
    let ahead = f.heading;
    for (let i = 1; i < way.spots.length; i++) {
      const [a, b] = [way.spots[i - 1], way.spots[i]];
      const part = distance(a, b);
      if (left > part && i < way.spots.length - 1) {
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
    if (this.time - way.from < TICK_SECONDS) {
      f.stepped += (way.length / TICK_SECONDS) * seconds;
    }
  }

  // --- what the simulator said happened ------------------------------------

  private showDue(until: number): void {
    // A page that was in the background does not play an old minute at once.
    const now = this.due.filter((d) => d.at <= until && d.at > this.time - 2);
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
      if (isDetonation(event)) return;
      if (mine) this.say(`${SPECIAL_NAMES[actor.card.role] ?? 'Special'}!`, 'good');
      if (actor.card.role !== 'commander') {
        this.hear(mine ? 'special' : 'resupply', actor, `special${event.actor}`);
      }
    } else if (event.type === 'nuke_cancelled') {
      const own = actor.card.side === this.me.card.side;
      this.hooks.sound('cancel', 0.8, 0);
      this.say(own ? 'Nuke cancelled' : 'Enemy nuke cancelled', own ? 'bad' : 'good');
    } else if (!mine) return;
    else if (event.type === 'lock_cancelled' && event.reason !== 'shot') this.say('Lock lost');
  }

  private showShot(event: LiveEvent, actor: Fighter, target: Fighter): void {
    const missile = event.type === 'missiled';
    const mine = actor === this.me;
    if ((!mine || missile) && !actor.hidden && !target.hidden) {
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
      this.light(this.me, target.justDowned ? 'down' : 'shield');
      this.hooks.sound(target.justDowned || missile ? 'hurt' : 'shield', 1, 0);
      if (target.justDowned) {
        this.downedBy = `${missile ? 'Missiled' : 'Tagged'} by ${actor.card.name}`;
        this.hooks.sound('down', 0.9, 0);
      }
    } else if (target.justDowned && !mine) this.hear('down', target, `down${target.row.id}`);
    if (!mine) return;
    if (!missile) {
      // The word and the sound came at the click (`claim`).
      if (target.justDowned) this.downs++;
      return;
    }
    this.mark = { kind: 'missile', at: this.time };
    this.light(target, 'tag');
    const word = target.row.lives <= 0 ? 'Eliminated' : 'Missile';
    this.say(`${word} +${event.points}`, this.me.card.side, target);
  }

  private showResupply(event: LiveEvent, giver: Fighter, taker: Fighter): void {
    if (giver !== this.me) {
      giver.facing = { at: { x: taker.x, y: taker.y }, until: this.time + 0.8 };
    }
    this.light(taker, 'supplied');
    if (taker === this.me && taker.justDowned) this.downedBy = `Resupplied by ${giver.card.name}`;
    this.hear('resupply', giver, `resupply${event.actor}`);
    if (giver !== this.me && taker !== this.me) return;
    const what = event.type === 'resupply_ammo' ? 'shots' : 'lives';
    this.say(event.amount ? `+${event.amount} ${what}` : 'Lives and shots', 'good', taker);
  }

  /** A sound at a spot: an arrow when the person cannot see where it came from. */
  private hear(kind: SoundKind, from: Spot, id: string, unseen = false): void {
    const far = distance(this.me, from) / this.squares(HEARD_FEET[kind] ?? 50);
    if (far > 1) return;
    const pan = far === 0 ? 0 : Math.cos(bearing(this.me, from)) * 0.9;
    const muffled = this.arena.clear(this.me, from) ? 1 : 0.6;
    this.hooks.sound(kind, (1 - far * 0.85) * muffled, pan);
    if (from === this.me || (!unseen && this.sees(from))) return;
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
}
