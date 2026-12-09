import type { components } from '../api/types';

export type Filters = components['schemas']['Filters'];
export type Lens = components['schemas']['KpisRequest']['lens'];
export type StatLabPreset = components['schemas']['StatLabPreset'];
export type NavSection = 'dashboard' | 'explore' | 'statlab' | 'data';

export interface UrlSyncedState {
  lens: Lens;
  filters: Filters;
  activeNav: NavSection;
  statLabPreset: StatLabPreset | null;
  /**
   * The user's own filters while a Stat Lab preset's cohort has replaced them;
   * restored on leaving the Stat Lab. Kept in `history.state`, not in the URL.
   */
  returnFilters?: Filters | null;
}

export const DEFAULT_DATASET = 'novacart';

const ISO_DATE_RE = /^\d{4}-\d{2}-\d{2}$/;

const VALID_STATLAB_MODULES = new Set<StatLabPreset['module']>([
  'hypothesis',
  'regression',
  'timeseries',
  'distribution',
  'event_impact',
]);

const OWNED_QUERY_KEYS = [
  'view',
  'lens',
  'dataset',
  'date_from',
  'date_to',
  'channels',
  'regions',
  'devices',
  'tiers',
  'preset',
] as const;

/**
 * Validate that a string is a real YYYY-MM-DD calendar date within sensible bounds.
 */
export function isValidIsoDate(value: string): boolean {
  if (!ISO_DATE_RE.test(value)) return false;
  const [yearStr, monthStr, dayStr] = value.split('-');
  const year = Number(yearStr);
  const month = Number(monthStr);
  const day = Number(dayStr);
  if (year < 1900 || year > 2100 || month < 1 || month > 12 || day < 1 || day > 31) {
    return false;
  }
  const dt = new Date(Date.UTC(year, month - 1, day));
  return (
    dt.getUTCFullYear() === year &&
    dt.getUTCMonth() === month - 1 &&
    dt.getUTCDate() === day
  );
}

function parseListParam(params: URLSearchParams, key: string): string[] | undefined {
  const items = params.getAll(key).filter((entry) => entry.length > 0);
  if (items.length === 0) return undefined;
  return Array.from(new Set(items));
}

function parseDateParam(params: URLSearchParams, key: string): string | undefined {
  const val = params.get(key);
  if (!val || !isValidIsoDate(val)) return undefined;
  return val;
}

function isPlainRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function parseStringArray(value: unknown): string[] | undefined {
  if (!Array.isArray(value)) return undefined;
  const valid = value.filter(
    (entry): entry is string => typeof entry === 'string' && entry.length > 0,
  );
  return valid.length > 0 ? Array.from(new Set(valid)) : undefined;
}

function parsePresetParam(
  raw: string | null,
  fallbackDataset: string,
): StatLabPreset | null {
  if (!raw) return null;
  try {
    const parsed: unknown = JSON.parse(raw);
    if (!isPlainRecord(parsed)) return null;

    const mod = parsed.module;
    if (
      typeof mod !== 'string' ||
      !VALID_STATLAB_MODULES.has(mod as StatLabPreset['module'])
    ) {
      return null;
    }

    const paramsObj = isPlainRecord(parsed.params) ? parsed.params : {};
    const rawFilters = isPlainRecord(parsed.filters) ? parsed.filters : {};
    const dataset =
      typeof rawFilters.dataset === 'string' && rawFilters.dataset.length > 0
        ? rawFilters.dataset
        : fallbackDataset;

    const filters: Filters = { dataset };
    if (
      typeof rawFilters.date_from === 'string' &&
      isValidIsoDate(rawFilters.date_from)
    ) {
      filters.date_from = rawFilters.date_from;
    }
    if (
      typeof rawFilters.date_to === 'string' &&
      isValidIsoDate(rawFilters.date_to)
    ) {
      filters.date_to = rawFilters.date_to;
    }
    if (filters.date_from && filters.date_to && filters.date_from > filters.date_to) {
      delete filters.date_from;
      delete filters.date_to;
    }

    const listKeys = ['channels', 'regions', 'devices', 'tiers'] as const;
    for (const key of listKeys) {
      const list = parseStringArray(rawFilters[key]);
      if (list) filters[key] = list;
    }

    return {
      module: mod as StatLabPreset['module'],
      params: paramsObj,
      filters,
    };
  } catch {
    return null;
  }
}

/** The same cohort, whatever object holds it. */
export function sameFilters(a: Filters, b: Filters): boolean {
  const key = (filters: Filters) =>
    serializeStateToSearch({
      activeNav: 'dashboard',
      lens: 'traditional',
      filters,
      statLabPreset: null,
    });
  return key(a) === key(b);
}

