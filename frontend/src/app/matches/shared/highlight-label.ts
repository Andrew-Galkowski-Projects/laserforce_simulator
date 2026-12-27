// What a **Highlight** kind is called (RV-02): the Event log and the Round detail.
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

export function highlightLabel(h: Highlight): string {
  // Defence against the server sending a kind the client doesn't know yet: show it, don't crash.
  return KIND_LABELS[h.kind] ?? h.kind;
}
