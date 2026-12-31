import { Arena, turn } from './arena';

/** `#` is a wall. */
export function arenaOf(...rows: string[]): Arena {
  return new Arena(rows.map((row) => [...row].map((c) => (c === '#' ? 0 : 1))));
}

describe('Arena', () => {
  const arena = arenaOf('.....', '..#..', '.....');

  it('stops a ray at a wall, at the edge, or at its reach', () => {
    expect(arena.cast({ x: 0.5, y: 1.5 }, 0, 50)).toBeCloseTo(1.5);
    expect(arena.cast({ x: 0.5, y: 0.5 }, 0, 50)).toBeCloseTo(4.5);
    expect(arena.cast({ x: 0.5, y: 0.5 }, 0, 2)).toBe(2);
  });

  it('sees round a wall but not through it', () => {
    expect(arena.clear({ x: 0.5, y: 1.5 }, { x: 4.5, y: 1.5 })).toBe(false);
    expect(arena.clear({ x: 0.5, y: 0.5 }, { x: 4.5, y: 0.5 })).toBe(true);
  });

  it('slides along a wall instead of stopping at it', () => {
    const to = arena.walk({ x: 1.5, y: 1.5 }, 1, 0.5);
    expect(to.x).toBeLessThan(1.6);
    expect(to.y).toBeCloseTo(2);
  });

  it('keeps angles within half a turn', () => {
    expect(turn(Math.PI * 1.5)).toBeCloseTo(-Math.PI / 2);
    expect(turn(-Math.PI * 1.5)).toBeCloseTo(Math.PI / 2);
  });
});
