// How a player's role-icon marker looks on the Playback map (RV-06): pure, so the canvas
// painting in playback-map.ts only draws what these return.
import { Side } from '../../../api/rounds.models';

/** Opacity factor for a deactivated player's marker and trail. */
export const MARKER_DIM = 0.35;

/**
 * IMPORT-11: the smallest a marker draws on screen, in CSS px. It sits below every marker
 * measured at a 1280 px viewport (fun_warehouse 14.8, Syracuse 15.7), so desktop is unchanged.
 */
export const MIN_MARKER_CSS_PX = 14;

/**
 * The marker's square side in image px: 1.5 times the old ring marker's `max(18, zone * 1.3)`,
 * or more when CSS shows the image at `scale` (displayed / natural width, `displayScale`) and
 * that would draw it under `MIN_MARKER_CSS_PX` on screen.
 */
export function markerSize(zone: number, scale = 1): number {
  return Math.max(1.5 * Math.max(18, zone * 1.3), MIN_MARKER_CSS_PX / scale);
}

/** How CSS scales the map image: displayed over natural width; 1 while either is unknown (0). */
export function displayScale(displayed: number, natural: number): number {
  return displayed > 0 && natural > 0 ? displayed / natural : 1;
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
  return [corner(base + 0.4, 0), corner(base, 0.24), corner(base, -0.24)];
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
