import { TrackSample } from '../../../api/rounds.models';
import { playbackMapPlayer, trackedMapPlayer } from '../../testing/playback-fixtures';
import { playerPath } from './playback-routes';
import { crossesJump, trackHeadingAt, trackJumps, trackPositionAt } from './playback-tracks';

/** Ticks 0 to 2 walking right, then down, then a gap, then ticks 6 and 7 far away. */
const TRACK: TrackSample[][] = [
  [
    [0, 100, 200, 0],
    [1, 140, 200, 0],
    [2, 140, 260, 0],
  ],
  [
    [6, 900, 900, 90],
    [7, 920, 900, 90],
  ],
];

describe('trackPositionAt', () => {
  it('stands on each recorded spot at its tick', () => {
    expect(trackPositionAt(TRACK, 0)).toEqual([100, 200]);
    expect(trackPositionAt(TRACK, 1)).toEqual([140, 200]);
    expect(trackPositionAt(TRACK, 2)).toEqual([140, 260]);
    expect(trackPositionAt(TRACK, 7)).toEqual([920, 900]);
  });

  it('moves in a straight line between two samples, with no overshoot at a corner', () => {
    expect(trackPositionAt(TRACK, 0.25)).toEqual([110, 200]);
    expect(trackPositionAt(TRACK, 1.5)).toEqual([140, 230]);
  });

  it('waits on the last spot of a run, then jumps at the next run', () => {
    expect(trackPositionAt(TRACK, 2.5)).toEqual([140, 260]);
    expect(trackPositionAt(TRACK, 5.9)).toEqual([140, 260]);
    expect(trackPositionAt(TRACK, 6)).toEqual([900, 900]);
  });

  it('stands on the first spot before the track, and on the last one after it', () => {
    const late: TrackSample[][] = [[[10, 5, 6, 0]]];
    expect(trackPositionAt(late, 0)).toEqual([5, 6]);
    expect(trackPositionAt(late, 1800)).toEqual([5, 6]);
  });
});

describe('trackHeadingAt (canvas radians: 0 right, a positive turn is clockwise)', () => {
  const facing = (yaw: number): number => trackHeadingAt([[[0, 0, 0, yaw]]], 0);
  /** The unit step a heading points along on the image, y down. */
  const step = (angle: number): number[] =>
    [Math.cos(angle), Math.sin(angle)].map((v) => Math.round(v * 1000) / 1000 + 0);

  it('faces up at yaw 0, left at 90, right at -90 and down at 180', () => {
    expect(step(facing(0))).toEqual([0, -1]);
    expect(step(facing(90))).toEqual([-1, 0]);
    expect(step(facing(-90))).toEqual([1, 0]);
    expect(step(facing(180))).toEqual([0, 1]);
  });

  it('turns the short way between two samples', () => {
    const half = (from: number, to: number): number[] =>
      step(
        trackHeadingAt(
          [
            [
              [0, 0, 0, from],
              [1, 0, 0, to],
            ],
          ],
          0.5,
        ),
      );
    expect(half(170, -170)).toEqual([0, 1]);
    expect(half(-170, 170)).toEqual([0, 1]);
    expect(half(-45, 45)).toEqual([0, -1]);
  });
});

describe('trackJumps and crossesJump (the trail draws nothing across a jump)', () => {
  it('names the first tick of every run after the first', () => {
    expect(trackJumps(TRACK)).toEqual([6]);
    expect(trackJumps(TRACK.slice(0, 1))).toEqual([]);
  });

  it('a trail step crosses a jump when the marker lands during it', () => {
    expect(crossesJump([6], 5.8, 6)).toBe(true);
    expect(crossesJump([6], 5.9, 6.1)).toBe(true);
    expect(crossesJump([6], 5.6, 5.8)).toBe(false);
    expect(crossesJump([6], 6, 6.2)).toBe(false);
  });
});

describe('playerPath (either kind of map player, in image pixels)', () => {
  it("follows a recorded player's track, with its heading and jumps", () => {
    const path = playerPath(trackedMapPlayer({ track: TRACK }), 50);
    expect(path.at(0.25)).toEqual([110, 200]);
    expect(path.heading?.(6)).toBe(trackHeadingAt(TRACK, 6));
    expect(path.jumps).toEqual([6]);
  });

  it("follows a simulated player's Cells, with no heading and no jump", () => {
    const path = playerPath(playbackMapPlayer(), 50);
    // Cell (0, 0)'s centre, then (0, 2)'s once the Advance at tick 10 is over.
    expect(path.at(0)).toEqual([25, 25]);
    expect(path.at(11)).toEqual([125, 25]);
    expect(path.heading).toBeNull();
    expect(path.jumps).toEqual([]);
  });
});
