import type { components } from '../../api/types';
import type { MetricUnit } from './format';

export type Filters = components['schemas']['Filters'];
export type FilterOptionsResponse = components['schemas']['FilterOptionsResponse'];
export type StatLabOptionsResponse = components['schemas']['StatLabOptionsResponse'];
export type DatasetOverviewResponse = components['schemas']['DatasetOverviewResponse'];
export type MetricOption = components['schemas']['MetricOption'];
export type GroupOption = components['schemas']['GroupOption'];
export type OutcomeOption = components['schemas']['OutcomeOption'];
export type Grain = components['schemas']['MetricOption']['grain'];
export type SqlTraceEntry = components['schemas']['SqlTraceEntry'];
export type Interpretation = components['schemas']['Interpretation'];
export type StatLabPreset = components['schemas']['StatLabPreset'];
export type StatLabModuleId = StatLabPreset['module'];

export type HypothesisRequest = components['schemas']['HypothesisRequest'];
export type HypothesisResponse = components['schemas']['HypothesisResponse'];
export type RegressionRequest = components['schemas']['RegressionRequest'];
export type RegressionResponse = components['schemas']['RegressionResponse'];
export type Coef = components['schemas']['Coef'];
export type Vif = components['schemas']['Vif'];
export type TimeseriesRequest = components['schemas']['TimeseriesRequest'];
export type TimeseriesResponse = components['schemas']['TimeseriesResponse'];
export type DistributionRequest = components['schemas']['DistributionRequest'];
export type DistributionResponse = components['schemas']['DistributionResponse'];

export interface ModuleErrorState {
  code: string;
  message: string;
}

export interface SelectOption<T extends string = string> {
  value: T;
  label: string;
  hint?: string;
  unit?: MetricUnit;
  binary?: boolean;
  orderOnly?: boolean;
  defaultFamily?: 'ols' | 'logit';
}

/* -------------------------------------------------------------------------- */
/* Default NovaCart vocabulary (used while options load on novacart)          */
/* -------------------------------------------------------------------------- */

export const DEFAULT_NOVACART_OPTIONS: StatLabOptionsResponse = {
  dataset: 'novacart',
  filters: ['date', 'channels', 'regions', 'devices', 'tiers'],
  hypothesis: {
    metrics: [
      { name: 'converted', label: 'Conversion rate', kind: 'binary', grain: 'session' },
      { name: 'checkout_latency_ms', label: 'Checkout latency (ms)', kind: 'continuous', grain: 'session' },
      { name: 'gross_revenue', label: 'Order value (USD)', kind: 'continuous', grain: 'order' },
      { name: 'net_margin', label: 'Net margin (USD)', kind: 'continuous', grain: 'order' },
    ],
    group_by: [
      { name: 'month', grains: ['session', 'order'] },
      { name: 'quarter', grains: ['session', 'order'] },
      { name: 'channel', grains: ['session', 'order'] },
      { name: 'region', grains: ['session', 'order'] },
      { name: 'device', grains: ['session', 'order'] },
      { name: 'tier', grains: ['session', 'order'] },
      { name: 'promo', grains: ['order'] },
      { name: 'campaign_name', grains: ['session', 'order'] },
    ],
  },
  regression: {
    outcomes: [
      { name: 'net_margin', family: 'ols', grain: 'order' },
      { name: 'gross_revenue', family: 'ols', grain: 'order' },
      { name: 'converted', family: 'logit', grain: 'session' },
    ],
    predictors: [
      { name: 'promo', grains: ['order'] },
      { name: 'tenure_days', grains: ['session', 'order'] },
      { name: 'tier', grains: ['session', 'order'] },
      { name: 'channel', grains: ['session', 'order'] },
      { name: 'device', grains: ['session', 'order'] },
      { name: 'region', grains: ['session', 'order'] },
      { name: 'is_wholesale', grains: ['order'] },
    ],
  },
  timeseries: {
    metrics: [
      'sessions',
      'orders',
      'conversion_pct',
      'revenue',
      'net_margin',
      'aov',
      'checkout_latency_ms',
    ],
  },
  distribution: {
    metrics: ['gross_revenue', 'net_margin', 'checkout_latency_ms'],
  },
};

