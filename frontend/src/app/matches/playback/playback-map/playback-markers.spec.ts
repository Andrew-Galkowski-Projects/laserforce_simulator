import {
  MARKER_DIM,
  MARKER_FOOTPRINT,
  MIN_MARKER_CSS_PX,
  displayScale,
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

  // IMPORT-11: at least MIN_MARKER_CSS_PX on screen, whatever CSS scales the image to.
  it('keeps the plain size at natural size, or when it is already big enough on screen', () => {
    expect(MIN_MARKER_CSS_PX).toBe(14);
    expect(markerSize(20, 1)).toBeCloseTo(39);
    // 1280 px shows San Marcos-test at 967 / 2360: a marker is 16 CSS px.
    expect(markerSize(20, 967 / 2360)).toBeCloseTo(39);
  });

  it('grows to 14 CSS px when the image is scaled down past it', () => {
    // 768 px shows San Marcos-test at 455 / 2360: a plain marker would be 7.5 CSS px.
    const scale = 455 / 2360;
    expect(markerSize(20, scale)).toBeCloseTo(14 / scale);
    expect(markerSize(20, scale) * scale).toBeCloseTo(14);
  });
});

describe('displayScale', () => {
  it("is the image's displayed width over its natural width", () => {
    expect(displayScale(455, 2360)).toBeCloseTo(455 / 2360);
    expect(displayScale(2360, 2360)).toBe(1);
  });

  it('is 1 for an image with no width yet, so it draws at the plain size', () => {
    expect(displayScale(0, 2360)).toBe(1);
    expect(displayScale(455, 0)).toBe(1);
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
