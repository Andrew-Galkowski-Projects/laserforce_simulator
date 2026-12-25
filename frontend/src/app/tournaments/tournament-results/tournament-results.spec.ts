import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { TournamentDetail } from '../../api/tournaments.models';
import { subGroupRow, tournamentDetail } from '../testing/detail-fixtures';
import {
  BLUE,
  RED,
  bracketGroup,
  bracketNode,
  bracketRounds,
  eliminationGroups,
  standingsRow,
  twoTeamCrosstable,
} from './results-fixtures';
import { TournamentResults } from './tournament-results';

describe('TournamentResults', () => {
  beforeEach(() => {
    TestBed.configureTestingModule({ providers: [provideRouter([])] });
  });

  async function render(detail: TournamentDetail): Promise<HTMLElement> {
    const fixture = TestBed.createComponent(TournamentResults);
    fixture.componentRef.setInput('detail', detail);
    await fixture.whenStable();
    return fixture.nativeElement as HTMLElement;
  }

  const text = (el: Element | null | undefined): string =>
    el?.textContent?.replace(/\s+/g, ' ').trim() ?? '';
  const all = (el: Element, selector: string): string[] =>
    [...el.querySelectorAll(selector)].map((h) => text(h));
  const columnNames = (el: Element): string[] => all(el, '.bracket__round-name');

  const STANDINGS = [standingsRow(), standingsRow({ team_id: BLUE.id, team: BLUE, rank: 2 })];

  describe('trios and duos', () => {
    const member = (id: number, name: string, mvp: number | null, teamId: number | null = 40) => ({
      player: { id, name, team: teamId === null ? null : { id: teamId, name: 'Free Agents' } },
      rounds_played: mvp === null ? 0 : 2,
      average_score: mvp === null ? null : 6000.4,
      average_mvp: mvp,
    });
    const trios = (overrides: Partial<TournamentDetail> = {}): TournamentDetail =>
      tournamentDetail({
        format: 'trios',
        state: 'active',
        participants: [],
        brackets: [
          bracketGroup('group_play', [
            { bracket_round: 1, nodes: [bracketNode({ seed_a: null, seed_b: null })] },
            {
              bracket_round: 2,
              nodes: [bracketNode({ position: 0 }), bracketNode({ position: 1 })],
            },
          ]),
        ],
        sub_groups: [
          subGroupRow(1, 'FBF', {
            matches_played: 1,
            wins: 1,
            match_points: 6,
            round_wins: 2,
            total_score: 36002,
            average_mvp: 11.25,
            players: [member(21, 'Ace', 9.5), member(22, 'Bea', 13)],
          }),
          subGroupRow(2, 'GAY', { rank: 2, players: [member(23, 'Cy', 12, null)] }),
          subGroupRow(3, 'New', { rank: 3, players: [member(24, 'Dee', null)] }),
        ],
        ...overrides,
      });
    const bodyRows = (el: Element, table: number): string[][] =>
      [...el.querySelectorAll('table')[table].querySelectorAll('tbody tr')].map((tr) =>
        all(tr, 'td'),
      );

    it('shows the trios in rank order, then every Match by round', async () => {
      const el = await render(trios());
      expect(all(el, 'h2')).toEqual(['Standings', 'Matches']);
      expect(all(el, 'h3')).toEqual(['Players', 'Round 1', 'Round 2']);
      expect(el.querySelectorAll('app-node-card')).toHaveLength(3);
      expect(all(el.querySelector('table') as Element, 'th')[1]).toBe('Trio');
      expect(bodyRows(el, 0).map((cells) => cells.slice(0, 2))).toEqual([
        ['1', 'FBF'],
        ['2', 'GAY'],
        ['3', 'New'],
      ]);
      expect(bodyRows(el, 0)[0].slice(2)).toEqual(['1', '1', '0', '6', '2', '36,002', '11.3']);
      expect(bodyRows(el, 0)[2].at(-1)).toBe('—');
    });

    it('ranks the Players who played by average MVP, linking those on a Team', async () => {
      const el = await render(trios());
      expect(bodyRows(el, 1)).toEqual([
        ['1', 'Bea', 'FBF', '2', '6,000', '13.0'],
        ['2', 'Cy', 'GAY', '2', '6,000', '12.0'],
        ['3', 'Ace', 'FBF', '2', '6,000', '9.5'],
      ]);
      const links = [...el.querySelectorAll('app-sub-group-standings a')];
      expect(links.map((a) => a.getAttribute('href'))).toEqual([
        '/teams/40/players/22',
        '/teams/40/players/21',
      ]);
    });

    it('calls them duos in a Duos Tournament', async () => {
      const el = await render(trios({ format: 'duos' }));
      expect(all(el.querySelector('table') as Element, 'th')[1]).toBe('Duo');
    });

    it('shows nothing before the Matches are scheduled', async () => {
      const el = await render(trios({ brackets: [] }));
      expect(all(el, 'h2')).toEqual([]);
    });
  });

  describe('single elimination', () => {
    const singleElim = (rounds: number): TournamentDetail =>
      tournamentDetail({
        state: 'active',
        brackets: [bracketGroup('winners', bracketRounds(rounds))],
      });

    it('shows one "Bracket" section, its columns named from the end (2 rounds)', async () => {
      const el = await render(singleElim(2));
      expect(all(el, 'h2')).toEqual(['Bracket']);
      expect(el.querySelectorAll('app-bracket').length).toBe(1);
      expect(columnNames(el)).toEqual(['Semifinals', 'Final']);
    });

    it('names a 4-round field Round 1, Quarterfinals, Semifinals, Final', async () => {
      const el = await render(singleElim(4));
      expect(columnNames(el)).toEqual(['Round 1', 'Quarterfinals', 'Semifinals', 'Final']);
    });

    it('heads its columns h3, straight under the h2 "Bracket" (no skipped level)', async () => {
      const el = await render(singleElim(2));
      expect(all(el, 'h3')).toEqual(['Semifinals', 'Final']);
      expect(all(el, 'h4')).toEqual([]);
    });

    it('shows each node card with its Teams', async () => {
      const el = await render(singleElim(1));
      expect(text(el.querySelector('app-node-card'))).toContain('[1] Red Raiders');
    });

    it('shows nothing before the Bracket is built', async () => {
      const el = await render(tournamentDetail());
      expect(all(el, 'h2')).toEqual([]);
      expect(el.querySelector('app-bracket')).toBeNull();
    });
  });

  describe('double elimination', () => {
    it('shows "Bracket" with Winners, Losers and Grand Final, every column "Round N"', async () => {
      const el = await render(
        tournamentDetail({
          format: 'double_elimination',
          state: 'active',
          brackets: eliminationGroups(),
        }),
      );
      expect(all(el, 'h2')).toEqual(['Bracket']);
      expect(all(el, 'h3')).toEqual(['Winners Bracket', 'Losers Bracket', 'Grand Final']);
      expect(columnNames(el)).toEqual(['Round 1', 'Round 2', 'Round 1', 'Round 2', 'Round 3']);
      expect(el.querySelector('app-crosstable')).toBeNull();
      expect(el.querySelector('app-standings-table')).toBeNull();
    });
  });

  describe('round robin', () => {
    const roundRobin = (): TournamentDetail =>
      tournamentDetail({
        format: 'round_robin',
        state: 'active',
        stage: 'round_robin',
        brackets: [bracketGroup('round_robin', bracketRounds(2))],
        rr_crosstable: twoTeamCrosstable(),
        rr_standings: STANDINGS,
      });

    it('shows the Crosstable and the Standings only, with no node cards', async () => {
      const el = await render(roundRobin());
      expect(all(el, 'h2')).toEqual(['Crosstable', 'Standings']);
      expect(el.querySelector('app-node-card')).toBeNull();
      expect(el.querySelector('app-bracket')).toBeNull();
    });

    it('fills the Crosstable and the Standings from the detail', async () => {
      const el = await render(roundRobin());
      expect(all(el, 'app-crosstable tbody th')).toEqual(['Red Raiders', 'Blue Bolts']);
      expect(all(el, 'app-standings-table tbody tr td:nth-child(2)')).toEqual([
        'Red Raiders',
        'Blue Bolts',
      ]);
      expect(all(el, 'app-standings-table thead th')).not.toContain('Cut');
    });
  });

  describe('round robin -> double elimination', () => {
    const rrde = (overrides: Partial<TournamentDetail> = {}): TournamentDetail =>
      tournamentDetail({
        format: 'round_robin_double_elim',
        state: 'active',
        stage: 'seeding',
        brackets: [bracketGroup('round_robin', bracketRounds(2))],
        rr_crosstable: twoTeamCrosstable(),
        rr_standings: STANDINGS,
        cut_labels: { [String(RED.id)]: 'wb', [String(BLUE.id)]: 'out' },
        ...overrides,
      });

    it('shows the Crosstable and the Standings with the Cut column in the seeding stage', async () => {
      const el = await render(rrde());
      expect(all(el, 'h2')).toEqual(['Crosstable', 'Standings']);
      expect(all(el, 'app-standings-table thead th')).toContain('Cut');
      expect(el.querySelector('app-bracket')).toBeNull();
    });

    it('adds the Finals Bracket (Winners, Losers, Grand Final) once it exists', async () => {
      const el = await render(
        rrde({
          stage: 'finals',
          cut_labels: {},
          brackets: [bracketGroup('round_robin', bracketRounds(2)), ...eliminationGroups()],
        }),
      );
      expect(all(el, 'h2')).toEqual(['Crosstable', 'Standings', 'Finals Bracket']);
      expect(all(el, 'h3')).toEqual(['Winners Bracket', 'Losers Bracket', 'Grand Final']);
      expect(columnNames(el)).toEqual(['Round 1', 'Round 2', 'Round 1', 'Round 2', 'Round 3']);
    });
  });

  describe('swiss', () => {
    it('shows a "Round N" group of node cards per Swiss round, then the Standings', async () => {
      const el = await render(
        tournamentDetail({
          format: 'swiss',
          state: 'active',
          stage: 'swiss',
          brackets: [
            bracketGroup('swiss', [
              { bracket_round: 1, nodes: [bracketNode(), bracketNode({ position: 1 })] },
              { bracket_round: 2, nodes: [bracketNode()] },
            ]),
          ],
          swiss_standings: STANDINGS,
        }),
      );
      expect(all(el, 'h2')).toEqual(['Swiss Rounds', 'Standings']);
      expect(all(el, 'h3')).toEqual(['Round 1', 'Round 2']);
      const rounds = [...el.querySelectorAll('.tournament-results__swiss-round')];
      expect(rounds.map((r) => r.querySelectorAll('app-node-card').length)).toEqual([2, 1]);
      expect(all(el, 'app-standings-table tbody tr td:nth-child(2)')).toEqual([
        'Red Raiders',
        'Blue Bolts',
      ]);
      expect(el.querySelector('app-crosstable')).toBeNull();
    });
  });
});