export const ALPHA_OPTIONS: readonly { value: number; label: string }[] = [
  { value: 0.01, label: '0.01 (99% CI)' },
  { value: 0.05, label: '0.05 (95% CI)' },
  { value: 0.1, label: '0.10 (90% CI)' },
];

export const NOVACART_MONTHS: readonly string[] = [
  '2025-12',
  '2026-01',
  '2026-02',
  '2026-03',
  '2026-04',
  '2026-05',
  '2026-06',
  '2026-07',
  '2026-08',
  '2026-09',
  '2026-10',
  '2026-11',
];

export const NOVACART_QUARTERS: readonly string[] = [
  '2025-Q4',
  '2026-Q1',
  '2026-Q2',
  '2026-Q3',
  '2026-Q4',
];

export const NOVACART_CAMPAIGNS: readonly string[] = [
  'Alumni Pilot',
  'Cart Recovery',
  'Weekly Newsletter',
  'VIP Early Access',
  'Shopping Feed',
  'Holiday Search',
  'Friend Referral',
  'Brand Search Core',
  'Win-Back Series',
  'Non-Brand Generic',
  'Affiliate Network',
  'Long-Tail Search',
  'Competitor Conquest',
  'Retargeting Carousel',
  'Prospecting Video',
  'Lookalike Audiences',
  'Story Ads Test',
  'Influencer Collab',
];

const GROUP_BY_LABELS: Record<string, string> = {
  month: 'Month',
  quarter: 'Quarter',
  channel: 'Acquisition Channel',
  region: 'Region',
  device: 'Device',
  tier: 'Customer Tier',
  promo: 'Promo Code (SAVE20 vs none)',
  campaign_name: 'Campaign Name',
};

const OUTCOME_LABELS: Record<string, string> = {
  net_margin: 'Net Margin (USD)',
  gross_revenue: 'Gross Revenue (USD)',
  converted: 'Converted (0/1)',
};

const PREDICTOR_LABELS: Record<string, string> = {
  promo: 'Promo (SAVE20)',
  tenure_days: 'Customer Tenure (days)',
  tier: 'Customer Tier',
  channel: 'Channel',
  device: 'Device',
  region: 'Region',
  is_wholesale: 'Wholesale Order',
};

const TIMESERIES_LABELS: Record<string, string> = {
  checkout_latency_ms: 'Checkout Latency (ms)',
  sessions: 'Sessions',
  orders: 'Orders',
  conversion_pct: 'Conversion Rate (%)',
  revenue: 'Revenue (USD)',
  net_margin: 'Net Margin (USD)',
  aov: 'Average Order Value (USD)',
  rows: 'Row Count per Period',
};

const DISTRIBUTION_LABELS: Record<string, string> = {
  gross_revenue: 'Gross Revenue / Order Value (USD)',
  net_margin: 'Net Margin (USD)',
  checkout_latency_ms: 'Checkout Latency (ms)',
};

export function formatGroupByLabel(name: string): string {
  if (GROUP_BY_LABELS[name]) return GROUP_BY_LABELS[name];
  if (name.endsWith(':month')) {
    return `${name.slice(0, -':month'.length)} (Month)`;
  }
  if (name.endsWith(':quarter')) {
    return `${name.slice(0, -':quarter'.length)} (Quarter)`;
  }
  return name;
}

export function formatOutcomeLabel(name: string): string {
  return OUTCOME_LABELS[name] ?? name;
}

export function formatPredictorLabel(name: string): string {
  return PREDICTOR_LABELS[name] ?? name;
}

export function formatTimeseriesMetricLabel(name: string): string {
  return TIMESERIES_LABELS[name] ?? name;
}

export function formatDistributionMetricLabel(name: string): string {
  return DISTRIBUTION_LABELS[name] ?? name;
}

