import type { ValidationCheck, ValidationMetric } from '../../methods/results';

export const METRIC_LABELS: Record<ValidationMetric, string> = {
  fpr: 'False-positive rate',
  coverage: 'Interval coverage',
  power: 'Power',
  fdr: 'False discovery rate',
  detection: 'Detection rate',
};

/** One plain sentence per metric: what the number counts, and which way is good. */
export const METRIC_HELP: Record<ValidationMetric, string> = {
  fpr: 'How often the method reports an effect that is not there. At the usual 5% setting it should be close to 5%.',
  coverage:
    'How often a 95% interval contains the true answer. It should be close to 95%.',
  power: 'How often the method finds an effect that is really there. Higher is better; theory says how high.',
  fdr: 'Among the findings reported, the share that are not real. The scan promises to keep it at or below 5%.',
  detection:
    'How often a planted pattern (a verdict, a paradox, a break) is picked up. Higher is better.',
};

/** Plain-language intro per module (the keys are the module names written by the harness). */
export const MODULE_INTRO: Record<string, string> = {
  'Hypothesis studio':
    'The two-group tests behind the Stat Lab: rates, means, medians and rank tests, with and without repeat customers, on well-behaved and heavy-tailed money data, plus the three-state verdict.',
  'Simpson detector':
    'The card that spots when every channel improved but the total fell. We plant the paradox, and also feed it data where it is absent.',
  'Changepoint detector':
    'The two level-shift finders (the Time Series studio and the Explore scan). We plant a step, and also give them drifting and autocorrelated data with no step at all.',
  'Explore scan (BH-FDR)':
    'Testing many segments at once: among the segments reported, how many are really nothing? This runs the uploaded-data scan and the false-discovery correction every scan shares.',
  'Driver (regression)':
    'The adjusted association. A confounder pushes treatment and outcome together; we check that adjusting recovers the truth and a naive comparison does not.',
  'Event Impact (difference-in-differences)':
    'The before/after comparison against a control group, including what happens when the two groups were already drifting apart.',
  'Expected-range band':
    'The expected-range band on monthly trends: is next month inside it as often as it claims?',
  'Forecast interval':
    'The 80% and 95% ranges around the forecast: does the real future land inside them as often as stated?',
};

export const MODULE_ORDER = Object.keys(MODULE_INTRO);

export function pct(value: number, digits = 1): string {
  return `${(100 * value).toFixed(digits)}%`;
}

/** The target band in words: "4.0–6.0%", "at most 5.0%", "at least 80.0%". */
export function bandText(check: ValidationCheck): string {
  const { target_lo: lo, target_hi: hi } = check;
  if (lo <= 0 && hi >= 1) return 'any';
  if (lo <= 0) return `at most ${pct(hi)}`;
  if (hi >= 1) return `at least ${pct(lo)}`;
  return `${(100 * lo).toFixed(1)}–${pct(hi)}`;
}

/** The effect-size axis label of a power curve. */
export function effectUnitLabel(unit: string | undefined): string {
  if (unit === 'pp') return 'True difference (percentage points)';
  if (unit === 'SD') return 'True shift (standard deviations)';
  return 'True effect';
}

export function formatRunDate(iso: string): string {
  const date = new Date(`${iso}T00:00:00Z`);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleDateString('en-US', {
    day: 'numeric',
    month: 'long',
    year: 'numeric',
    timeZone: 'UTC',
  });
}

export function formatRuntime(seconds: number): string {
  if (seconds < 90) return `${Math.round(seconds)} seconds`;
  return `${Math.round(seconds / 60)} minutes`;
}

/**
 * The status a row shows: a guarantee is within target, borderline or outside; a contrast shows
 * the problem or not.
 */
export type RowStatus = 'pass' | 'borderline' | 'fail' | 'contrast-shown' | 'contrast-missed';

export function rowStatus(check: ValidationCheck): RowStatus {
  if (check.role === 'contrast') return check.pass ? 'contrast-shown' : 'contrast-missed';
  return check.verdict;
}

/**
 * Axis window of the estimate strip. Rates near 5% are unreadable on a 0–100% axis, so each metric
 * has a default zoom, widened per row so the target band, the estimate and its whisker all fit.
 */
export function stripWindow(check: ValidationCheck): [number, number] {
  const { metric, target_lo: lo, target_hi: hi } = check;
  const [from, to]: [number, number] =
    metric === 'fpr' || metric === 'fdr' ? [0, 0.15] : metric === 'coverage' ? [0.8, 1] : [0, 1];
  const reach = check.tolerance_z * check.mc_se;
  const shown = [from, to, check.estimate - reach, check.estimate + reach];
  if (lo > 0) shown.push(lo);
  if (hi < 1) shown.push(hi);
  // "At most 50%" on a coverage axis starting at 80%: the whole band lies left of the window.
  if (lo <= 0 && hi <= from) shown.push(0);
  return [Math.max(0, Math.min(...shown)), Math.min(1, Math.max(...shown))];
}
