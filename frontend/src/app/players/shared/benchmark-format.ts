// Number formats shared by Career stats and Role Benchmarks (Django's `floatformat`).

/** The em dash Django shows for a missing value. */
export const DASH = '—';

/** `value` to `dp` decimals, like `floatformat:dp` (never "-0"). */
export function fixed(value: number, dp: number): string {
  const shown = value.toFixed(dp);
  return Number(shown) === 0 ? (0).toFixed(dp) : shown;
}

/** `fixed`, or the dash for a missing value. */
export function fixedOrDash(value: number | null, dp: number): string {
  return value === null ? DASH : fixed(value, dp);
}

/** `Commander` from `commander` (Django's `|title`). */
export function capitalise(word: string): string {
  return word.charAt(0).toUpperCase() + word.slice(1);
}

/** The API's benchmark stat keys as the rest of the app names them (Career stats' labels). */
const BENCHMARK_LABELS: Readonly<Record<string, string>> = {
  points_scored: 'Points',
  mvp: 'MVP score',
  tags_made: 'Tags made',
  times_tagged: 'Times tagged',
  accuracy: 'Accuracy %',
  final_lives: 'Final lives',
  resupplies_given: 'Resupplies given',
  missiles_landed: 'Missiles landed',
  specials_used: 'Specials used',
  follow_up_shots: 'Follow-up shots',
  reaction_shots: 'Reaction shots',
  combo_resupply_count: 'Combo resupplies',
};

/** A benchmark stat's name; an unknown key reads as words ("tags_landed": "Tags landed"). */
export function benchmarkLabel(key: string): string {
  return BENCHMARK_LABELS[key] ?? capitalise(key.replaceAll('_', ' '));
}
