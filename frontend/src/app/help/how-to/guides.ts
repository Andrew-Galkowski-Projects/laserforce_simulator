import { HelpLink } from '../help-tabs';

/** One How to topic. The parts show in this order; each is optional. */
export interface Guide {
  title: string;
  intro?: string;
  steps?: readonly string[];
  table?: { headings: readonly string[]; rows: readonly (readonly string[])[] };
  notes?: readonly string[];
  links?: readonly HelpLink[];
}

/**
 * The How to page. The game numbers repeat the Simulator's: `role_constants.py`,
 * `ROLE_STARTING_RESOURCES` (`simulation/entrypoints.py`) and `score_calculator.py`. Change them
 * together.
 */
export const GUIDES: readonly Guide[] = [
  {
    title: 'Play your first Match',
    steps: [
      'Make two teams. Generate Players on the Teams page is the quickest way: it fills whole teams for you.',
      'To build a team by hand, choose Create New Team, add players, then use Assign Slots. A team needs six players: one of each role, plus a second Scout.',
      'Open Matches and choose New Match.',
      'Pick a red team, a blue team and an arena map, then choose Simulate Match.',
      'Open the result from Match History, then open a Round to see how it went.',
    ],
    links: [
      { label: 'Generate Players', path: '/teams/generate' },
      { label: 'New Match', path: '/matches/new' },
    ],
  },
  {
    title: 'Ways to play',
    notes: [
      'Match: two Rounds of 15 minutes. The teams swap colours between them. The team that wins more Rounds wins, then total points decide.',
      'Single Round: one Round on its own.',
      'Play It Yourself: take one player in a new game and play it live, while the simulator plays the other eleven. Nothing is saved.',
      'Play with others: host a game, send the link and play it live with other people. They need no account, and the simulator plays every player nobody picks. Not in the Desktop App.',
      'Batch Simulate: the same two teams play 10 to 500 Rounds, to see who usually wins. Nothing is saved until you save a game from the results.',
      'Tournament: a bracket, round robin, Swiss, Trios or Duos event with your own teams, or a copy of a real past event.',
      'League: run one team over many Seasons, with a schedule, playoffs, finances and players who age and develop.',
    ],
    links: [
      { label: 'Batch Simulate', path: '/matches/batch' },
      { label: 'Create Tournament', path: '/tournaments/new' },
      { label: 'Create League', path: '/leagues/new' },
    ],
  },
  {
    title: 'The five roles',
    intro: 'Lives and shots are shown as what a player starts with / the most they can hold.',
    table: {
      headings: ['Role', 'Lives', 'Shots', 'Shields', 'What they do'],
      rows: [
        [
          'Commander',
          '15 / 30',
          '30 / 60',
          '3',
          'Has 5 missiles and can fire a nuke for 20 special points. A nuke takes up to 3 lives from every enemy, unless the Commander is downed before it goes off.',
        ],
        [
          'Heavy',
          '10 / 20',
          '20 / 40',
          '3',
          'Downs anyone with one hit but fires at half the rate. Has 5 missiles and no special.',
        ],
        [
          'Scout',
          '15 / 30',
          '30 / 60',
          '1',
          'Rapid fire costs 10 special points and lasts for the rest of the Round.',
        ],
        [
          'Medic',
          '20 / 20',
          '15 / 30',
          '1',
          'Gives teammates lives. For 10 special points, gives lives to the whole team at once.',
        ],
        [
          'Ammo',
          '10 / 20',
          '15 / 15',
          '1',
          'Gives teammates shots and never runs out. For 15 special points, gives shots to the whole team at once.',
        ],
      ],
    },
  },
  {
    title: 'What happens in a Round',
    notes: [
      'A hit takes shields away. When they reach zero the player is down and loses a life.',
      'A downed player cannot be tagged for 4 seconds. For the next 4 they can be tagged but cannot shoot back. Then they are active again.',
      'A player with no lives left is out for the rest of the Round.',
      'Special points come from tagging enemies and capturing bases, and pay for specials. Heavies do not earn them.',
      'On a map, players only tag what they can see. Without a map, the arena is just three zones, so there is less detail and no Playback map.',
    ],
  },
  {
    title: 'Points and MVP',
    table: {
      headings: ['Event', 'Points'],
      rows: [
        ['Tag an enemy', '100, and the enemy loses 20'],
        ['Hit with a missile', '500, and the enemy loses 100 points and 2 lives'],
        ['Set off a nuke', '500'],
        ['Capture a base', '1,001, once per base for each player'],
        ['Wipe out the other team', '10,000 bonus in the Match total'],
      ],
    },
    notes: [
      "MVP is separate from points. It measures how well a player did their role's job, so a Medic can beat a Commander with far more points.",
      'Everyone earns MVP for accuracy, tagging Medics and stopping enemy nukes, and loses it for being hit by missiles.',
      'On top of that, Commanders and Heavies earn it for missiles, Commanders for nukes, Scouts for tagging Commanders and Heavies, and Medics and Ammos for their specials. Medics also earn it for surviving.',
      'Click an MVP score on a Round page to see its parts.',
    ],
  },
  {
    title: 'Player stats',
    notes: [
      'Each player has 19 stats from 0 to 100. They change how likely a player is to hit, notice, dodge, resupply and make good choices.',
      'The overall rating counts the skills that win games for more: awareness and decision making 50%, physical stats 15%, positioning 10%, adaptability 10%, communication and teamwork 10%, accuracy, survival and special usage 5%. Synergies and resupply efficiency do not count.',
      'The same two teams will not get the same result each time. Use Batch Simulate to see what usually happens.',
    ],
    links: [
      { label: 'Players', path: '/players' },
      { label: 'Role benchmarks', path: '/players/benchmarks' },
    ],
  },
  {
    title: 'Look back at a Round',
    intro: 'Open any Round from Match History, then use the tabs under its title.',
    notes: [
      'Event log: everything that happened, in order, with filters.',
      'Playback: watch the Round on the map, with the live scoreboard.',
      "Scoreboard: the arrow on a row opens that player's score, shots, lives and SP over the Round.",
      'Momentum: which team had the upper hand, and both scores over time.',
      'Missile log: every missile that landed.',
      'Heatmap: where players spent their time.',
      'Click a callsign for that player alone. Export PDF, there or on the Round, saves a report.',
    ],
    links: [
      { label: 'Match History', path: '/matches' },
      { label: 'Compare Rounds', path: '/rounds/compare' },
    ],
  },
  {
    title: 'Run a League',
    steps: [
      'Create a League from a template. The difficulty decides which team you get: Easy gives you the strongest, Hard the weakest.',
      'Use the Play menu at the top to start the Season, then play a week, two months or the rest of it. Stop halts a long run between games, and nothing played is lost.',
      'Use One Week (Live), when it is offered, to watch your next game before you keep the result.',
      'Keep an eye on the roster, finances and standings in the League menu.',
      'At the end of the Season, the owner judges your results. After the first two Seasons you can be fired, and then pick a new team.',
      'Start the next Season. Every player gets a year older, and their stats change.',
    ],
    links: [
      { label: 'Leagues', path: '/leagues' },
      { label: 'Create League', path: '/leagues/new' },
    ],
  },
  {
    title: 'Add your own map',
    steps: [
      'On the Maps page, upload a picture of the arena seen from above. Dark walls on a white floor work best; small text labels are removed.',
      'In the editor, pick a zone size, then check the walls and place the red and blue bases under Zones & Bases. Save Configuration.',
      'Under Sight Lines, choose Compute Sight Lines, then save them.',
      'The map can now be picked for a Match.',
    ],
    links: [{ label: 'Maps', path: '/maps' }],
  },
  {
    title: 'Import a real game',
    steps: [
      'Get the .tdf log of a Space Marines 5 game, or a match file (.json.gz) from fps_sm5.',
      'Open Matches and choose Import Game Log.',
      'Pick the file, one at a time, and choose Import. It opens in Playback. A match file brings in every round of the match.',
    ],
    notes: [
      'Imported games are listed under Imported Games in Match History. They are recordings, so they are never simulated again.',
    ],
    links: [{ label: 'Import Game Log', path: '/rounds/import' }],
  },
];
