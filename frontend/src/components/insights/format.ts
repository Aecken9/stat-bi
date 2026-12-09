import type { components } from '../../api/types';
import type { VerdictDirection } from '../explain';

export type Verdict = components['schemas']['Verdict'];
export type DollarImpact = components['schemas']['DollarImpact'];
export type ExploreFamily = components['schemas']['ExploreFinding']['family'];
export type ComparisonMode = NonNullable<components['schemas']['WhatChangedRequest']['comparison_mode']>;
export type StatLabPreset = components['schemas']['StatLabPreset'];
export type StatLabOptionsResponse = components['schemas']['StatLabOptionsResponse'];

const MINUS = '−';

export function verdictDirection(verdict: Verdict): VerdictDirection {
  if (verdict.estimate === null || verdict.estimate === undefined) return 'neutral';
  if (Math.abs(verdict.estimate) < 1e-12) return 'neutral';
  return verdict.estimate > 0 ? 'up' : 'down';
}

export function formatPOrQ(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return 'n/a';
  if (value < 0.001) return '< 0.001';
  if (value < 0.01) return value.toFixed(4);
  return value.toFixed(3);
}

/** Format a labeled p/q statistic cleanly: "q < 0.001" instead of "q = < 0.001". */
export function formatStatLabel(symbol: string, value: number | null | undefined): string {
  const formatted = formatPOrQ(value);
  if (formatted.startsWith('<')) return `${symbol} ${formatted}`;
  return `${symbol} = ${formatted}`;
}

export function formatSigNum(value: number): string {
  const abs = Math.abs(value);
  if (abs === 0) return '0';
  if (abs >= 1000) {
    return abs.toLocaleString('en-US', { maximumSignificantDigits: 3 });
  }
  return Number(abs.toPrecision(3)).toString();
}

export function formatSignedEstimate(
  value: number | null | undefined,
  unit: Verdict['unit'],
): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return 'n/a';
  const sign = value < 0 ? MINUS : '+';
  const mag = formatSigNum(value);
  switch (unit) {
    case 'usd':
      return `${sign}$${mag}`;
    case 'pp':
      return `${sign}${mag} pp`;
    case 'pct':
      return `${sign}${mag}%`;
    case 'ms':
      return `${sign}${mag} ms`;
    case 'count':
      return `${sign}${mag}`;
    case 'units':
    default:
      return `${sign}${mag}`;
  }
}

export function formatSignedInterval(
  low: number | null | undefined,
  high: number | null | undefined,
  unit: Verdict['unit'],
): string | null {
  if (
    low === null ||
    low === undefined ||
    high === null ||
    high === undefined ||
    !Number.isFinite(low) ||
    !Number.isFinite(high)
  ) {
    return null;
  }
  return `[${formatSignedEstimate(low, unit)}, ${formatSignedEstimate(high, unit)}]`;
}

export function formatCompactUsdPerMonth(value: number): string {
  const sign = value < 0 ? MINUS : '+';
  const abs = Math.abs(value);
  if (abs >= 1_000_000) {
    return `${sign}$${(abs / 1_000_000).toPrecision(3)}M/mo`;
  }
  if (abs >= 1_000) {
    return `${sign}$${(abs / 1_000).toPrecision(3)}k/mo`;
  }
  return `${sign}$${Math.round(abs).toLocaleString('en-US')}/mo`;
}

/** Dollar figures are associations with the observed movement, never a promised causal effect. */
export function formatAssociatedUsdPerMonth(value: number): string {
  return `Associated with ${formatCompactUsdPerMonth(value)}`;
}

export interface FindingScope {
  kind: 'window' | 'range';
  label: string;
}

/**
 * What period a finding is about: period-comparison findings (rate-vs-mix and the window AOV /
 * margin comparisons) describe the comparison window; changepoints, associations, campaign and
 * segment scans use the whole filtered date range.
 */
export function findingScope(
  finding: { id: string; family: ExploreFamily },
  comparisonWindow: string | null | undefined,
): FindingScope {
  const windowed =
    finding.family === 'rate_mix' ||
    (finding.family === 'segment_diff' && finding.id.includes('window'));
  if (windowed && comparisonWindow) {
    return { kind: 'window', label: `Window: ${comparisonWindow}` };
  }
  return { kind: 'range', label: 'Whole date range' };
}

export const FAMILY_LABELS: Record<ExploreFamily, string> = {
  rate_mix: 'Rate vs. mix',
  segment_diff: 'Segment diff',
  changepoint: 'Changepoint',
  association: 'Association',
};

export const MODULE_LABELS: Record<StatLabPreset['module'], string> = {
  hypothesis: 'Hypothesis studio',
  regression: 'Driver studio',
  timeseries: 'Time Series studio',
  distribution: 'Distribution studio',
  event_impact: 'Event Impact studio',
};

/**
 * `event_impact` handoffs are available only when the dataset offers the Event Impact studio
 * (`statLabOptions.event_impact` is populated), so clicking never opens an empty tab.
 */
export function isStudioHandoffAvailable(
  preset: StatLabPreset,
  statLabOptions: StatLabOptionsResponse | null,
): boolean {
  if (preset.module === 'event_impact') {
    return Boolean(statLabOptions?.event_impact);
  }
  return true;
}

export function formatVerdictDetail(verdict: Verdict): string {
  const parts: string[] = [];
  const ci = formatSignedInterval(verdict.ci_low, verdict.ci_high, verdict.unit);
  if (ci) {
    parts.push(`${Math.round(verdict.ci_level * 100)}% CI ${ci}`);
  }
  if (verdict.p_value !== null && verdict.p_value !== undefined) {
    parts.push(formatStatLabel('p', verdict.p_value));
  }
  if (verdict.threshold !== null && verdict.threshold !== undefined) {
    parts.push(`threshold ±${verdict.threshold}`);
  }
  return parts.join(' · ');
}
