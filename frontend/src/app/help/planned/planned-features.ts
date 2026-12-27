/** One planned change, in the words of someone using the app. */
export interface PlannedFeature {
  /** Its `PLAN.md` tasks, to find this entry when one ships. Not shown. */
  plan: string;
  title: string;
  text: string;
}

export interface PlannedGroup {
  title: string;
  items: readonly PlannedFeature[];
}

/**
 * The To-do page: the `PLAN.md` tasks people would notice. When one ships, `/update-docs` removes
 * it here and adds it to `whats-new/new-features.ts`.
 */
export const PLANNED: readonly PlannedGroup[] = [
  {
    title: 'Next up',
    items: [
      {
        plan: 'MECH-09',
        title: 'Going after resets',
        text: 'Players keep an eye on an enemy who was just downed and tag them again when they come back.',
      },
      {
        plan: 'MECH-19',
        title: 'Holding areas with a purpose',
        text: 'Commanders and Scouts choose what to control by their goal and the map, not by how many lives and shots they have left.',
      },
      {
        plan: 'SM5-03',
        title: 'Playing to your resources',
        text: 'Players get bolder or more careful with their own lives and shots, and hunt enemies who are nearly out.',
      },
      {
        plan: 'SM5-05',
        title: 'Handling a losing game',
        text: 'Less adaptable players shoot and decide worse when their team is behind.',
      },
      {
        plan: 'SM5-06',
        title: 'How far forward to play',
        text: 'Players push up or hang back depending on their own lives and shots.',
      },
      {
        plan: 'SM5-07',
        title: 'Nuke call-outs',
        text: 'Players react to a nuke after a short delay, unless a teammate calls it out.',
      },
      {
        plan: 'SM5-09',
        title: 'A better overall rating',
        text: 'The overall rating counts the skills that matter most for more, instead of a plain average.',
      },
    ],
  },
  {
    title: 'Screens and stats',
    items: [
      {
        plan: 'RV-09',
        title: "See each player's goal in Playback",
        text: 'A coloured dot on every player shows what they are trying to do.',
      },
      {
        plan: 'RV-04, RES-05',
        title: 'Highlights and medic hits on the charts',
        text: 'Mark the big moments on the Playback timeline and the Round charts.',
      },
      {
        plan: 'HX-03',
        title: 'PDF for one player in one Round',
        text: 'Export the single-Round player page as a stat sheet.',
      },
      {
        plan: 'PR-01, PR-02, PR-03',
        title: 'Forecasts and what-ifs',
        text: 'See win chances before a Match, compare two rosters, or change one thing about a Round and play it again.',
      },
      {
        plan: 'STAT-03, STAT-PROXY-01',
        title: 'Player ratings over time',
        text: 'MVP and a skill rating across a career, with rank tiers.',
      },
      {
        plan: 'SIM-04',
        title: 'How far to trust a simulation',
        text: 'Show how many real games stand behind each player and team.',
      },
      {
        plan: 'LG-07b',
        title: 'Member night filter',
        text: 'Include or leave out member night games on the League stats pages.',
      },
    ],
  },
  {
    title: 'How players behave',
    items: [
      {
        plan: 'MECH-27',
        title: 'Field of view',
        text: 'Players face a direction and notice more in front of them than behind.',
      },
      {
        plan: 'MECH-22',
        title: 'No more staring',
        text: 'An enemy who stays in sight gets shot at much sooner.',
      },
      {
        plan: 'MECH-20',
        title: 'Bases take three tags',
        text: 'A base falls on its third tag, as in the arena, instead of all at once.',
      },
      {
        plan: 'MECH-28, MECH-29, MECH-30',
        title: 'Missiles, nukes and tags closer to real play',
        text: 'Lock on more like real players do, flee a nuke only while downed, and need sight of the target when a tag lands.',
      },
      {
        plan: 'MECH-11, MECH-12',
        title: 'Crouching and high ground',
        text: 'Duck behind half walls at a cost in stamina, and fairer sight lines from raised areas.',
      },
      {
        plan: 'MECH-13, MECH-14',
        title: 'Acting on what players know',
        text: "Players decide only from what they saw or were told, and change plans on teammates' call-outs.",
      },
    ],
  },
  {
    title: 'Imported games',
    items: [
      {
        plan: 'IMPORT-04 follow-up: share link',
        title: 'Share a game',
        text: 'Send a link that lets anyone watch one game without signing in.',
      },
      {
        plan: 'IMPORT-04 follow-up: host upload',
        title: 'Your fps_sm5 games, added for you',
        text: 'The host sends in the log, and every linked player sees the games they played.',
      },
    ],
  },
  {
    title: 'Further out',
    items: [
      {
        plan: 'AI-01 to AI-06',
        title: 'Players that learn',
        text: 'Train computer players by having them play the simulator many times.',
      },
    ],
  },
];
