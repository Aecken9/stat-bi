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
  iqr_fence: 'Upper IQR fence',
};

export function formatStatKey(key: string): string {
  const known = STAT_LABELS[key];
  if (known) return known;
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
  if (key.includes('p_value') || key.includes('q_value') || key.endsWith('_p')) {
    return formatPValue(value);
  }
  if (key === 'power' || key === 'power_at_target' || key === 'prob_superiority') {
    return formatPower(value);
  }
  if (key === 'r2' || key === 'auc') return value.toFixed(4);
  if (key === 'n' || key.startsWith('n_')) return formatInt(value);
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
