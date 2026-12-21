// How a player's role-icon marker looks on the Playback map (RV-06): pure, so the canvas
// painting in playback-map.ts only draws what these return.
import { Side } from '../../../api/rounds.models';

/** Opacity factor for a deactivated player's marker and trail. */
export const MARKER_DIM = 0.35;

/** The marker's square side in image px: 1.5 times the old ring marker's `max(18, zone * 1.3)`. */
export function markerSize(zone: number): number {
  return 1.5 * Math.max(18, zone * 1.3);
}

/** The lives / shots arcs' radius (RV-07), in marker sizes (`markerSize`). */
export const GAUGE_RING = 0.56;
/** The arcs' stroke width, in marker sizes. */
export const GAUGE_WIDTH = 0.1;
/**
 * How far a marker reaches round its centre, in marker sizes: the arcs' outer edge. The
 * markers paint last, so an overlay drawn round a player (a reticle, a ring) sits outside this
 * or is hidden under the arcs (RV-08 retro).
 */
export const MARKER_FOOTPRINT = GAUGE_RING + GAUGE_WIDTH / 2;

/**
 * The heading pointer's corners (IMPORT-03), tip first: a small arrowhead just outside the
 * marker's footprint, `size` being the marker's (`markerSize`), pointing along the canvas angle.
 */
export function headingPointer(
  [x, y]: readonly [number, number],
  size: number,
  angle: number,
): [number, number][] {
  const [ux, uy] = [Math.cos(angle), Math.sin(angle)];
  const corner = (out: number, side: number): [number, number] => [
    x + size * (ux * out - uy * side),
    y + size * (uy * out + ux * side),
  ];
  const base = MARKER_FOOTPRINT + 0.04;
  return [corner(base + 0.24, 0), corner(base, 0.15), corner(base, -0.15)];
}

/** The marker's tint and opacity: the Side colour while active, dimmed grey when deactivated. */
export function markerLook(
  side: Side,
  off: boolean,
  colours: { side: Readonly<Record<Side, string>>; muted: string },
): { colour: string; alpha: number } {
  return off
    ? { colour: colours.muted, alpha: MARKER_DIM }
    : { colour: colours.side[side], alpha: 1 };
}
