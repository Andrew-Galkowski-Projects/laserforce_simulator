// What the two pages with an arena share: Drop in (a game in this browser) and a shared game.
import { NewGamePlayer } from '../../api/rounds.models';
import { TICKS_PER_SECOND, tickClock } from '../shared/clock';
import { DropInGame, PlayerCard, SPECIAL_NAMES } from './drop-in-game';
import { DropInSettings, keyLabel } from './drop-in-settings';
import { SlotSide } from './slot-picker';

/** How the person's stretch of the Round went. */
export interface Result {
  title: string;
  lines: { label: string; value: string }[];
}

/** `teams` adds both teams' scores: only a game played from its start has them to itself. */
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
      { label: 'Your score', value: (row.score - start.score).toLocaleString('en-US') },
      { label: 'Tags', value: String(row.tags - start.tags) },
      { label: 'Shots fired', value: String(game.fired) },
      { label: 'Players downed', value: String(game.downs) },
      { label: 'You played', value: tickClock((game.time - joinedAt) * TICKS_PER_SECOND) },
      ...teams.map(({ side, name }) => ({
        label: `${name} (${side})`,
        value: game.score[side].toLocaleString('en-US'),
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
