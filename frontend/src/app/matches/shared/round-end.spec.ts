import { roundPlayback } from '../testing/playback-fixtures';
import { endedPlayback } from './round-end';

describe('endedPlayback', () => {
  it('stops at the team elimination', () => {
    expect(endedPlayback({ eliminated_at: 1400 }, roundPlayback()).duration_ticks).toBe(1400);
  });

  it('keeps the whole Round when nobody was wiped out (1801, or 0 on an old Round)', () => {
    expect(endedPlayback({ eliminated_at: 1801 }, roundPlayback()).duration_ticks).toBe(1800);
    expect(endedPlayback({ eliminated_at: 0 }, roundPlayback()).duration_ticks).toBe(1800);
  });
});
