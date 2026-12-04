import { create } from 'zustand';
import {
  DEFAULT_DATASET,
  isValidIsoDate,
  parseStateFromSearch,
  syncStateToUrl,
  type Filters,
  type Lens,
  type NavSection,
  type StatLabPreset,
} from './urlSync';

export type MultiFilterKey = 'channels' | 'regions' | 'devices' | 'tiers';

export interface DashboardStoreState {
  lens: Lens;
  filters: Filters;
  activeNav: NavSection;
  statLabPreset: StatLabPreset | null;

  setLens: (lens: Lens) => void;
  toggleLens: () => void;
  setActiveNav: (nav: NavSection) => void;
  setDataset: (dataset: string) => void;
  setDateRange: (dateFrom?: string | null, dateTo?: string | null) => void;
  setFilterValues: (key: MultiFilterKey, values: string[]) => void;
  toggleFilterValue: (key: MultiFilterKey, value: string) => void;
  setFilters: (filters: Filters) => void;
  resetFilters: () => void;
  openStatLabWithPreset: (preset: StatLabPreset) => void;
  clearStatLabPreset: () => void;
  hydrateFromUrl: (search: string) => void;
}

function getInitialState(): Pick<
  DashboardStoreState,
  'lens' | 'filters' | 'activeNav' | 'statLabPreset'
> {
  if (typeof window === 'undefined') {
    return {
      lens: 'traditional',
      filters: { dataset: DEFAULT_DATASET },
      activeNav: 'dashboard',
      statLabPreset: null,
    };
  }
  return parseStateFromSearch(window.location.search);
}

function cleanFilters(filters: Filters): Filters {
  const next: Filters = {
    dataset: filters.dataset || DEFAULT_DATASET,
  };
  const validFrom =
    filters.date_from && isValidIsoDate(filters.date_from)
      ? filters.date_from
      : undefined;
  const validTo =
    filters.date_to && isValidIsoDate(filters.date_to)
      ? filters.date_to
      : undefined;

  if (validFrom && validTo && validFrom > validTo) {
    // Do not persist inverted date bounds.
  } else {
    if (validFrom) next.date_from = validFrom;
    if (validTo) next.date_to = validTo;
  }

  const keys: MultiFilterKey[] = ['channels', 'regions', 'devices', 'tiers'];
  for (const key of keys) {
    const list = filters[key];
    if (list && list.length > 0) {
      const unique = Array.from(new Set(list.filter((entry) => entry.length > 0)));
      if (unique.length > 0) {
        next[key] = unique;
      }
    }
  }
  return next;
}

const initial = getInitialState();

