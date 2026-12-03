import { create } from 'zustand';
import type { components } from '../api/types';
import {
  DEFAULT_DATASET,
  parseStateFromSearch,
  syncStateToUrl,
  type Filters,
  type Lens,
  type NavSection,
} from './urlSync';

export type StatLabPreset = components['schemas']['StatLabPreset'];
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
  'lens' | 'filters' | 'activeNav'
> {
  if (typeof window === 'undefined') {
    return {
      lens: 'traditional',
      filters: { dataset: DEFAULT_DATASET },
      activeNav: 'dashboard',
    };
  }
  return parseStateFromSearch(window.location.search);
}

function cleanFilters(filters: Filters): Filters {
  const next: Filters = {
    dataset: filters.dataset || DEFAULT_DATASET,
  };
  if (filters.date_from) next.date_from = filters.date_from;
  if (filters.date_to) next.date_to = filters.date_to;

  const keys: MultiFilterKey[] = ['channels', 'regions', 'devices', 'tiers'];
  for (const key of keys) {
    const list = filters[key];
    if (list && list.length > 0) {
      next[key] = Array.from(new Set(list));
    }
  }
  return next;
}

const initial = getInitialState();

export const useDashboardStore = create<DashboardStoreState>((set) => ({
  lens: initial.lens,
  filters: initial.filters,
  activeNav: initial.activeNav,
  statLabPreset: null,

  setLens: (lens) =>
    set((state) => {
      const next = { lens, filters: state.filters, activeNav: state.activeNav };
      syncStateToUrl(next);
      return { lens };
    }),

  toggleLens: () =>
    set((state) => {
      const lens: Lens = state.lens === 'traditional' ? 'statistical' : 'traditional';
      syncStateToUrl({ lens, filters: state.filters, activeNav: state.activeNav });
      return { lens };
    }),

  setActiveNav: (activeNav) =>
    set((state) => {
      syncStateToUrl({ lens: state.lens, filters: state.filters, activeNav });
      return { activeNav };
    }),

  setDataset: (dataset) =>
    set((state) => {
      const filters: Filters = { dataset: dataset || DEFAULT_DATASET };
      syncStateToUrl({ lens: state.lens, filters, activeNav: state.activeNav });
      return { filters };
    }),

  setDateRange: (dateFrom, dateTo) =>
    set((state) => {
      const filters = cleanFilters({
        ...state.filters,
        date_from: dateFrom || undefined,
        date_to: dateTo || undefined,
      });
      syncStateToUrl({ lens: state.lens, filters, activeNav: state.activeNav });
      return { filters };
    }),

  setFilterValues: (key, values) =>
    set((state) => {
      const filters = cleanFilters({
        ...state.filters,
        [key]: values.length > 0 ? values : undefined,
      });
      syncStateToUrl({ lens: state.lens, filters, activeNav: state.activeNav });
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
      syncStateToUrl({ lens: state.lens, filters, activeNav: state.activeNav });
      return { filters };
    }),

  setFilters: (incoming) =>
    set((state) => {
      const filters = cleanFilters(incoming);
      syncStateToUrl({ lens: state.lens, filters, activeNav: state.activeNav });
      return { filters };
    }),

  resetFilters: () =>
    set((state) => {
      const filters: Filters = { dataset: state.filters.dataset || DEFAULT_DATASET };
      syncStateToUrl({ lens: state.lens, filters, activeNav: state.activeNav });
      return { filters };
    }),

  openStatLabWithPreset: (preset) =>
    set((state) => {
      const filters = cleanFilters(preset.filters);
      const activeNav: NavSection = 'statlab';
      syncStateToUrl({ lens: state.lens, filters, activeNav });
      return {
        statLabPreset: preset,
        filters,
        activeNav,
      };
    }),

  clearStatLabPreset: () => set({ statLabPreset: null }),

  hydrateFromUrl: (search) =>
    set(() => {
      const parsed = parseStateFromSearch(search);
      return {
        lens: parsed.lens,
        filters: parsed.filters,
        activeNav: parsed.activeNav,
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

export type { Filters, Lens, NavSection };
