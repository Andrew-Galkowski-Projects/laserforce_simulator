// The arena the person walks: walls, and what can be seen past them. One square is one unit,
// `x` to the right and `y` down, so the square `[row, col]` is centred on `(col + 0.5, row + 0.5)`.

export interface Spot {
  x: number;
  y: number;
}

const FULL_TURN = Math.PI * 2;

/** `angle` brought within half a turn either way of 0. */
export function turn(angle: number): number {
  const a = angle % FULL_TURN;
  return a > Math.PI ? a - FULL_TURN : a < -Math.PI ? a + FULL_TURN : a;
}

export const distance = (a: Spot, b: Spot): number => Math.hypot(b.x - a.x, b.y - a.y);
export const bearing = (from: Spot, to: Spot): number => Math.atan2(to.y - from.y, to.x - from.x);
export const clamp = (value: number, low: number, high: number): number =>
  Math.max(low, Math.min(high, value));

export class Arena {
  readonly rows: number;
  readonly cols: number;

  /** `zones[row][col]` is 0 in a wall. */
  constructor(private readonly zones: readonly (readonly number[])[]) {
    this.rows = zones.length;
    this.cols = zones[0]?.length ?? 0;
  }

  wall(row: number, col: number): boolean {
    return row < 0 || col < 0 || row >= this.rows || col >= this.cols || !this.zones[row][col];
  }

  /** How far a ray goes before a wall stops it, `reach` at most. */
  cast(from: Spot, angle: number, reach: number): number {
    const dx = Math.cos(angle);
    const dy = Math.sin(angle);
    let col = Math.floor(from.x);
    let row = Math.floor(from.y);
    const stepX = Math.abs(1 / dx);
    const stepY = Math.abs(1 / dy);
    let nextX = (dx > 0 ? col + 1 - from.x : from.x - col) * stepX;
    let nextY = (dy > 0 ? row + 1 - from.y : from.y - row) * stepY;
    for (;;) {
      let gone: number;
      if (nextX < nextY) {
        gone = nextX;
        nextX += stepX;
        col += Math.sign(dx);
      } else {
        gone = nextY;
        nextY += stepY;
        row += Math.sign(dy);
      }
      if (gone >= reach) return reach;
      if (this.wall(row, col)) return gone;
    }
  }

  /** Whether no wall stands between two spots. */
  clear(a: Spot, b: Spot): boolean {
    const far = distance(a, b);
    return far < 0.6 || this.cast(a, bearing(a, b), far) >= far - 0.05;
  }

  /** `from` moved by `(dx, dy)`, sliding along walls, for a body `radius` wide. */
  walk(from: Spot, dx: number, dy: number, radius = 0.42): Spot {
    const fits = (x: number, y: number): boolean =>
      [y - radius, y + radius].every((r) =>
        [x - radius, x + radius].every((c) => !this.wall(Math.floor(r), Math.floor(c))),
      );
    const steps = Math.ceil(Math.hypot(dx, dy) / 0.2) || 1;
    let { x, y } = from;
    for (let i = 0; i < steps; i++) {
      if (fits(x + dx / steps, y)) x += dx / steps;
      if (fits(x, y + dy / steps)) y += dy / steps;
    }
    return { x, y };
  }
}
