/**
 * Which dashboard views a date range can answer, mirroring the API's rules
 * (API.md "Wave 2 pins" §2): KPIs compare the last two full months inside the
 * range, the channel and order value charts the last two full quarters. Asking
 * anyway would only come back as `insufficient_data`.
 */
import type { ComparisonMode } from './lens';
import type { Filters } from './urlSync';

/** Why a view has nothing to show, for a calm empty state rather than an error. */
export interface Notice {
  title: string;
  detail: string;
}

/** `pending`: the dataset's own date bounds are still on their way. */
export type Coverage = 'ok' | 'pending' | Notice;

export type DashboardView = 'kpis' | 'trend' | 'channel' | 'campaigns' | 'aov';

export interface DateBounds {
  date_min: string;
  date_max: string;
}

function isoDay(year: number, month: number, day: number): string {
  return `${year}-${String(month).padStart(2, '0')}-${String(day).padStart(2, '0')}`;
}

/** Calendar blocks of `months` months lying wholly inside [start, end]. */
export function countFullPeriods(start: string, end: string, months: number): number {
  let year = Number(start.slice(0, 4));
  let month = Math.floor((Number(start.slice(5, 7)) - 1) / months) * months + 1;
  let found = 0;
  while (isoDay(year, month, 1) <= end) {
    const lastMonth = month + months - 1;
    const lastDay = new Date(Date.UTC(year, lastMonth, 0)).getUTCDate();
    if (isoDay(year, month, 1) >= start && isoDay(year, lastMonth, lastDay) <= end) {
      found += 1;
    }
    month += months;
    if (month > 12) {
      year += 1;
      month = 1;
    }
  }
  return found;
}

const TWO_MONTHS: Notice = {
  title: 'Needs two full months in the date range',
  detail: 'The KPI strip compares the latest complete calendar month with the one before it.',
};

const TWO_QUARTERS: Notice = {
  title: 'Needs two full quarters in the date range',
  detail: 'This view compares the last two complete calendar quarters.',
};

/**
 * Channel Economics answers the whole range by default and for a custom window, so only an
 * explicit month-over-month or quarter-over-quarter comparison needs two full periods.
 */
export function economicsCoverage(
  filters: Filters,
  bounds: DateBounds | null,
  boundsLoading: boolean,
  comparisonMode: ComparisonMode | null = null,
): Coverage {
  const views = dashboardCoverage(filters, bounds, boundsLoading, comparisonMode);
  return comparisonMode === 'mom' || comparisonMode === 'qoq' ? views.kpis : views.trend;
}

export function dashboardCoverage(
  filters: Filters,
  bounds: DateBounds | null,
  boundsLoading: boolean,
  comparisonMode: ComparisonMode | null = null,
): Record<DashboardView, Coverage> {
  const all = (value: Coverage): Record<DashboardView, Coverage> => ({
    kpis: value,
    trend: value,
    channel: value,
    campaigns: value,
    aov: value,
  });
  const { date_from: from, date_to: to } = filters;
  if (!from && !to) return all('ok');
  if (!bounds) {
    // Only the views that need whole periods wait; without bounds the API decides.
    const periods: Coverage = boundsLoading ? 'pending' : 'ok';
    return { ...all('ok'), kpis: periods, channel: periods, aov: periods };
  }
  const start = from && from > bounds.date_min ? from : bounds.date_min;
  const end = to && to < bounds.date_max ? to : bounds.date_max;
  if (start > end) {
    return all({
      title: 'No data in this date range',
      detail: `The dataset covers ${bounds.date_min} to ${bounds.date_max}.`,
    });
  }
  if (comparisonMode === 'custom') {
    return all('ok');
  }
  const monthsCoverage: Coverage = countFullPeriods(start, end, 1) >= 2 ? 'ok' : TWO_MONTHS;
  const quartersCoverage: Coverage = countFullPeriods(start, end, 3) >= 2 ? 'ok' : TWO_QUARTERS;
  return {
    ...all('ok'),
    kpis: comparisonMode === 'qoq' ? quartersCoverage : monthsCoverage,
    channel: comparisonMode === 'mom' ? monthsCoverage : quartersCoverage,
    aov: comparisonMode === 'mom' ? monthsCoverage : quartersCoverage,
  };
}
