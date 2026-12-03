import type { components } from '../api/types';

export type Filters = components['schemas']['Filters'];
export type Lens = components['schemas']['KpisRequest']['lens'];
export type NavSection = 'dashboard' | 'statlab' | 'data';

export interface UrlSyncedState {
  lens: Lens;
  filters: Filters;
  activeNav: NavSection;
}

export const DEFAULT_DATASET = 'novacart';

const ISO_DATE_RE = /^\d{4}-\d{2}-\d{2}$/;

function parseListParam(params: URLSearchParams, key: string): string[] | undefined {
  const rawValues = params.getAll(key);
  if (rawValues.length === 0) return undefined;

  const items = rawValues
    .flatMap((entry) => entry.split(','))
    .map((entry) => entry.trim())
    .filter((entry) => entry.length > 0);

  if (items.length === 0) return undefined;
  return Array.from(new Set(items));
}

function parseDateParam(params: URLSearchParams, key: string): string | undefined {
  const val = params.get(key)?.trim();
  if (!val || !ISO_DATE_RE.test(val)) return undefined;
  return val;
}

/**
 * Parse lens, filters, and active navigation section from a URL query string.
 */
export function parseStateFromSearch(search: string): UrlSyncedState {
  const params = new URLSearchParams(search);

  const rawLens = params.get('lens');
  const lens: Lens = rawLens === 'statistical' ? 'statistical' : 'traditional';

  const rawView = params.get('view');
  const activeNav: NavSection =
    rawView === 'statlab' || rawView === 'data' ? rawView : 'dashboard';

  const rawDataset = params.get('dataset')?.trim();
  const filters: Filters = {
    dataset: rawDataset && rawDataset.length > 0 ? rawDataset : DEFAULT_DATASET,
  };

  const dateFrom = parseDateParam(params, 'date_from');
  if (dateFrom) filters.date_from = dateFrom;

  const dateTo = parseDateParam(params, 'date_to');
  if (dateTo) filters.date_to = dateTo;

  const channels = parseListParam(params, 'channels');
  if (channels) filters.channels = channels;

  const regions = parseListParam(params, 'regions');
  if (regions) filters.regions = regions;

  const devices = parseListParam(params, 'devices');
  if (devices) filters.devices = devices;

  const tiers = parseListParam(params, 'tiers');
  if (tiers) filters.tiers = tiers;

  return { lens, filters, activeNav };
}

/**
 * Serialize lens, filters, and active navigation section into a URL query string.
 * Default values are omitted to keep clean canonical URLs.
 */
export function serializeStateToSearch(state: UrlSyncedState): string {
  const params = new URLSearchParams();

  if (state.activeNav !== 'dashboard') {
    params.set('view', state.activeNav);
  }

  if (state.lens !== 'traditional') {
    params.set('lens', state.lens);
  }

  if (state.filters.dataset && state.filters.dataset !== DEFAULT_DATASET) {
    params.set('dataset', state.filters.dataset);
  }

  if (state.filters.date_from) {
    params.set('date_from', state.filters.date_from);
  }

  if (state.filters.date_to) {
    params.set('date_to', state.filters.date_to);
  }

  const listKeys = ['channels', 'regions', 'devices', 'tiers'] as const;
  for (const key of listKeys) {
    const list = state.filters[key];
    if (list && list.length > 0) {
      params.set(key, list.join(','));
    }
  }

  const qs = params.toString();
  return qs ? `?${qs}` : '';
}

/**
 * Mirror store state into the browser URL using replaceState (no extra history spam).
 */
export function syncStateToUrl(state: UrlSyncedState): void {
  if (typeof window === 'undefined') return;
  const nextSearch = serializeStateToSearch(state);
  if (window.location.search === nextSearch) return;
  const nextUrl = `${window.location.pathname}${nextSearch}${window.location.hash}`;
  window.history.replaceState(null, '', nextUrl);
}