function deriveMonthPeriods(minIso: string, maxIso: string): string[] {
  const [yMinStr, mMinStr] = minIso.split('-');
  const [yMaxStr, mMaxStr] = maxIso.split('-');
  let y = Number(yMinStr);
  let m = Number(mMinStr);
  const yMax = Number(yMaxStr);
  const mMax = Number(mMaxStr);
  if (!Number.isInteger(y) || !Number.isInteger(m) || !Number.isInteger(yMax) || !Number.isInteger(mMax)) {
    return [];
  }
  const months: string[] = [];
  let guard = 0;
  while ((y < yMax || (y === yMax && m <= mMax)) && guard < 120) {
    months.push(`${y}-${String(m).padStart(2, '0')}`);
    m += 1;
    if (m > 12) {
      m = 1;
      y += 1;
    }
    guard += 1;
  }
  return months;
}

function deriveQuarterPeriods(minIso: string, maxIso: string): string[] {
  const months = deriveMonthPeriods(minIso, maxIso);
  const seen = new Set<string>();
  const quarters: string[] = [];
  for (const ym of months) {
    const [yStr, mStr] = ym.split('-');
    const q = Math.floor((Number(mStr) - 1) / 3) + 1;
    const key = `${yStr}-Q${q}`;
    if (!seen.has(key)) {
      seen.add(key);
      quarters.push(key);
    }
  }
  return quarters;
}

export function getGroupChoices(
  groupBy: string,
  filterOptions: FilterOptionsResponse | null,
  overviewData?: DatasetOverviewResponse | null,
  dataset = 'novacart',
): string[] {
  if (dataset === 'novacart') {
    switch (groupBy) {
      case 'month':
        return [...NOVACART_MONTHS];
      case 'quarter':
        return [...NOVACART_QUARTERS];
      case 'channel':
        return filterOptions?.channels.length
          ? [...filterOptions.channels]
          : ['Organic Search', 'Paid Search', 'Paid Social', 'Email', 'Referral', 'Direct'];
      case 'region':
        return filterOptions?.regions.length
          ? [...filterOptions.regions]
          : ['Northeast', 'Southeast', 'Midwest', 'Southwest', 'West', 'Pacific NW'];
      case 'device':
        return filterOptions?.devices.length
          ? [...filterOptions.devices]
          : ['desktop', 'mobile', 'tablet'];
      case 'tier':
        return filterOptions?.tiers.length
          ? [...filterOptions.tiers]
          : ['Standard', 'Plus', 'VIP'];
      case 'promo':
        return ['none', 'SAVE20'];
      case 'campaign_name':
        return [...NOVACART_CAMPAIGNS];
      default:
        return [];
    }
  }

  if (!overviewData) return [];

  if (groupBy.endsWith(':month') || groupBy.endsWith(':quarter')) {
    const isQuarter = groupBy.endsWith(':quarter');
    const colName = groupBy.replace(/:(month|quarter)$/, '');
    const dateCard =
      overviewData.cards.find(
        (c) => c.role === 'date' && c.column === colName,
      ) ?? overviewData.cards.find((c) => c.role === 'date');
    if (dateCard && dateCard.role === 'date') {
      const minDate = dateCard.min ?? dateCard.series[0]?.period;
      const maxDate =
        dateCard.max ?? dateCard.series[dateCard.series.length - 1]?.period;
      if (minDate && maxDate) {
        return isQuarter
          ? deriveQuarterPeriods(minDate, maxDate)
          : deriveMonthPeriods(minDate, maxDate);
      }
    }
    return [];
  }

  const catCard = overviewData.cards.find(
    (c) => c.role === 'categorical' && c.column === groupBy,
  );
  if (catCard && catCard.role === 'categorical') {
    return catCard.top.map((item) => item.value);
  }
  return [];
}

export function getDefaultGroupPair(
  groupBy: string,
  filterOptions: FilterOptionsResponse | null,
  overviewData?: DatasetOverviewResponse | null,
  dataset = 'novacart',
): [string, string] {
  if (dataset === 'novacart') {
    if (groupBy === 'month') return ['2026-10', '2026-11'];
    if (groupBy === 'quarter') return ['2026-Q2', '2026-Q3'];
    if (groupBy === 'promo') return ['none', 'SAVE20'];
  }
  const choices = getGroupChoices(groupBy, filterOptions, overviewData, dataset);
  if (
    dataset !== 'novacart' &&
    (groupBy.endsWith(':month') || groupBy.endsWith(':quarter')) &&
    choices.length >= 2
  ) {
    return [choices[choices.length - 2], choices[choices.length - 1]];
  }
  return [choices[0] ?? '', choices[1] ?? choices[0] ?? ''];
}

