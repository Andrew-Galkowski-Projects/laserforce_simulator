// Where each **Highlight** sits on the Playback timeline (RV-04): pure, no Angular.
import { Highlight, HighlightKind } from '../../../api/rounds.models';

/** One Highlight on the timeline. */
export interface HighlightPip {
  highlight: Highlight;
  tick: number;
  /** How far into the Round it is, 0 to 100. */
  percent: number;
  /** The row it is drawn in: 0 is the one next to the scrubber. */
  lane: number;
}

/** Pips closer than this share of the timeline go in separate rows (a pip's width on a phone). */
const PIP_GAP_PERCENT = 4;

/** How long a Highlight is the one being played, in ticks (10 s). */
const CURRENT_TICKS = 20;
/** A scoring burst's window (`highlights.py` `SCORING_BURST_WINDOW_TICKS`). */
const BURST_TICKS = 60;

const currentTicks = (kind: HighlightKind): number =>
  kind === 'scoring_burst' ? BURST_TICKS : CURRENT_TICKS;

/** The Highlights that have a tick, by time, each in the lowest row with room for it. */
export function highlightPips(highlights: readonly Highlight[], duration: number): HighlightPip[] {
  /** Each row's last pip. */
  const rows: number[] = [];
  return highlights
    .flatMap((highlight) => (highlight.tick === null ? [] : [{ highlight, tick: highlight.tick }]))
    .sort((a, b) => a.tick - b.tick)
    .map(({ highlight, tick }) => {
      const percent = duration > 0 ? Math.min((tick / duration) * 100, 100) : 0;
      const free = rows.findIndex((last) => percent - last >= PIP_GAP_PERCENT);
      const lane = free === -1 ? rows.length : free;
      rows[lane] = percent;
      return { highlight, tick, percent, lane };
    });
}

/** The pips being played at `cursor`: from their tick until their moment has passed. */
export function currentPips(pips: readonly HighlightPip[], cursor: number): HighlightPip[] {
  return pips.filter((p) => cursor >= p.tick && cursor < p.tick + currentTicks(p.highlight.kind));
}