/** `returnFilters` as stored in a history entry, or null when it holds none. */
export function readReturnFilters(historyState: unknown, dataset: string): Filters | null {
  if (!isPlainRecord(historyState) || !isPlainRecord(historyState.returnFilters)) return null;
  const stored = JSON.stringify({ module: 'hypothesis', filters: historyState.returnFilters });
  const filters = parsePresetParam(stored, dataset)?.filters ?? null;
  return filters?.dataset === dataset ? filters : null;
}

/** Whether the query names two real dates with the start after the end. */
export function hasReversedDates(search: string): boolean {
  const params = new URLSearchParams(search);
  const from = parseDateParam(params, 'date_from');
  const to = parseDateParam(params, 'date_to');
  return Boolean(from && to && from > to);
}

/**
 * Parse lens, filters, active navigation section, and optional Stat Lab preset
 * from a URL query string. Repeated keys preserve commas and whitespace verbatim.
 */
export function parseStateFromSearch(search: string): UrlSyncedState {
  const params = new URLSearchParams(search);

  const rawLens = params.get('lens');
  const lens: Lens = rawLens === 'statistical' ? 'statistical' : 'traditional';

  const rawView = params.get('view');
  const activeNav: NavSection =
    rawView === 'explore' || rawView === 'statlab' || rawView === 'data'
      ? rawView
      : 'dashboard';

  const rawDataset = params.get('dataset');
  const filters: Filters = {
    dataset: rawDataset && rawDataset.length > 0 ? rawDataset : DEFAULT_DATASET,
  };

  const dateFrom = parseDateParam(params, 'date_from');
  const dateTo = parseDateParam(params, 'date_to');
  if (dateFrom && dateTo && dateFrom > dateTo) {
    // Reject inverted ranges from URL so they never trigger invalid API requests.
  } else {
    if (dateFrom) filters.date_from = dateFrom;
    if (dateTo) filters.date_to = dateTo;
  }

  const channels = parseListParam(params, 'channels');
  if (channels) filters.channels = channels;

  const regions = parseListParam(params, 'regions');
  if (regions) filters.regions = regions;

  const devices = parseListParam(params, 'devices');
  if (devices) filters.devices = devices;

  const tiers = parseListParam(params, 'tiers');
  if (tiers) filters.tiers = tiers;

  const statLabPreset =
    activeNav === 'statlab'
      ? parsePresetParam(params.get('preset'), filters.dataset)
      : null;

  return { lens, filters, activeNav, statLabPreset };
}

/**
 * Serialize owned state into a URL query string while preserving unrelated query
 * parameters (e.g. `?tour=1`) already present in `existingSearch`.
 */
export function serializeStateToSearch(
  state: UrlSyncedState,
  existingSearch = '',
): string {
  const params = new URLSearchParams(existingSearch);

  for (const key of OWNED_QUERY_KEYS) {
    params.delete(key);
  }

  if (state.activeNav !== 'dashboard') {
    params.set('view', state.activeNav);
  }

  if (state.lens !== 'traditional') {
    params.set('lens', state.lens);
  }

  if (state.filters.dataset && state.filters.dataset !== DEFAULT_DATASET) {
    params.set('dataset', state.filters.dataset);
  }

  if (state.filters.date_from && isValidIsoDate(state.filters.date_from)) {
    params.set('date_from', state.filters.date_from);
  }

  if (state.filters.date_to && isValidIsoDate(state.filters.date_to)) {
    params.set('date_to', state.filters.date_to);
  }

  const listKeys = ['channels', 'regions', 'devices', 'tiers'] as const;
  for (const key of listKeys) {
    const list = state.filters[key];
    if (list && list.length > 0) {
      for (const value of list) {
        if (value.length > 0) {
          params.append(key, value);
        }
      }
    }
  }

  if (state.activeNav === 'statlab' && state.statLabPreset) {
    params.set('preset', JSON.stringify(state.statLabPreset));
  }

  const qs = params.toString();
  return qs ? `?${qs}` : '';
}

/**
 * Mirror store state into the browser URL using either `replaceState` (filter/lens
 * adjustments) or `pushState` (view switches and Stat Lab handoffs so Back/Forward work).
 */
export function syncStateToUrl(
  state: UrlSyncedState,
  historyMode: 'replace' | 'push' = 'replace',
): void {
  if (typeof window === 'undefined') return;
  const nextSearch = serializeStateToSearch(state, window.location.search);
  const nextUrl = `${window.location.pathname}${nextSearch}${window.location.hash}`;
  const historyState = {
    statLabPreset: state.statLabPreset,
    returnFilters: state.activeNav === 'statlab' ? (state.returnFilters ?? null) : null,
  };

  if (window.location.search === nextSearch) {
    if (historyMode === 'replace') {
      window.history.replaceState(historyState, '', nextUrl);
    }
    return;
  }

  if (historyMode === 'push') {
    window.history.pushState(historyState, '', nextUrl);
  } else {
    window.history.replaceState(historyState, '', nextUrl);
  }
}