export const useDashboardStore = create<DashboardStoreState>((set) => ({
  lens: initial.lens,
  filters: initial.filters,
  activeNav: initial.activeNav,
  statLabPreset: initial.statLabPreset,

  setLens: (lens) =>
    set((state) => {
      syncStateToUrl(
        {
          lens,
          filters: state.filters,
          activeNav: state.activeNav,
          statLabPreset: state.statLabPreset,
        },
        'replace',
      );
      return { lens };
    }),

  toggleLens: () =>
    set((state) => {
      const lens: Lens = state.lens === 'traditional' ? 'statistical' : 'traditional';
      syncStateToUrl(
        {
          lens,
          filters: state.filters,
          activeNav: state.activeNav,
          statLabPreset: state.statLabPreset,
        },
        'replace',
      );
      return { lens };
    }),

  setActiveNav: (activeNav) =>
    set((state) => {
      if (state.activeNav === activeNav) return state;
      const statLabPreset = activeNav === 'statlab' ? state.statLabPreset : null;
      syncStateToUrl(
        {
          lens: state.lens,
          filters: state.filters,
          activeNav,
          statLabPreset,
        },
        'push',
      );
      return { activeNav, statLabPreset };
    }),

  setDataset: (dataset) =>
    set((state) => {
      const nextDataset = dataset || DEFAULT_DATASET;
      const filters: Filters = { dataset: nextDataset };
      const statLabPreset =
        state.filters.dataset !== nextDataset ? null : state.statLabPreset;
      syncStateToUrl(
        {
          lens: state.lens,
          filters,
          activeNav: state.activeNav,
          statLabPreset,
        },
        'replace',
      );
      return { filters, statLabPreset };
    }),

  setDateRange: (dateFrom, dateTo) =>
    set((state) => {
      const filters = cleanFilters({
        ...state.filters,
        date_from: dateFrom || undefined,
        date_to: dateTo || undefined,
      });
      syncStateToUrl(
        {
          lens: state.lens,
          filters,
          activeNav: state.activeNav,
          statLabPreset: state.statLabPreset,
        },
        'replace',
      );
      return { filters };
    }),

  setFilterValues: (key, values) =>
    set((state) => {
      const filters = cleanFilters({
        ...state.filters,
        [key]: values.length > 0 ? values : undefined,
      });
      syncStateToUrl(
        {
          lens: state.lens,
          filters,
          activeNav: state.activeNav,
          statLabPreset: state.statLabPreset,
        },
        'replace',
      );
      return { filters };
    }),

  toggleFilterValue: (key, value) =>
    set((state) => {
      const current = state.filters[key] ?? [];
      const exists = current.includes(value);
      const nextValues = exists
        ? current.filter((item) => item !== value)
        : [...current, value];
      const filters = cleanFilters({
        ...state.filters,
        [key]: nextValues.length > 0 ? nextValues : undefined,
      });
      syncStateToUrl(
        {
          lens: state.lens,
          filters,
          activeNav: state.activeNav,
          statLabPreset: state.statLabPreset,
        },
        'replace',
      );
      return { filters };
    }),

  setFilters: (incoming) =>
    set((state) => {
      const filters = cleanFilters(incoming);
      syncStateToUrl(
        {
          lens: state.lens,
          filters,
          activeNav: state.activeNav,
          statLabPreset: state.statLabPreset,
        },
        'replace',
      );
      return { filters };
    }),

  resetFilters: () =>
    set((state) => {
      const filters: Filters = { dataset: state.filters.dataset || DEFAULT_DATASET };
      syncStateToUrl(
        {
          lens: state.lens,
          filters,
          activeNav: state.activeNav,
          statLabPreset: state.statLabPreset,
        },
        'replace',
      );
      return { filters };
    }),

  openStatLabWithPreset: (preset) =>
    set((state) => {
      const filters = cleanFilters(preset.filters);
      const normalizedPreset: StatLabPreset = {
        ...preset,
        filters,
      };
      const activeNav: NavSection = 'statlab';
      syncStateToUrl(
        {
          lens: state.lens,
          filters,
          activeNav,
          statLabPreset: normalizedPreset,
        },
        'push',
      );
      return {
        statLabPreset: normalizedPreset,
        filters,
        activeNav,
      };
    }),

  clearStatLabPreset: () =>
    set((state) => {
      syncStateToUrl(
        {
          lens: state.lens,
          filters: state.filters,
          activeNav: state.activeNav,
          statLabPreset: null,
        },
        'replace',
      );
      return { statLabPreset: null };
    }),

  hydrateFromUrl: (search) =>
    set(() => {
      const parsed = parseStateFromSearch(search);
      return {
        lens: parsed.lens,
        filters: parsed.filters,
        activeNav: parsed.activeNav,
        statLabPreset: parsed.statLabPreset,
      };
    }),
}));

export function countActiveFilters(filters: Filters): number {
  let count = 0;
  if (filters.date_from || filters.date_to) count += 1;
  if (filters.channels && filters.channels.length > 0) count += filters.channels.length;
  if (filters.regions && filters.regions.length > 0) count += filters.regions.length;
  if (filters.devices && filters.devices.length > 0) count += filters.devices.length;
  if (filters.tiers && filters.tiers.length > 0) count += filters.tiers.length;
  return count;
}

export type { Filters, Lens, NavSection, StatLabPreset };
