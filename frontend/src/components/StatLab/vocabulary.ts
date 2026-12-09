/**
 * Turns the `/api/statlab/options/{dataset}` vocabulary into form defaults, labels
 * and group values. NovaCart keeps its curated labels, units and default
 * comparisons; an uploaded dataset shows its own column names and plain numbers,
 * even when a column happens to share a NovaCart name.
 */
import { DEFAULT_DATASET } from '../../state/urlSync';
import type { MetricUnit } from './format';
import type {
  DatasetOverviewResponse,
  Filters,
  StatLabOptionsResponse,
  StatLabPreset,
} from './types';

/** Rows needed per group before a two-group comparison can run. */
const MIN_GROUP_ROWS = 30;

export function isNovaCart(dataset: string): boolean {
  return dataset === DEFAULT_DATASET;
}

/**
 * The request a preset stands for: its `params` unchanged plus its filters
 * (API.md Wave 3 pin 4b). The API validates it, so nothing is filled in here.
 */
export function presetRequest<T>(preset: StatLabPreset): T {
  return { ...preset.params, filters: preset.filters } as unknown as T;
}

/** `preferred` when NovaCart offers it, else the dataset's first entry. */
export function pickDefault(
  dataset: string,
  names: readonly string[],
  preferred: string,
): string {
  if (isNovaCart(dataset) && names.includes(preferred)) return preferred;
  return names[0] ?? '';
}

/* -------------------------------------------------------------------------- */
/* Labels and units                                                           */
/* -------------------------------------------------------------------------- */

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
};

const DISTRIBUTION_LABELS: Record<string, string> = {
  gross_revenue: 'Gross Revenue / Order Value (USD)',
  net_margin: 'Net Margin (USD)',
  checkout_latency_ms: 'Checkout Latency (ms)',
};

function novaCartLabel(
  dataset: string,
  table: Record<string, string>,
  name: string,
): string {
  return isNovaCart(dataset) ? (table[name] ?? name) : name;
}

export function groupByLabel(dataset: string, name: string): string {
  if (isNovaCart(dataset)) return GROUP_BY_LABELS[name] ?? name;
  const match = /^(.*):(month|quarter)$/.exec(name);
  if (!match) return name;
  return `${match[1]} (by ${match[2]})`;
}

export function outcomeLabel(dataset: string, name: string): string {
  return novaCartLabel(dataset, OUTCOME_LABELS, name);
}

export function predictorLabel(dataset: string, name: string): string {
  return novaCartLabel(dataset, PREDICTOR_LABELS, name);
}

export function distributionLabel(dataset: string, name: string): string {
  return novaCartLabel(dataset, DISTRIBUTION_LABELS, name);
}

/**
 * Uploads: `rows` counts rows; any other metric is the mean per period (pin 4c).
 * A numeric column itself named `rows` is listed under the alias `rows:mean`
 * (with `_` appended while that is another column's name).
 */
export function timeseriesLabel(
  dataset: string,
  name: string,
  numericColumns: readonly string[],
): string {
  if (isNovaCart(dataset)) return TIMESERIES_LABELS[name] ?? name;
  if (name === 'rows') return 'Row count per period';
  const isRowsAlias = /^rows:mean_*$/.test(name) && !numericColumns.includes(name);
  return `${isRowsAlias ? 'rows' : name} (mean per period)`;
}

