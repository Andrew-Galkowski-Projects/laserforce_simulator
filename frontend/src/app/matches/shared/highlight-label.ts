// What a **Highlight** kind is called (RV-02) and the colour it is drawn in (RV-04).
import { Highlight, HighlightKind } from '../../api/rounds.models';

/** Each **Highlight** kind's label (the Django `KIND_LABEL`, minus its dead `base_capture`). */
const KIND_LABELS: Record<HighlightKind, string> = {
  nuke_detonation: 'Nuke',
  nuke_cancelled: 'Nuke Cancelled',
  medic_reset: 'Medic Reset',
  first_elimination: 'First Elim',
  team_elimination: 'Team Wipe',
  scoring_burst: 'Scoring Burst',
};

/** The `--lf-*` token each kind is drawn in on the Playback timeline and the Round charts. */
const KIND_TOKENS: Record<HighlightKind, string> = {
  nuke_detonation: '--lf-ev-nuke',
  nuke_cancelled: '--lf-ev-miss',
  medic_reset: '--lf-ev-resupply',
  first_elimination: '--lf-ev-elimination',
  team_elimination: '--lf-text',
  scoring_burst: '--lf-ev-tag',
};

/** The kinds, for a caller that reads every colour up front. */
export const HIGHLIGHT_KINDS = Object.keys(KIND_TOKENS) as HighlightKind[];

export function highlightToken(kind: HighlightKind): string {
  return KIND_TOKENS[kind] ?? '--lf-text-muted';
}

export function highlightLabel(h: Highlight): string {
  // Defence against the server sending a kind the client doesn't know yet: show it, don't crash.
  return KIND_LABELS[h.kind] ?? h.kind;
}
