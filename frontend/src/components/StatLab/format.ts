import { ApiError } from '../../api/client';
import type { ModuleErrorState } from './types';

export function isFiniteNumber(value: unknown): value is number {
  return typeof value === 'number' && Number.isFinite(value);
}

export function formatNum(
  value: number | null | undefined,
  decimals = 2,
  signed = false,
): string {
  if (!isFiniteNumber(value)) return 'n/a';
  const sign = signed && value > 0 ? '+' : '';
  return `${sign}${value.toFixed(decimals)}`;
}

/** Format a number to `sigFigs` significant figures (default 3) using a real minus sign. */
export function formatSigFigs(
  value: number | null | undefined,
  sigFigs = 3,
  signed = false,
): string {
  if (!isFiniteNumber(value)) return 'n/a';
  if (value === 0) return '0';
  const sign = value < 0 ? '−' : signed ? '+' : '';
  const formatted = new Intl.NumberFormat('en-US', {
    minimumSignificantDigits: sigFigs,
    maximumSignificantDigits: sigFigs,
  }).format(Math.abs(value));
  return `${sign}${formatted}`;
}

export function formatInt(value: number | null | undefined): string {
  if (!isFiniteNumber(value)) return 'n/a';
  return new Intl.NumberFormat('en-US', { maximumFractionDigits: 0 }).format(
    Math.round(value),
  );
}

export function formatPercent(
  value: number | null | undefined,
  decimals = 2,
  signed = false,
): string {
  if (!isFiniteNumber(value)) return 'n/a';
  const sign = signed && value > 0 ? '+' : '';
  return `${sign}${value.toFixed(decimals)}%`;
}

export function formatPp(
  value: number | null | undefined,
  decimals = 2,
  signed = true,
): string {
  if (!isFiniteNumber(value)) return 'n/a';
  const sign = signed && value > 0 ? '+' : '';
  return `${sign}${value.toFixed(decimals)} pp`;
}

export function formatPower(value: number | null | undefined): string {
  if (!isFiniteNumber(value)) return 'n/a';
  return `${(value * 100).toFixed(1)}%`;
}

export function formatPValue(value: number | null | undefined): string {
  if (!isFiniteNumber(value)) return 'n/a';
  if (value === 0) return '< 0.0001';
  if (value < 0.0001) return value.toExponential(2);
  if (value < 0.001) return '< 0.001';
  if (value < 0.01) return value.toFixed(3);
  return value.toFixed(3);
}

export type MetricUnit = 'pct' | 'usd' | 'ms' | 'count' | 'number';

export function formatMetricValue(
  value: number | null | undefined,
  unit: MetricUnit,
  signed = false,
): string {
  if (!isFiniteNumber(value)) return 'n/a';
  const sign = signed && value > 0 ? '+' : '';
  switch (unit) {
    case 'pct':
      return `${sign}${value.toFixed(2)}%`;
    case 'usd': {
      const abs = Math.abs(value);
      const prefix = value < 0 ? '-' : sign;
      const formatted = new Intl.NumberFormat('en-US', {
        minimumFractionDigits: abs >= 1000 ? 0 : 2,
        maximumFractionDigits: abs >= 1000 ? 0 : 2,
      }).format(abs);
      return `${prefix}$${formatted}`;
    }
    case 'ms':
      return `${sign}${value.toFixed(1)} ms`;
    case 'number':
      return `${sign}${new Intl.NumberFormat(
        'en-US',
        Math.abs(value) < 1
          ? { maximumSignificantDigits: 3 }
          : { maximumFractionDigits: 2 },
      ).format(value)}`;
    case 'count':
    default:
      return `${sign}${new Intl.NumberFormat('en-US', {
        maximumFractionDigits: 1,
      }).format(value)}`;
  }
}

export function formatCompactUsd(
  value: number | null | undefined,
  signed = false,
): string {
  if (!isFiniteNumber(value)) return 'n/a';
  const abs = Math.abs(value);
  const prefix = value < 0 ? '−' : signed && value > 0 ? '+' : '';
  if (abs >= 1_000_000) {
    const m = abs / 1_000_000;
    const digits = m >= 100 ? 0 : m >= 10 ? 1 : 2;
    return `${prefix}$${m.toFixed(digits)}M`;
  }
  if (abs >= 1_000) {
    const k = abs / 1_000;
    const digits = k >= 100 ? 0 : k >= 10 ? 1 : 2;
    return `${prefix}$${k.toFixed(digits)}k`;
  }
  if (abs >= 100) {
    return `${prefix}$${Math.round(abs)}`;
  }
  if (abs >= 10) {
    return `${prefix}$${abs.toFixed(1)}`;
  }
  return `${prefix}$${abs.toFixed(2)}`;
}

