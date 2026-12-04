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

export function formatInterval(
  low: number | null | undefined,
  high: number | null | undefined,
  formatter: (v: number) => string,
): string {
  if (!isFiniteNumber(low) || !isFiniteNumber(high)) return 'n/a';
  return `[${formatter(low)}, ${formatter(high)}]`;
}

export function formatStatKey(key: string): string {
  const known: Record<string, string> = {
    z: 'z-statistic',
    t: 't-statistic',
    u: 'U-statistic',
    df: 'Degrees of freedom',
    p_value: 'p-value',
    q_value: 'q-value',
    min_q_value: 'Min q-value',
    diff_pp: 'Difference (pp)',
    diff: 'Difference',
    cohens_h: "Cohen's h",
    cohens_d: "Cohen's d",
    rank_biserial: 'Rank-biserial r',
    power: 'Statistical power',
    mde_pp: 'MDE (80% power, pp)',
    mde: 'MDE (80% power)',
    naive_promo: 'Naive promo coef',
    adjusted_promo: 'Adjusted promo coef',
    adjusted_p_value: 'Adjusted p-value',
    r2: 'R²',
    auc: 'ROC AUC',
    max_vif: 'Max VIF',
    shift_ms: 'Level shift (ms)',
    shift_pct: 'Level shift (%)',
    resid_sd: 'STL residual SD',
    forecast_resid_sd: 'Forecast residual SD',
    iqr_fence: 'Upper IQR fence',
    mean: 'Mean',
    median: 'Median',
    skew: 'Skewness (γ₁)',
    kurtosis: 'Excess kurtosis',
    n: 'Sample size (n)',
  };
  if (known[key]) return known[key];
  return key
    .replace(/_/g, ' ')
    .replace(/\b\w/g, (ch) => ch.toUpperCase());
}

export function formatStatValue(key: string, value: number | null | undefined): string {
  if (!isFiniteNumber(value)) return 'n/a';
  if (key.includes('p_value') || key.includes('q_value')) {
    return formatPValue(value);
  }
  if (key === 'power') return formatPower(value);
  if (key === 'r2' || key === 'auc') return value.toFixed(4);
  if (key === 'n' || key === 'n_tests' || key === 'n_rejected') return formatInt(value);
  if (Math.abs(value) >= 1000) return value.toLocaleString('en-US', { maximumFractionDigits: 2 });
  if (Math.abs(value) > 0 && Math.abs(value) < 0.001) return value.toExponential(2);
  return value.toFixed(4).replace(/\.?0+$/, '');
}

export function isAbortError(err: unknown): boolean {
  return err instanceof DOMException && err.name === 'AbortError';
}

export function toModuleError(err: unknown): ModuleErrorState {
  if (err instanceof ApiError) {
    return { code: err.code, message: err.message };
  }
  if (err instanceof Error) {
    return { code: 'request_failed', message: err.message };
  }
  return { code: 'request_failed', message: 'An unexpected error occurred.' };
}
