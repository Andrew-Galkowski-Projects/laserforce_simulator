// An Imported round's Position track on the Playback map (IMPORT-03): pure. The server splits a
// track into runs, each with one sample per tick; between two runs the player was out of the
// arena or jumped, so the marker waits on the last spot instead of gliding across.
import { TrackSample } from '../../../api/rounds.models';
import type { Point } from './playback-overlays';

/** `PlaybackTrackPlayer.track`: never empty, and no run in it is. */
type Track = readonly (readonly TrackSample[])[];

/** The samples on either side of `tick`, and how far (0..1) it is from the first to the second. */
function samplesAround(track: Track, tick: number): [TrackSample, TrackSample, number] {
  let run = track[0];
  for (const next of track) {
    if (next[0][0] > tick) {
      break;
    }
    run = next;
  }
  // A run misses no tick, so a sample's index is its tick less the first one's.
  const index = Math.min(Math.max(tick - run[0][0], 0), run.length - 1);
  const before = Math.floor(index);
  return [run[before], run[Math.ceil(index)], index - before];
}

/** Where the player is at `tick`, in image px: a straight line between two samples. */
export function trackPositionAt(track: Track, tick: number): Point {
  const [[, x0, y0], [, x1, y1], u] = samplesAround(track, tick);
  return [x0 + (x1 - x0) * u, y0 + (y1 - y0) * u];
}

/**
 * The way the player faces at `tick`, as a canvas angle in radians, turning the short way
 * between two samples. A recorded yaw is in degrees: 0 faces up the image, and a positive one
 * turns counter-clockwise.
 */
export function trackHeadingAt(track: Track, tick: number): number {
  const [[, , , from], [, , , to], u] = samplesAround(track, tick);
  const turn = ((((to - from) % 360) + 540) % 360) - 180;
  return (-(from + turn * u + 90) * Math.PI) / 180;
}

/** The ticks at which the marker jumps: the first of every run after the first. */
export function trackJumps(track: Track): number[] {
  return track.slice(1).map((run) => run[0][0]);
}

/** Whether the marker jumps after tick `from` and by tick `to`. */
export function crossesJump(jumps: readonly number[], from: number, to: number): boolean {
  return jumps.some((tick) => tick > from && tick <= to);
}