export function formatSignedMinus(text: string): string {
  return text.replace(/^-/, '−');
}

export function formatPStatement(
  prefix: string,
  value: number | null | undefined,
): string {
  const formatted = formatPValue(value);
  return formatted.startsWith('<') ? `${prefix} ${formatted}` : `${prefix} = ${formatted}`;
}

export function formatInterval(
  low: number | null | undefined,
  high: number | null | undefined,
  formatter: (v: number) => string,
): string {
  if (!isFiniteNumber(low) || !isFiniteNumber(high)) return 'n/a';
  return `[${formatter(low)}, ${formatter(high)}]`;
}

const STAT_LABELS: Record<string, string> = {
  z: 'z-statistic',
  t: 't-statistic',
  u: 'U-statistic',
  df: 'Degrees of freedom',
  n: 'Sample size (n)',
  p_value: 'p-value',
  q_value: 'q-value',
  min_q_value: 'Smallest q-value',
  diff: 'Difference',
  diff_pp: 'Difference (pp)',
  ci_low: 'CI lower bound',
  ci_high: 'CI upper bound',
  relative_lift_pct: 'Relative lift (%)',
  cohens_h: "Cohen's h",
  cohens_d: "Cohen's d",
  rank_biserial: 'Rank-biserial r',
  prob_superiority: 'P(B > A)',
  power: 'Statistical power',
  power_at_target: 'Power at target',
  tost_p: 'TOST equivalence p',
  score_p_value: 'Score p-value',
  welch_p_value: 'Welch t p-value',
  mann_whitney_p: 'Mann–Whitney U p',
  cluster_t: 'Cluster-robust t',
  n_clusters: 'Clusters (G)',
  design_effect_a: 'Design effect (A)',
  design_effect_b: 'Design effect (B)',
  threshold_pp: 'Action threshold (pp)',
  threshold: 'Action threshold',
  mde: 'MDE (80% power)',
  mde_pp: 'MDE (80% power, pp)',
  pooled_rate_pct: 'Pooled rate (%)',
  prior_alpha: 'Prior α',
  prior_beta: 'Prior β',
  n_groups: 'Groups',
  n_significant: 'Significant groups',
  fdr_q: 'FDR level (q)',
  homogeneity_p_value: 'Homogeneity p-value',
  naive_estimate: 'Raw estimate',
  adjusted_estimate: 'Adjusted estimate',
  naive_p_value: 'Raw p-value',
  adjusted_p_value: 'Adjusted p-value',
  naive_odds_ratio: 'Raw odds ratio',
  adjusted_odds_ratio: 'Adjusted odds ratio',
  max_vif: 'Largest VIF',
  r2: 'R² (adjusted model)',
  naive_r2: 'R² (raw model)',
  auc: 'ROC AUC (adjusted)',
  naive_auc: 'ROC AUC (raw)',
  mcfadden_r2: "McFadden's R²",
  breusch_pagan_p: 'Breusch–Pagan p',
  classical_p_value: 'Classical p-value',
  hc3_p_value: 'HC3 robust p-value',
  seasonal_strength: 'Seasonal strength',
  seasonal_p_value: 'Seasonality p-value',
  trend_strength: 'Trend strength',
  resid_sd: 'STL residual SD',
  n_changepoints: 'Changepoints',
  noise_sd: 'Noise SD',
  lag1_autocorrelation: 'Lag-1 autocorrelation',
  shift: 'Level shift',
  shift_ms: 'Level shift (ms)',
  shift_pct: 'Level shift (%)',
  shift_p_value: 'Shift p-value',
  level_shift: 'Level shift (intervention)',
  level_shift_ci_low: 'Level shift 95% CI low',
  level_shift_ci_high: 'Level shift 95% CI high',
  block_length: 'Bootstrap block length',
  variance_ratio: 'Residual SD ratio',
  variance_p_value: 'Spread-change p-value',
  backtest_coverage_80: 'Backtest 80% coverage',
  backtest_coverage_95: 'Backtest 95% coverage',
  backtest_windows: 'Backtest origins',
  mean_forecast: 'Mean forecast',
  aicc: 'AICc',
  horizon: 'Forecast horizon',
  forecast_resid_sd: 'Forecast residual SD',
  mean: 'Mean',
  median: 'Median',
  trimmed_mean: 'Trimmed mean',
  skew: 'Skewness (γ₁)',
  kurtosis: 'Excess kurtosis',
  sd: 'Standard deviation',
  iqr_fence: 'Classic 1.5×IQR upper fence',
  upper_fence: 'Active upper fence',
  medcouple: 'Medcouple (MC)',
  n_outliers: 'Flagged observations',
  n_medcouple_outliers: 'Medcouple-flagged',
  n_iqr_outliers: 'Classic 1.5×IQR flagged',
  n_log_iqr_outliers: 'Log-IQR flagged',
  n_clipped_qq: 'Clipped Q-Q points',
  top_0_1_pct_share: 'Top 0.1% share (%)',
  top_1_pct_share: 'Top 1% share (%)',
  top_0_1_pct_rows: 'Top 0.1% rows',
  top_1_pct_rows: 'Top 1% rows',
  gini: 'Gini coefficient',
  tail_dominated: 'Driven by a few orders',
  skew_body: 'Skewness excl. top 0.5%',
  kurtosis_body: 'Kurtosis excl. top 0.5%',
  // Event Impact (difference-in-differences) statistics that carry no unit in their key.
  pre_trend_p: 'Pre-event trend check p-value',
  gap_lag1_autocorr: 'Week-to-week echo in the gap (lag-1 autocorrelation)',
};

