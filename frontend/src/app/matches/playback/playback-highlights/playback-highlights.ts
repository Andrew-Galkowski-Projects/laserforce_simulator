import { Component, computed, input, output } from '@angular/core';
import { Highlight } from '../../../api/rounds.models';
import { tickClock } from '../../shared/clock';
import { highlightLabel, highlightToken } from '../../shared/highlight-label';
import { HighlightPip, currentPips, highlightPips } from './highlight-pips';

/**
 * `app-playback-highlights`: a Round's **Highlights** above the Playback scrubber (RV-04), one
 * coloured pip per Highlight at its tick, a key to the colours, and the name of the Highlight
 * being played. Nothing at all on a Round with none.
 */
@Component({
  selector: 'app-playback-highlights',
  templateUrl: './playback-highlights.html',
  styleUrl: './playback-highlights.scss',
})
export class PlaybackHighlights {
  readonly highlights = input.required<readonly Highlight[]>();
  /** The Round's length in ticks. */
  readonly duration = input.required<number>();
  readonly cursor = input.required<number>();
  /** The clicked Highlight's tick. */
  readonly picked = output<number>();

  protected readonly pips = computed(() => highlightPips(this.highlights(), this.duration()));
  protected readonly rows = computed(() => Math.max(0, ...this.pips().map((p) => p.lane + 1)));
  protected readonly current = computed(() => currentPips(this.pips(), this.cursor()));

  /** The latest Highlight being played, named. */
  protected readonly now = computed(() => {
    const pip = this.current().at(-1);
    return pip ? this.name(pip) : '';
  });

  /** One entry per kind on the timeline, in the order they first appear. */
  protected readonly key = computed(() => {
    const kinds = new Map(this.pips().map((p) => [p.highlight.kind, p.highlight]));
    return [...kinds.values()].map((h) => ({ label: highlightLabel(h), color: this.color(h) }));
  });

  protected color(h: Highlight): string {
    return `var(${highlightToken(h.kind)})`;
  }

  protected name(pip: HighlightPip): string {
    return pip.highlight.label || highlightLabel(pip.highlight);
  }

  protected title(pip: HighlightPip): string {
    return `${tickClock(pip.tick, { pad: true })} ${this.name(pip)}`;
  }
}
