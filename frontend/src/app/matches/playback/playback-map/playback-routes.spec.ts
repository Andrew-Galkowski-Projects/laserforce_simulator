import { playbackMapPlayer, playbackSnapshot } from '../../testing/playback-fixtures';
import { deactivatedAt, playerPath, routeHeadingAt } from './playback-routes';

describe('deactivatedAt (the map dims a deactivated player)', () => {
  const RESPAWN = 16;
  const downed = [playbackSnapshot(), playbackSnapshot({ tick: 100, downed_at: 100 })];

  it('is false for an active player, and with no snapshots at all', () => {
    expect(deactivatedAt([playbackSnapshot()], 50, RESPAWN)).toBe(false);
    expect(deactivatedAt([], 50, RESPAWN)).toBe(false);
  });

  it('is true from the Down until respawn_ticks have passed', () => {
    expect(deactivatedAt(downed, 99, RESPAWN)).toBe(false);
    expect(deactivatedAt(downed, 100, RESPAWN)).toBe(true);
    expect(deactivatedAt(downed, 115.5, RESPAWN)).toBe(true);
    expect(deactivatedAt(downed, 116, RESPAWN)).toBe(false);
  });

  it('is true for good once the player is eliminated', () => {
    const out = [playbackSnapshot(), playbackSnapshot({ tick: 300, eliminated: true })];
    expect(deactivatedAt(out, 299, RESPAWN)).toBe(false);
    expect(deactivatedAt(out, 1800, RESPAWN)).toBe(true);
  });
});

describe("routeHeadingAt (MECH-27: a simulated player's sight cone)", () => {
  const degrees = (headings: [number, number][], tick: number): number =>
    Math.round((routeHeadingAt(headings, tick) * 180) / Math.PI);

  it('holds the first heading before it, and each one until the next turn', () => {
    const headings: [number, number][] = [
      [4, 90],
      [10, 180],
    ];
    expect(degrees(headings, 0)).toBe(90);
    expect(degrees(headings, 9.9)).toBe(90);
    expect(degrees(headings, 11)).toBe(180);
    expect(degrees(headings, 1800)).toBe(180);
  });

  it('turns the short way round', () => {
    const headings: [number, number][] = [
      [0, 350],
      [10, 10],
    ];
    expect(degrees(headings, 10.3)).toBe(360);
    expect(degrees(headings, 11)).toBe(370);
  });

  it('gives a path a heading only when the Round has one', () => {
    expect(playerPath(playbackMapPlayer(), 50).heading).toBeNull();
    const path = playerPath(playbackMapPlayer({ headings: [[0, 90]] }), 50);
    expect(path.heading?.(5)).toBeCloseTo(Math.PI / 2);
    expect(path.pointer).toBe(false);
  });
});
