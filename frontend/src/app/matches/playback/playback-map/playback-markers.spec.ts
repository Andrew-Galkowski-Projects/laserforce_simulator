import {
  MARKER_DIM,
  MARKER_FOOTPRINT,
  headingPointer,
  markerLook,
  markerSize,
} from './playback-markers';

describe('headingPointer', () => {
  const from = (x: number, y: number): number => Math.hypot(x - 100, y - 200);

  it('points its tip along the angle', () => {
    const [tip] = headingPointer([100, 200], 40, -Math.PI / 2);
    expect(tip[0]).toBeCloseTo(100);
    expect(tip[1]).toBeLessThan(200 - 40 * MARKER_FOOTPRINT);
    const [right] = headingPointer([100, 200], 40, 0);
    expect(right[0]).toBeGreaterThan(100);
    expect(right[1]).toBeCloseTo(200);
  });

  it('keeps every corner outside the gauge arcs', () => {
    for (const [x, y] of headingPointer([100, 200], 40, 0.7)) {
      expect(from(x, y)).toBeGreaterThan(40 * MARKER_FOOTPRINT);
    }
  });
});

describe('MARKER_FOOTPRINT', () => {
  it("is the gauge arcs' outer edge: radius 0.56 plus half their 0.1 width", () => {
    expect(MARKER_FOOTPRINT).toBeCloseTo(0.61);
  });
});

describe('markerSize', () => {
  it('is 1.5 times max(18, zone * 1.3) image px', () => {
    expect(markerSize(10)).toBe(27);
    expect(markerSize(20)).toBeCloseTo(39);
  });
});

describe('markerLook', () => {
  const colours = { side: { red: '#d33a40', blue: '#1a4a94' }, muted: '#4a505c' };

  it("is the player's Side colour at full opacity while active", () => {
    expect(markerLook('red', false, colours)).toEqual({ colour: '#d33a40', alpha: 1 });
    expect(markerLook('blue', false, colours)).toEqual({ colour: '#1a4a94', alpha: 1 });
  });

  it('is the muted grey, dimmed to 0.35, while deactivated', () => {
    expect(MARKER_DIM).toBe(0.35);
    expect(markerLook('blue', true, colours)).toEqual({ colour: '#4a505c', alpha: 0.35 });
  });
});
