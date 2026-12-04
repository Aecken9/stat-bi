import type { components } from '../../api/types';

export type Filters = components['schemas']['Filters'];
export type FilterOptionsResponse = components['schemas']['FilterOptionsResponse'];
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
  unit?: 'pct' | 'usd' | 'ms' | 'count';
  binary?: boolean;
  orderOnly?: boolean;
  defaultFamily?: 'ols' | 'logit';
}

/* -------------------------------------------------------------------------- */
/* Stat Lab vocabulary (docs/contracts/API.md §3 Wave 2 pins)                  */
/* -------------------------------------------------------------------------- */

export const HYPOTHESIS_METRICS: readonly SelectOption[] = [
  {
    value: 'converted',
    label: 'Conversion Rate',
    hint: 'Binary · per session',
    unit: 'pct',
    binary: true,
  },
  {
    value: 'checkout_latency_ms',
    label: 'Checkout Latency (ms)',
    hint: 'Continuous · per session',
    unit: 'ms',
    binary: false,
  },
  {
    value: 'gross_revenue',
    label: 'Gross Revenue / AOV',
    hint: 'Continuous · per order',
    unit: 'usd',
    binary: false,
  },
  {
    value: 'net_margin',
    label: 'Net Margin',
    hint: 'Continuous · per order',
    unit: 'usd',
    binary: false,
  },
];

export const HYPOTHESIS_GROUP_BYS: readonly SelectOption[] = [
  { value: 'month', label: 'Month' },
  { value: 'quarter', label: 'Quarter' },
  { value: 'channel', label: 'Acquisition Channel' },
  { value: 'region', label: 'Region' },
  { value: 'device', label: 'Device' },
  { value: 'tier', label: 'Customer Tier' },
  { value: 'promo', label: 'Promo Code (SAVE20 vs none)', orderOnly: true },
  { value: 'campaign_name', label: 'Campaign Name' },
];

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

export const REGRESSION_OUTCOMES: readonly SelectOption[] = [
  {
    value: 'net_margin',
    label: 'Net Margin (USD)',
    hint: 'Per order · OLS',
    unit: 'usd',
    defaultFamily: 'ols',
  },
  {
    value: 'gross_revenue',
    label: 'Gross Revenue (USD)',
    hint: 'Per order · OLS',
    unit: 'usd',
    defaultFamily: 'ols',
  },
  {
    value: 'converted',
    label: 'Converted (0/1)',
    hint: 'Per session · Logistic',
    unit: 'pct',
    defaultFamily: 'logit',
  },
];

export const REGRESSION_FEATURES: readonly SelectOption[] = [
  { value: 'promo', label: 'Promo (SAVE20)', orderOnly: true },
  { value: 'tenure_days', label: 'Customer Tenure (days)' },
  { value: 'tier', label: 'Customer Tier' },
  { value: 'channel', label: 'Channel' },
  { value: 'device', label: 'Device' },
  { value: 'region', label: 'Region' },
  { value: 'is_wholesale', label: 'Wholesale Order', orderOnly: true },
];

export const TIMESERIES_METRICS: readonly SelectOption[] = [
  { value: 'checkout_latency_ms', label: 'Checkout Latency (ms)', unit: 'ms' },
  { value: 'sessions', label: 'Sessions', unit: 'count' },
  { value: 'orders', label: 'Orders', unit: 'count' },
  { value: 'conversion_pct', label: 'Conversion Rate (%)', unit: 'pct' },
  { value: 'revenue', label: 'Revenue (USD)', unit: 'usd' },
  { value: 'net_margin', label: 'Net Margin (USD)', unit: 'usd' },
  { value: 'aov', label: 'Average Order Value (USD)', unit: 'usd' },
];

export const DISTRIBUTION_METRICS: readonly SelectOption[] = [
  { value: 'gross_revenue', label: 'Gross Revenue / Order Value (USD)', unit: 'usd' },
  { value: 'net_margin', label: 'Net Margin (USD)', unit: 'usd' },
  { value: 'checkout_latency_ms', label: 'Checkout Latency (ms)', unit: 'ms' },
];

export function getGroupChoices(
  groupBy: string,
  filterOptions: FilterOptionsResponse | null,
): string[] {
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

export function getDefaultGroupPair(
  groupBy: string,
  filterOptions: FilterOptionsResponse | null,
): [string, string] {
  if (groupBy === 'month') return ['2026-10', '2026-11'];
  if (groupBy === 'quarter') return ['2026-Q2', '2026-Q3'];
  if (groupBy === 'promo') return ['none', 'SAVE20'];
  const choices = getGroupChoices(groupBy, filterOptions);
  return [choices[0] ?? '', choices[1] ?? choices[0] ?? ''];
}

export function isBinaryHypothesisMetric(metric: string): boolean {
  return metric === 'converted';
}

export function isOrderLevelHypothesisMetric(metric: string): boolean {
  return metric === 'gross_revenue' || metric === 'net_margin';
}

export function getMetricUnit(metric: string): 'pct' | 'usd' | 'ms' | 'count' {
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
    default:
      return 'count';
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