export function getMetricUnit(metric: string): MetricUnit {
  switch (metric) {
    case 'converted':
    case 'conversion_pct':
      return 'pct';
    case 'gross_revenue':
    case 'net_margin':
    case 'revenue':
    case 'aov':
      return 'usd';
    case 'checkout_latency_ms':
      return 'ms';
    case 'sessions':
    case 'orders':
    case 'rows':
      return 'count';
    default:
      return 'number';
  }
}

/* -------------------------------------------------------------------------- */
/* Narrowed local types for open API.md v1 shapes (Pin 4 + fixtures)          */
/* -------------------------------------------------------------------------- */

export interface HistogramPayload {
  bin_edges: number[];
  counts: number[];
}

export interface KdePayload {
  x: number[];
  density: number[];
}

export interface QqPayload {
  theoretical: number[];
  sample: number[];
}

export interface FunnelEnvelope {
  n: number[];
  lo95_pct: number[];
  hi95_pct: number[];
  lo998_pct: number[];
  hi998_pct: number[];
}

export interface BinaryGroupSummary {
  name: string;
  n: number;
  successes: number;
  rate_pct: number;
  ci_low: number | null;
  ci_high: number | null;
}

export interface BinaryHypothesisResult {
  test: 'two_proportion_z';
  reason: string;
  groups: BinaryGroupSummary[];
  diff_pp: number | null;
  relative_lift_pct: number | null;
  ci_low: number | null;
  ci_high: number | null;
  z: number | null;
  p_value: number | null;
  alpha: number;
  significant: boolean;
  cohens_h: number | null;
  power: number | null;
  mde_pp: number | null;
}

export interface ContinuousGroupSummary {
  name: string;
  n: number;
  mean: number | null;
  median: number | null;
  sd: number | null;
  ci_low: number | null;
  ci_high: number | null;
}

export interface ContinuousHypothesisResult {
  test: 'welch_t' | 'mann_whitney_u';
  reason: string;
  estimand?: string | null;
  groups: ContinuousGroupSummary[];
  diff: number | null;
  relative_lift_pct: number | null;
  ci_low: number | null;
  ci_high: number | null;
  t?: number | null;
  u?: number | null;
  df?: number | null;
  p_value: number | null;
  alpha: number;
  significant: boolean;
  cohens_d?: number | null;
  rank_biserial?: number | null;
  power: number | null;
  mde: number | null;
  mde_units?: string | null;
}

export interface MultiGroupRow {
  name: string;
  n: number;
  successes: number;
  rate_pct: number;
  ci_low: number | null;
  ci_high: number | null;
  shrunk_pct: number | null;
  p_value: number | null;
  q_value: number | null;
  significant: boolean;
}

export interface MultiGroupHypothesisResult {
  test: 'bh_fdr_vs_pooled';
  reason: string;
  pooled_rate_pct: number;
  alpha: number;
  n_significant: number;
  groups: MultiGroupRow[];
}

export type NarrowedHypothesisResult =
  | BinaryHypothesisResult
  | ContinuousHypothesisResult
  | MultiGroupHypothesisResult;

export interface HypothesisChartsPayload {
  group_rates?: BinaryGroupSummary[];
  group_summaries?: ContinuousGroupSummary[];
  bootstrap_diff_pp?: HistogramPayload;
  bootstrap_diff?: HistogramPayload;
  funnel?: FunnelEnvelope;
}

export interface RegressionChartsPayload {
  promo_share_pct_by_tier?: Record<string, number>;
  residuals?: {
    fitted: number[];
    resid: number[];
  };
}

export function narrowHypothesisResult(
  raw: Record<string, unknown>,
): NarrowedHypothesisResult | null {
  const test = raw.test;
  if (
    test === 'two_proportion_z' ||
    test === 'welch_t' ||
    test === 'mann_whitney_u' ||
    test === 'bh_fdr_vs_pooled'
  ) {
    return raw as unknown as NarrowedHypothesisResult;
  }
  return null;
}
