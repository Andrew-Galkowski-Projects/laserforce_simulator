import { HelpLink } from '../help-tabs';

/** One addition to the app, in the words of someone using it. */
export interface NewFeature {
  /** The day it was merged, `YYYY-MM-DD`. */
  date: string;
  title: string;
  text: string;
  links?: readonly HelpLink[];
}

/**
 * What's new, newest first. Add an entry when a change people can see ships (`/update-docs`), and
 * drop its To-do entry (`planned/planned-features.ts`).
 */
export const NEW_FEATURES: readonly NewFeature[] = [
  {
    date: '2027-01-01',
    title: 'An overall rating that fits how games are won',
    text:
      'A player’s overall rating now counts awareness and decision making for half, and accuracy for little, ' +
      'instead of averaging all 19 stats. It puts real players in about the order LFStats ranks them. Ratings, potential and salaries you ' +
      'already had are brought up to date.',
    links: [{ label: 'Players', path: '/players' }],
  },
  {
    date: '2027-01-01',
    title: 'Nukes are noticed, called out and fought',
    text:
      'Simulated players who see the enemy Commander start a nuke react at once and call it out to ' +
      'their team. The others take one to three seconds to notice. Only players who are down run ' +
      'for cover or help; everyone else fights on and tries to stop it.',
  },
  {
    date: '2027-01-01',
    title: 'A fuller result after you play a Round',
    text:
      'When you drop in to a saved Round, the result now shows your MVP score and compares your ' +
      'Round with the saved one: score, MVP, tags, when you went out and who won. Games you start ' +
      'yourself and games with friends show your MVP score too.',
    links: [{ label: 'Match History', path: '/matches' }],
  },
  {
    date: '2027-01-01',
    title: 'Hits on a Medic on the charts',
    text:
      "A player's charts for a Round now mark each time they hit the enemy Medic, on the scoreboard " +
      "row's chart and on the player's own page.",
    links: [{ label: 'Match History', path: '/matches' }],
  },
  {
    date: '2026-12-31',
    title: 'Import whole matches from the first-person game',
    text:
      'Import Game Log now takes the match file fps_sm5 saves. Every round of the match comes in ' +
      "at once, with the game's own MVP scores, special points and winner.",
    links: [{ label: 'Import Game Log', path: '/rounds/import' }],
  },
  {
    date: '2026-12-31',
    title: 'Players do better in their home arena',
    text:
      'Every arena can now have a site. Simulated players whose home site it is know the place: they ' +
      'notice more, decide better and stand in better spots there. The Syracuse, San Marcos and ' +
      'Loveland maps already have theirs, and you can give a new map one when you upload it.',
    links: [{ label: 'Maps', path: '/maps' }],
  },
  {
    date: '2026-12-31',
    title: 'The team behind goes for the bases',
    text:
      'On a map, simulated teams no longer rush every base in the first minutes. They take them ' +
      'through the round, and a team that is behind or has lost players goes for them more, as in ' +
      'real tournaments. The average win is now about as big as a real one.',
    links: [{ label: 'Batch Simulate', path: '/matches/batch' }],
  },
  {
    date: '2026-12-31',
    title: 'Less adaptable players struggle when behind',
    text:
      'On a map, simulated players hear the score every three minutes. When their team is behind, ' +
      'players with below-average adaptability shoot and decide worse, more so the further behind ' +
      'they are. Average and better players hold steady.',
    links: [{ label: 'Match History', path: '/matches' }],
  },
  {
    date: '2026-12-31',
    title: 'Players push or fall back with their lives and shots',
    text:
      'On a map, simulated Commanders, Heavies and Scouts push forward while they have plenty of lives ' +
      'and shots, and stay on their own side when they run out. Everyone goes first for enemies they ' +
      'know are nearly out of lives. Players with better resource awareness do this more.',
    links: [{ label: 'Match History', path: '/matches' }],
  },
  {
    date: '2026-12-31',
    title: 'Players only know what they saw or heard',
    text:
      'On a map, simulated players no longer know where every teammate is. A player who needs lives or ' +
      'shots goes where they last saw the Medic or Ammo player, calls out on the way, and ' +
      'looks at their own base when nobody answers.',
    links: [{ label: 'Match History', path: '/matches' }],
  },
  {
    date: '2026-12-31',
    title: 'Commanders draw more fire',
    text:
      'On a map, a simulated Commander is now easier to hit, and an Ammo or Medic a little harder, ' +
      'because in real games the Commander stands and fights while they keep to cover. Each role is ' +
      'tagged closer to as often as in real tournaments. Nothing changes for a player you control.',
    links: [{ label: 'Match History', path: '/matches' }],
  },
  {
    date: '2026-12-31',
    title: 'Teammates look after each other',
    text:
      'On a map, simulated players now tell their team when they run low on lives or shots. A Heavy ' +
      'or Scout nearby comes to cover them, everyone shoots first at whoever threatens them, and the ' +
      'Ammo player looks after the Heavy while the Commander is down.',
    links: [{ label: 'Match History', path: '/matches' }],
  },
  {
    date: '2026-12-31',
    title: 'Missiles used like real players do',
    text:
      'On a map, simulated Commanders and Heavies now lock on mostly to players who are just getting ' +
      'back up. They hold their fire until the missile leaves, and step after a target who slips out ' +
      'of sight. There are half as many locks, and half of them become a missile, up from a quarter.',
    links: [{ label: 'Match History', path: '/matches' }],
  },
  {
    date: '2026-12-30',
    title: 'Medics save lives for whoever needs them',
    text:
      'Simulated Medics no longer top up a teammate who has plenty of lives, and Scouts come back ' +
      'for lives sooner. A losing team now runs out together, so about two in three Rounds end ' +
      'with a whole team eliminated, as in real tournaments.',
    links: [{ label: 'Batch Simulate', path: '/matches/batch' }],
  },
  {
    date: '2026-12-30',
    title: 'Closer fights between teams',
    text:
      'Two simulated players facing each other can now tag each other at the same moment. Only some ' +
      'of a team waits for a downed player to come back, and Commanders fight before they go for ' +
      'the bases. Wins are a little smaller, closer to real tournaments.',
    links: [{ label: 'Batch Simulate', path: '/matches/batch' }],
  },
  {
    date: '2026-12-30',
    title: 'Players look somewhere, and work together',
    text:
      'Simulated players now face a direction. They notice what is in front of them, can be ' +
      'surprised from behind, and shoot sooner at an enemy who stays in view. They also call out ' +
      'who they see right now and finish off an enemy a teammate is hitting. The Playback map ' +
      'shows where everyone looks, for Rounds played from now on.',
    links: [{ label: 'Match History', path: '/matches' }],
  },
  {
    date: '2026-12-30',
    title: 'Play a game with other people',
    text:
      'Host a game and send the link, or list it for everyone. Each person picks a player, without an ' +
      'account, and the simulator plays the rest. You can drop in while a game is on. Your results are kept.',
    links: [
      { label: 'Play with others', path: '/play' },
      { label: 'Your results', path: '/play/results' },
    ],
  },
  {
    date: '2026-12-30',
    title: 'Fairer chase rule',
    text:
      'Simulated players are no longer barred from tagging someone they only crossed paths with. ' +
      'The rule still applies after following a downed player for ten feet.',
    links: [{ label: 'Batch Simulate', path: '/matches/batch' }],
  },
  {
    date: '2026-12-30',
    title: 'Play a new game from the start',
    text:
      'Play It Yourself starts a new game without a saved Round: pick two teams and a map, take one ' +
      'of the twelve players and play the whole Round. Every game is different, and none is saved.',
    links: [{ label: 'Play It Yourself', path: '/rounds/new-game' }],
  },
  {
    date: '2026-12-30',
    title: 'Drop in and play a slot yourself',
    text:
      "On a Round's Playback, press Drop in, pick one of the twelve players and play on from that " +
      'moment. The simulator plays the other eleven and they react to you. You only see what is in ' +
      "front of you; arrows point at sounds you can't see. Keys can be changed in Settings, and " +
      'nothing you do is saved.',
    links: [{ label: 'Match History', path: '/matches' }],
  },
  {
    date: '2026-12-30',
    title: 'SP over time on the scoreboard',
    text:
      "The arrow on a scoreboard row now shows that player's SP over the Round, with their score, " +
      'shots and lives. It replaces the Charts tab, which put every player on one chart.',
    links: [{ label: 'Match History', path: '/matches' }],
  },
  {
    date: '2026-12-29',
    title: 'Teams hunt down the last players',
    text:
      'When a team is down to its last two players, the other team tells each other where they were ' +
      'seen and goes looking for them. More games now end with a whole team out, about as often as ' +
      'in real games.',
    links: [{ label: 'Batch Simulate', path: '/matches/batch' }],
  },
  {
    date: '2026-12-29',
    title: 'Medics and Heavies last longer',
    text:
      'Teams now resupply together at the start before they go out. Medics take cover when an enemy ' +
      'can see them, and nobody is tagged by a player who can no longer see them. Fewer Medics ' +
      'and Heavies are out in the first ten minutes, closer to real games.',
    links: [{ label: 'Batch Simulate', path: '/matches/batch' }],
  },
  {
    date: '2026-12-29',
    title: 'A PDF for one player in one Round',
    text:
      "Export PDF on a player's page for a Round saves a stat sheet: their stats, their charts " +
      'and everything they were part of. Open a Round and click a callsign to get there.',
    links: [{ label: 'Match History', path: '/matches' }],
  },
  {
    date: '2026-12-29',
    title: 'MVP and Elo over a career',
    text:
      "A player's career stats now chart their MVP score and their Elo, Round by Round. Elo starts " +
      'at 1500, goes up with a win and down with a loss, and beating a stronger side counts for more.',
    links: [{ label: 'Players', path: '/players' }],
  },
  {
    date: '2026-12-29',
    title: 'Highlights on the Playback timeline',
    text:
      'Coloured dots above the Playback slider mark the nukes, Medic resets, first elimination and ' +
      'other big moments. Click one to jump to it.',
    links: [{ label: 'Match History', path: '/matches' }],
  },
  {
    date: '2026-12-29',
    title: 'Players go after resets',
    text:
      'Players watch the spot where an enemy went down and tag them again the moment they can be ' +
      'reset. As in the arena, the player who last tagged someone cannot reset them until they ' +
      'tag something else, or someone else tags that player.',
    links: [{ label: 'Batch Simulate', path: '/matches/batch' }],
  },
  {
    date: '2026-12-29',
    title: 'Good players stand out more',
    text:
      'Better players now take more of their shots, go for missiles more often and pick out the ' +
      'enemy Medic, so MVP scores are further apart. Everyone captures bases about as often as in ' +
      'real games. Ammo and Medic MVP now counts resupplies in accuracy, as LFstats does. Import ' +
      'your LFstats players again to get their new stats.',
    links: [{ label: 'Batch Simulate', path: '/matches/batch' }],
  },
  {
    date: '2026-12-28',
    title: 'Every skill counts in a fight',
    text:
      'Awareness, positioning, fitness, adaptability and communication now help a player hit and ' +
      'avoid being hit, not only accuracy and survival. Batches of games also run faster.',
    links: [{ label: 'Batch Simulate', path: '/matches/batch' }],
  },
  {
    date: '2026-12-28',
    title: 'A new Home page and one League menu',
    text:
      'Home now shows the Leagues you can continue, then a card for each thing you can start. ' +
      'Inside a League, the side menu is the League menu, with a link back to all Leagues at the top.',
    links: [
      { label: 'Home', path: '/' },
      { label: 'Leagues', path: '/leagues' },
    ],
  },
  {
    date: '2026-12-28',
    title: 'Easier to get around',
    text:
      'Every view of a Round is now a tab under its title, so Playback, Momentum and the rest are ' +
      'one click apart. A League or Tournament game links back to its League or Tournament. The top bar fits ' +
      'a phone screen, and a thin bar under it shows when a page is loading.',
    links: [{ label: 'Match History', path: '/matches' }],
  },
  {
    date: '2026-12-27',
    title: "What's new, To-do and How to pages",
    text: 'These three pages, under Help in the side menu and at the top of the screen.',
    links: [{ label: 'How to', path: '/help/how-to' }],
  },
  {
    date: '2026-12-27',
    title: 'More detail on the Round page',
    text:
      'Click an MVP score to see where it came from, or a Hit Diff to see hits for and against ' +
      "every player. The arrow on a row opens that player's score, shots and lives over the Round. " +
      'Highlights link into Playback, and a new Momentum page shows which team had the upper hand.',
    links: [{ label: 'Match History', path: '/matches' }],
  },
  {
    date: '2026-12-26',
    title: 'A page for one player in one Round',
    text:
      'Click a callsign on the Round page or in the Event log to see everything that player did in ' +
      'that Round.',
  },
  {
    date: '2026-12-26',
    title: 'Every Batch Simulate game, listed',
    text:
      'A finished batch lists each game with its score and seed. Search for a score, then ' +
      'Re-create that game to save it as a Round you can open.',
    links: [{ label: 'Batch Simulate', path: '/matches/batch' }],
  },
  {
    date: '2026-12-26',
    title: 'Players react faster to what they see',
    text:
      'A downed player who can be tagged again walks out of sight of the enemies it knows about. A ' +
      'player who spots a known enemy again can shoot at once.',
  },
  {
    date: '2026-12-24',
    title: 'Start a Tournament from a past event',
    text:
      'Pick a real Nationals, Internationals or other event and play it with the format, teams and ' +
      'players it had.',
    links: [{ label: 'Create Tournament', path: '/tournaments/new' }],
  },
  {
    date: '2026-12-24',
    title: 'Trios and Duos Tournaments',
    text: 'Two new formats where groups of three or two are combined into new teams as they play.',
    links: [{ label: 'Create Tournament', path: '/tournaments/new' }],
  },
  {
    date: '2026-12-24',
    title: 'Sign in with Discord, Google or Steam',
    text:
      'Link one of these to your account and use it to sign in. Only the ones set up on this ' +
      'server are shown.',
  },
  {
    date: '2026-12-24',
    title: 'More lifelike movement and timing',
    text:
      'Players choose between sprinting and jogging, no longer end up on the same square, and can ' +
      'shoot too early at an enemy who is about to come back. The Event log now opens with where ' +
      'everyone started.',
  },
  {
    date: '2026-12-21',
    title: 'Import a real game',
    text:
      'Upload the .tdf log of a Space Marines 5 game, from an arena or from fps_sm5, and watch it ' +
      'in Playback. Imported games have their own list in Match History.',
    links: [{ label: 'Import Game Log', path: '/rounds/import' }],
  },
  {
    date: '2026-11-16',
    title: 'Medics and Ammos run for bases',
    text:
      'When their Commander fires a nuke, the supports can use the opening to capture bases across ' +
      'the arena.',
  },
  {
    date: '2026-11-14',
    title: 'Medics move when their spot stops working',
    text: 'A Medic tagged several times in a row leaves for a hiding spot far across the arena.',
  },
  {
    date: '2026-11-13',
    title: 'Dodging missiles and hiding properly',
    text:
      'A player being locked can dodge or shoot back. Hiding now means getting out of sight, ' +
      'instead of being harder to hit.',
  },
  {
    date: '2026-11-09',
    title: 'A Playback map you can read',
    text:
      "The map shows each player's role, lives, shots, missiles and special, with lines for tags " +
      'and an animation for each missile lock.',
  },
];