export function metricUnit(dataset: string, metric: string): MetricUnit {
  if (!isNovaCart(dataset)) return 'number';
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

/** Short unit text for axis titles and hovers; plain upload columns have none. */
export function unitText(unit: MetricUnit): string {
  switch (unit) {
    case 'usd':
      return 'USD';
    case 'pct':
      return '%';
    case 'number':
      return '';
    default:
      return unit;
  }
}

const PRESET_METRIC_LABELS: Record<string, string> = {
  ...TIMESERIES_LABELS,
  ...DISTRIBUTION_LABELS,
  ...OUTCOME_LABELS,
  converted: 'Conversion rate',
  gross_revenue: 'Order value (USD)',
};

const PRESET_PARAM_LABELS: Record<string, string> = {
  metric: 'Metric',
  group_by: 'Group by',
  groups: 'Groups',
  alpha: 'α',
  threshold: 'Action threshold',
  continuous_method: 'Method',
  cluster_by: 'Clustered by',
  outcome: 'Outcome',
  predictors: 'Predictor',
  controls: 'Controls',
  family: 'Model',
  trim_pct: 'Trim',
  segment: 'Segment',
  qq: 'Q-Q scale',
  freq: 'Frequency',
  horizon: 'Forecast horizon',
  statistic: 'Statistic',
  event_date: 'Event date',
  segment_by: 'Segment by',
  treated: 'Treated',
  control: 'Control',
  pre_weeks: 'Weeks before',
  post_weeks: 'Weeks after',
};

const PRESET_VALUE_LABELS: Record<string, Record<string, string>> = {
  family: { ols: 'linear (OLS)', logit: 'logistic' },
  freq: { D: 'daily', W: 'weekly', M: 'monthly' },
  segment_by: { device: 'Device', channel: 'Channel', region: 'Region', tier: 'Customer Tier' },
  continuous_method: {
    welch_bca: 'Mean (Welch + BCa)',
    quantile: 'Median difference',
    mann_whitney: 'Mann–Whitney rank',
  },
  statistic: { mean: 'mean', p75: '75th pct (p75)', p95: '95th pct (p95)' },
  segment: { all: 'All orders', retail: 'Retail', wholesale: 'Wholesale' },
  qq: { lognormal: 'Log-normal', normal: 'Normal' },
};

/** A preset's parameters in words; an upload's column names stay as they are. */
export function describePreset(preset: StatLabPreset): string {
  const dataset = preset.filters.dataset;
  const name = (key: string, value: unknown): string => {
    const text = String(value);
    if (key === 'metric') return novaCartLabel(dataset, PRESET_METRIC_LABELS, text);
    if (key === 'outcome') return outcomeLabel(dataset, text);
    if (key === 'predictors' || key === 'controls') return predictorLabel(dataset, text);
    if (key === 'group_by') return groupByLabel(dataset, text);
    if (key === 'trim_pct') return `${text}%`;
    if (key === 'horizon') return `${text} periods`;
    return PRESET_VALUE_LABELS[key]?.[text] ?? text;
  };
  return Object.entries(preset.params)
    .filter(([, value]) => value !== null && value !== undefined)
    .map(([key, value]) => {
      const values: unknown[] = Array.isArray(value) ? value : [value];
      const shown = values.map((v) => name(key, v)).join(', ');
      return `${PRESET_PARAM_LABELS[key] ?? key}: ${shown || 'none'}`;
    })
    .join(' · ');
}

/* -------------------------------------------------------------------------- */
/* Group values for the two-group hypothesis form                             */
/* -------------------------------------------------------------------------- */

export interface GroupValueSource {
  options: StatLabOptionsResponse;
  filters: Filters;
  overview: DatasetOverviewResponse | null;
}

/**
 * Values the form offers for `groupBy`: what the grouping takes on the whole
 * dataset, as the options list them (API.md Wave 4 pin 2).
 */
export function getGroupChoices(groupBy: string, source: GroupValueSource): string[] {
  const group = source.options.hypothesis.group_by.find((g) => g.name === groupBy);
  return [...(group?.values ?? [])];
}

type DatePart = 'month' | 'quarter';

function datePartOf(groupBy: string, dateColumn: string | null | undefined): DatePart | null {
  if (!dateColumn) return null;
  if (groupBy === `${dateColumn}:month`) return 'month';
  if (groupBy === `${dateColumn}:quarter`) return 'quarter';
  return null;
}

/** `2026-10` or `2026-Q4`, the way the API names date-part groups. */
function periodKey(year: number, monthIndex: number, part: DatePart): string {
  const y = String(year).padStart(4, '0');
  return part === 'month'
    ? `${y}-${String(monthIndex + 1).padStart(2, '0')}`
    : `${y}-Q${Math.floor(monthIndex / 3) + 1}`;
}

function monthNumber(iso: string): number {
  return Number(iso.slice(0, 4)) * 12 + Number(iso.slice(5, 7)) - 1;
}

function keyOfDay(iso: string, part: DatePart): string {
  const n = monthNumber(iso);
  return periodKey(Math.floor(n / 12), n % 12, part);
}

function dateCardOf(overview: DatasetOverviewResponse) {
  const card = overview.cards.find((c) => c.column === overview.date_column);
  return card?.role === 'date' ? card : null;
}

/** The periods the global date filters reach into. */
function insideFilters(choices: string[], part: DatePart, filters: Filters): string[] {
  const first = filters.date_from ? keyOfDay(filters.date_from, part) : null;
  const last = filters.date_to ? keyOfDay(filters.date_to, part) : null;
  return choices.filter((c) => (first === null || c >= first) && (last === null || c <= last));
}

/** The groups a comparison can draw on: date-part groups only where the date filters reach. */
export function reachableChoices(
  groupBy: string,
  choices: string[],
  { options, overview, filters }: GroupValueSource,
): string[] {
  const part =
    overview && !isNovaCart(options.dataset) ? datePartOf(groupBy, overview.date_column) : null;
  return part ? insideFilters(choices, part, filters) : choices;
}

/** `2026-03-14` shifted by whole days. */
function shiftDay(iso: string, days: number): string {
  const date = new Date(`${iso.slice(0, 10)}T00:00:00Z`);
  date.setUTCDate(date.getUTCDate() + days);
  return date.toISOString().slice(0, 10);
}

/** Whether a global date filter keeps only part of the period `key`. */
function cutByFilters(
  key: string,
  part: DatePart,
  filters: Filters,
  overview: DatasetOverviewResponse,
): boolean {
  const card = dateCardOf(overview);
  // A bound cuts a period when the day just beyond it belongs to the same one.
  const cuts = (bound: string, beyond: number) =>
    keyOfDay(bound, part) === key && keyOfDay(shiftDay(bound, beyond), part) === key;
  const { date_from: from, date_to: to } = filters;
  return Boolean(
    (from && card?.min && from > card.min && cuts(from, -1)) ||
      (to && card?.max && to < card.max && cuts(to, 1)),
  );
}

/** NovaCart's categorical groupings that a global filter can narrow. */
const FILTERED_GROUPS: Record<string, 'channels' | 'regions' | 'devices' | 'tiers'> = {
  channel: 'channels',
  region: 'regions',
  device: 'devices',
  tier: 'tiers',
};

export function getDefaultGroupPair(
  groupBy: string,
  source: GroupValueSource,
): [string, string] {
  const novaCart = isNovaCart(source.options.dataset);
  if (novaCart) {
    if (groupBy === 'month') return ['2026-10', '2026-11'];
    if (groupBy === 'quarter') return ['2026-Q2', '2026-Q3'];
    if (groupBy === 'promo') return ['none', 'SAVE20'];
  }
  const choices = getGroupChoices(groupBy, source);
  const { overview, filters } = source;
  const part = overview && !novaCart ? datePartOf(groupBy, overview.date_column) : null;

  if (overview && part && choices.length >= 2) {
    // Compare the two latest filtered periods that look large enough to test.
    const rows = new Map<string, number>();
    for (const point of dateCardOf(overview)?.series ?? []) {
      const key = keyOfDay(point.period, part);
      rows.set(key, (rows.get(key) ?? 0) + point.count);
    }
    const inside = insideFilters(choices, part, filters);
    const large = inside.filter((c) => (rows.get(c) ?? 0) >= MIN_GROUP_ROWS);
    // Row counts are unfiltered, so a period the filters cut may be much smaller.
    const whole = large.filter((c) => !cutByFilters(c, part, filters, overview));
    const candidates = [whole, large, inside].find((list) => list.length >= 2) ?? choices;
    const [a, b] = candidates.slice(-2);
    return [a, b];
  }
  // The two largest groups the global filters leave in.
  const key = novaCart ? FILTERED_GROUPS[groupBy] : undefined;
  const kept = key ? (filters[key] ?? []) : [];
  const narrowed = choices.filter((c) => kept.includes(c));
  const [a, b] = narrowed.length >= 2 ? narrowed : choices;
  return [a ?? '', b ?? a ?? ''];
}

export type HypothesisMetric = StatLabOptionsResponse['hypothesis']['metrics'][number];

/** Whether a hypothesis `group_by` value splits rows by a calendar date part. */
export function isDatePartGroupBy(dataset: string, groupBy: string): boolean {
  if (isNovaCart(dataset)) {
    return groupBy === 'month' || groupBy === 'quarter';
  }
  return /:(month|quarter)$/.test(groupBy);
}

/**
 * Default practical-significance threshold (in the verdict's unit) for the
 * hypothesis form. Mirrors `DEFAULT_THRESHOLDS` on the backend.
 */
export function defaultHypothesisThreshold(dataset: string, metric: string): string {
  if (!isNovaCart(dataset)) return '';
  if (metric === 'converted') return '0.5';
  if (metric === 'gross_revenue') return '5';
  return '';
}
