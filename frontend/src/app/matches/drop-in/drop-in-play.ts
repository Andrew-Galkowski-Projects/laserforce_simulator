// What the two pages with an arena share: Drop in (a game in this browser) and a shared game.
import { GameRound, NewGamePlayer } from '../../api/rounds.models';
import { TICKS_PER_SECOND, tickClock } from '../shared/clock';
import { DropInGame, PlayerCard, SPECIAL_NAMES } from './drop-in-game';
import { DropInSettings, keyLabel } from './drop-in-settings';
import { SlotSide } from './slot-picker';

/** How the person's stretch of the Round went. */
export interface Result {
  title: string;
  lines: { label: string; value: string }[];
}

/** LIVE-05: the whole Round as it went, next to the one that was saved. */
export interface Comparison {
  /** When the person's numbers are from, if they went out before the Round ended. */
  at: string | null;
  rows: { label: string; yours: string; saved: string }[];
  /** How the saved Round ended. */
  ending: string;
}

const whole = (points: number): string => points.toLocaleString('en-US');
const mvpText = (mvp: number): string => mvp.toFixed(2);

/** The person's whole Round next to the saved one's; `null` if the player is not in it. */
export function comparisonOf(game: DropInGame, round: GameRound): Comparison | null {
  const { me } = game;
  const { red, blue } = round.scoreboard;
  const saved = [...red.players, ...blue.players].find((p) => p.player_id === me.card.id);
  if (!saved) return null;
  const total = { red: 0, blue: 0 };
  for (const p of [...red.players, ...blue.players]) total[p.team_color] += p.points_scored;
  const clock = tickClock(game.time * TICKS_PER_SECOND);
  const isOut = me.row.lives <= 0;
  return {
    at: isOut ? clock : null,
    rows: [
      { label: 'Score', yours: whole(me.row.score), saved: whole(saved.points_scored) },
      {
        label: 'MVP',
        yours: game.mvp === null ? '' : mvpText(game.mvp),
        saved: mvpText(saved.mvp),
      },
      { label: 'Tags', yours: String(me.row.tags), saved: String(saved.tags_made) },
      {
        label: 'Out at',
        yours: isOut ? clock : 'Survived',
        saved: saved.is_eliminated ? saved.eliminated_timestamp || 'Out' : 'Survived',
      },
      { label: round.team_red_name, yours: whole(game.score.red), saved: whole(total.red) },
      { label: round.team_blue_name, yours: whole(game.score.blue), saved: whole(total.blue) },
    ],
    ending: round.winner_name
      ? `${round.winner_name} won the saved Round.`
      : 'The saved Round was a tie.',
  };
}

/**
 * `teams` adds the MVP and both teams' scores: only a game played from its start has them to
 * itself. After a Drop in, `comparisonOf` shows them for the whole Round.
 */
export function resultOf(
  game: DropInGame,
  joinedAt: number,
  teams: readonly Pick<SlotSide, 'side' | 'name'>[],
): Result {
  const { start } = game;
  const { row } = game.me;
  return {
    title: row.lives <= 0 ? 'You are out' : 'The Round is over',
    lines: [
      { label: 'Your score', value: whole(row.score - start.score) },
      { label: 'Tags', value: String(row.tags - start.tags) },
      ...(game.mvp === null || teams.length === 0
        ? []
        : [{ label: 'MVP', value: mvpText(game.mvp) }]),
      { label: 'Shots fired', value: String(game.fired) },
      { label: 'Players downed', value: String(game.downs) },
      { label: 'You played', value: tickClock((game.time - joinedAt) * TICKS_PER_SECOND) },
      ...teams.map(({ side, name }) => ({
        label: `${name} (${side})`,
        value: whole(game.score[side]),
      })),
    ],
  };
}

export function cardsOf(
  players: readonly Omit<NewGamePlayer, 'start_lives'>[],
): Map<number, PlayerCard> {
  return new Map(
    players.map((p) => [
      p.id,
      {
        id: p.id,
        name: p.name,
        side: p.team,
        role: p.role.toLowerCase(),
        maxLives: p.max_lives,
        maxShots: p.max_shots,
        maxMissiles: p.max_missiles,
        specialCost: p.special_cost,
      },
    ]),
  );
}

/** What each key does for a player of `role`. */
export function keyHelp(
  keys: DropInSettings['keys'],
  role: string,
  canPause = true,
): { key: string; does: string }[] {
  const plays = role.toLowerCase();
  const key = (name: keyof typeof keys): string => keyLabel(keys[name]);
  const gives = plays === 'medic' || plays === 'ammo';
  const special = SPECIAL_NAMES[plays];
  return [
    { key: [key('up'), key('left'), key('down'), key('right')].join(' '), does: 'Move' },
    { key: 'Mouse', does: 'Aim' },
    {
      key: key('shoot'),
      does: `Hold to shoot${gives ? ', or resupply a teammate you aim at' : ''}`,
    },
    { key: key('sprint'), does: 'Sprint: faster, with a narrower cone' },
    { key: key('sneak'), does: 'Sneak: slow and quiet' },
    { key: key('resupply'), does: 'Call your Medic and Ammo over' },
    ...(special ? [{ key: key('special'), does: `Special: ${special.toLowerCase()}` }] : []),
    ...(plays === 'commander' || plays === 'heavy'
      ? [{ key: key('lock'), does: 'Hold on an enemy to send a missile' }]
      : []),
    { key: key('ping'), does: 'Ping what you point at' },
    ...(canPause ? [{ key: key('pause'), does: 'Pause' }] : []),
    { key: 'Touch', does: 'Left thumb moves, right thumb aims and shoots' },
  ];
}