/** Unit suffix of a unit-carrying statistic key, as the text shown after its name and value. */
const DID_UNITS: Record<string, { name: string; suffix: string }> = {
  ms: { name: 'ms', suffix: ' ms' },
  pp: { name: 'percentage points', suffix: ' pp' },
  pct: { name: '%', suffix: '%' },
  usd: { name: 'USD', suffix: '' },
  // Reads correctly for the effect and for its drift per week.
  count: { name: 'daily count', suffix: '' },
  // A custom numeric column of an uploaded CSV: its unit is unknown, so none is shown.
  units: { name: '', suffix: '' },
};

const DID_STEMS: Record<string, string> = {
  att: 'Estimated effect on the treated group (difference-in-differences)',
  se: 'Standard error of that effect',
  gap_resid_sd: 'Typical week-to-week wobble in the gap',
  pre_trend_slope: 'Gap drift per week before the event',
};

const DID_KEY = /^(att|se|gap_resid_sd|pre_trend_slope)_(ms|pp|pct|usd|count|units)(_per_wk)?$/;

export function formatStatKey(key: string): string {
  const known = STAT_LABELS[key];
  if (known) return known;
  const did = DID_KEY.exec(key);
  if (did) {
    const [, stem, unit] = did;
    const { name } = DID_UNITS[unit];
    return name ? `${DID_STEMS[stem]} (${name})` : DID_STEMS[stem];
  }
  // Regression adds one raw and one adjusted coefficient per model term.
  const coefficient = /^(naive|adjusted)_(.+)$/.exec(key);
  if (coefficient) {
    const [, model, term] = coefficient;
    return `${model === 'naive' ? 'Raw' : 'Adjusted'} coefficient: ${term}`;
  }
  const words = key.replace(/_/g, ' ');
  return words.charAt(0).toUpperCase() + words.slice(1);
}

export function formatStatValue(key: string, value: number | null | undefined): string {
  if (!isFiniteNumber(value)) return 'n/a';
  const did = DID_KEY.exec(key);
  if (did) {
    const text = formatSigFigs(value, 3, false);
    return did[2] === 'usd' ? text.replace(/^(−?)/, '$1$') : `${text}${DID_UNITS[did[2]].suffix}`;
  }
  if (key.includes('p_value') || key.includes('q_value') || key.endsWith('_p')) {
    return formatPValue(value);
  }
  if (
    key === 'power' ||
    key === 'power_at_target' ||
    key === 'prob_superiority' ||
    key === 'backtest_coverage_80' ||
    key === 'backtest_coverage_95'
  ) {
    return formatPower(value);
  }
  if (key === 'r2' || key === 'auc') return value.toFixed(4);
  if (key === 'n' || key.startsWith('n_') || key === 'block_length' || key === 'backtest_windows') {
    return formatInt(value);
  }
  if (Math.abs(value) >= 1000) return value.toLocaleString('en-US', { maximumFractionDigits: 2 });
  if (Math.abs(value) > 0 && Math.abs(value) < 0.001) return value.toExponential(2);
  return String(Number(value.toFixed(4)));
}

export function isAbortError(err: unknown): boolean {
  return err instanceof DOMException && err.name === 'AbortError';
}

export function toModuleError(err: unknown): ModuleErrorState {
  if (err instanceof ApiError) {
    return { code: err.code, message: err.message };
  }
  if (err instanceof TypeError) {
    // fetch rejects with a TypeError when the server cannot be reached.
    return { code: 'request_failed', message: 'The API could not be reached.' };
  }
  if (err instanceof Error) {
    return { code: 'request_failed', message: err.message };
  }
  return { code: 'request_failed', message: 'An unexpected error occurred.' };
}
