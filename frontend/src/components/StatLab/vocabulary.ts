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
  FilterOptionsResponse,
  Filters,
  StatLabOptionsResponse,
  StatLabPreset,
} from './types';

/** Rows needed per group before a two-group comparison can run. */
const MIN_GROUP_ROWS = 30;
/** Upper bound on month options for an upload spanning many years (latest kept). */
const MAX_MONTH_CHOICES = 600;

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

/* -------------------------------------------------------------------------- */
/* Group values for the two-group hypothesis form                             */
/* -------------------------------------------------------------------------- */

const NOVACART_MONTHS: readonly string[] = [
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

const NOVACART_QUARTERS: readonly string[] = [
  '2025-Q4',
  '2026-Q1',
  '2026-Q2',
  '2026-Q3',
  '2026-Q4',
];

const NOVACART_CAMPAIGNS: readonly string[] = [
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

export interface GroupValueSource {
  dataset: string;
  filters: Filters;
  filterOptions: FilterOptionsResponse | null;
  overview: DatasetOverviewResponse | null;
}

function orElse(values: string[] | undefined, fallback: string[]): string[] {
  return values?.length ? [...values] : fallback;
}

function novaCartChoices(
  groupBy: string,
  filterOptions: FilterOptionsResponse | null,
): string[] {
  switch (groupBy) {
    case 'month':
      return [...NOVACART_MONTHS];
    case 'quarter':
      return [...NOVACART_QUARTERS];
    case 'channel':
      return orElse(filterOptions?.channels, [
        'Organic Search',
        'Paid Search',
        'Paid Social',
        'Email',
        'Referral',
        'Direct',
      ]);
    case 'region':
      return orElse(filterOptions?.regions, [
        'Northeast',
        'Southeast',
        'Midwest',
        'Southwest',
        'West',
        'Pacific NW',
      ]);
    case 'device':
      return orElse(filterOptions?.devices, ['desktop', 'mobile', 'tablet']);
    case 'tier':
      return orElse(filterOptions?.tiers, ['Standard', 'Plus', 'VIP']);
    case 'promo':
      return ['none', 'SAVE20'];
    case 'campaign_name':
      return [...NOVACART_CAMPAIGNS];
    default:
      return [];
  }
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

function periodsBetween(minIso: string, maxIso: string, part: DatePart): string[] {
  const last = monthNumber(maxIso);
  const first = Math.max(monthNumber(minIso), last - MAX_MONTH_CHOICES + 1);
  const keys = new Set<string>();
  for (let n = first; n <= last; n += 1) {
    keys.add(periodKey(Math.floor(n / 12), n % 12, part));
  }
  return Array.from(keys);
}

function dateCardOf(overview: DatasetOverviewResponse) {
  const card = overview.cards.find((c) => c.column === overview.date_column);
  return card?.role === 'date' ? card : null;
}

/** Date column bounds of an uploaded dataset, narrowed by the global date filters. */
function dateRange(
  overview: DatasetOverviewResponse,
  filters: Filters,
): [string, string] | null {
  const card = dateCardOf(overview);
  if (!card?.min || !card.max) return null;
  const min = filters.date_from && filters.date_from > card.min ? filters.date_from : card.min;
  const max = filters.date_to && filters.date_to < card.max ? filters.date_to : card.max;
  return min <= max ? [min, max] : null;
}

/**
 * Values the form can offer for `groupBy`. For uploads these come from the
 * overview cards, so a categorical column lists its 10 most frequent values.
 */
export function getGroupChoices(groupBy: string, source: GroupValueSource): string[] {
  const { dataset, overview, filters, filterOptions } = source;
  if (isNovaCart(dataset)) return novaCartChoices(groupBy, filterOptions);
  if (!overview) return [];

  const card = overview.cards.find((c) => c.column === groupBy);
  if (card?.role === 'categorical') return card.top.map((item) => item.value);

  const part = datePartOf(groupBy, overview.date_column);
  const range = part ? dateRange(overview, filters) : null;
  return part && range ? periodsBetween(range[0], range[1], part) : [];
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
  const keyOf = (iso: string) => {
    const n = monthNumber(iso);
    return periodKey(Math.floor(n / 12), n % 12, part);
  };
  // A bound cuts a period when the day just beyond it belongs to the same one.
  const cuts = (bound: string, beyond: number) =>
    keyOf(bound) === key && keyOf(shiftDay(bound, beyond)) === key;
  const { date_from: from, date_to: to } = filters;
  return Boolean(
    (from && card?.min && from > card.min && cuts(from, -1)) ||
      (to && card?.max && to < card.max && cuts(to, 1)),
  );
}

export function getDefaultGroupPair(
  groupBy: string,
  source: GroupValueSource,
): [string, string] {
  if (isNovaCart(source.dataset)) {
    if (groupBy === 'month') return ['2026-10', '2026-11'];
    if (groupBy === 'quarter') return ['2026-Q2', '2026-Q3'];
    if (groupBy === 'promo') return ['none', 'SAVE20'];
  }
  const choices = getGroupChoices(groupBy, source);
  const { overview } = source;
  const part = overview && !isNovaCart(source.dataset)
    ? datePartOf(groupBy, overview.date_column)
    : null;

  if (overview && part && choices.length >= 2) {
    // Compare the two latest periods that look large enough to test.
    const rows = new Map<string, number>();
    for (const point of dateCardOf(overview)?.series ?? []) {
      const n = monthNumber(point.period);
      const key = periodKey(Math.floor(n / 12), n % 12, part);
      rows.set(key, (rows.get(key) ?? 0) + point.count);
    }
    const large = choices.filter((c) => (rows.get(c) ?? 0) >= MIN_GROUP_ROWS);
    // Row counts are unfiltered, so a period the filters cut may be much smaller.
    const whole = large.filter((c) => !cutByFilters(c, part, source.filters, overview));
    const candidates = [whole, large, choices].find((list) => list.length >= 2) ?? choices;
    const [a, b] = candidates.slice(-2);
    return [a, b];
  }
  return [choices[0] ?? '', choices[1] ?? choices[0] ?? ''];
}

export type HypothesisMetric = StatLabOptionsResponse['hypothesis']['metrics'][number];
