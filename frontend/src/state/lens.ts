import { create } from 'zustand';
import type { components } from '../api/types';
import {
  DEFAULT_DATASET,
  isValidIsoDate,
  parseStateFromSearch,
  readReturnFilters,
  sameFilters,
  syncStateToUrl,
  type Filters,
  type Lens,
  type NavSection,
  type StatLabPreset,
} from './urlSync';

export type MultiFilterKey = 'channels' | 'regions' | 'devices' | 'tiers';
export type ComparisonMode = NonNullable<
  components['schemas']['KpisRequest']['comparison_mode']
>;
export type ComparisonWindowSpec = components['schemas']['ComparisonWindowSpec'];
export type KpiThresholds = components['schemas']['KpiThresholds'];

const MAX_FILTER_HISTORY = 20;

export interface DashboardStoreState {
  lens: Lens;
  filters: Filters;
  activeNav: NavSection;
  statLabPreset: StatLabPreset | null;
  /**
   * Set while a preset's cohort stands in for the user's filters: the dashboard
   * keeps showing these, and leaving the Stat Lab brings them back. Editing a
   * filter by hand makes the new filters the user's own.
   */
  returnFilters: Filters | null;
  /** Bumped to start the Stat Lab afresh, dropping results that belong to another cohort. */
  statLabSession: number;
  /** Prior filter snapshots pushed before chart-driven cross-filtering (L-VIZ). */
  filterHistory: Filters[];
  /** Global comparison mode override (`null` preserves per-card defaults: MoM KPIs, QoQ Channel/AOV). */
  comparisonMode: ComparisonMode | null;
  /** Explicit bounds when `comparisonMode === 'custom'`. */
  comparisonWindow: ComparisonWindowSpec | null;
  /** Optional per-KPI action-threshold overrides (L-VIZ stretch). */
  kpiThresholds: KpiThresholds | null;

  setLens: (lens: Lens) => void;
  toggleLens: () => void;
  setActiveNav: (nav: NavSection) => void;
  setDataset: (dataset: string) => void;
  setDateRange: (dateFrom?: string | null, dateTo?: string | null) => void;
  setFilterValues: (key: MultiFilterKey, values: string[]) => void;
  toggleFilterValue: (key: MultiFilterKey, value: string) => void;
  setFilters: (filters: Filters) => void;
  resetFilters: () => void;
  /** Cross-filter from a chart click/brush, recording prior filters onto the undo stack. */
  applyChartFilter: (updater: (current: Filters) => Filters) => void;
  /**
   * Toggle one value from a chart bar/row/panel (API.md 1a). With nothing selected it selects the
   * value; otherwise it adds or removes it within the multi-select. Clicking the sole active value
   * pops the undo stack when the prior snapshot is that click's own selection, else clears the key.
   */
  toggleChartFilter: (key: MultiFilterKey, value: string) => void;
  /** Apply an inclusive calendar date brush from the trend chart onto global filters. */
  brushDateRange: (dateFrom: string, dateTo: string) => void;
  /** Restore the previous filter snapshot from the undo stack. */
  undoFilter: () => void;
  setComparisonMode: (
    mode: ComparisonMode | null,
    window?: ComparisonWindowSpec | null,
  ) => void;
  setKpiThresholds: (thresholds: KpiThresholds | null) => void;
  openStatLabWithPreset: (preset: StatLabPreset) => void;
  clearStatLabPreset: () => void;
  hydrateFromUrl: (search: string) => void;
}

type SyncedState = Pick<
  DashboardStoreState,
  'lens' | 'filters' | 'activeNav' | 'statLabPreset' | 'returnFilters'
>;

function currentHistoryState(): unknown {
  return typeof window === 'undefined' ? null : window.history.state;
}

function getInitialState(): SyncedState {
  if (typeof window === 'undefined') {
    return {
      lens: 'traditional',
      filters: { dataset: DEFAULT_DATASET },
      activeNav: 'dashboard',
      statLabPreset: null,
      returnFilters: null,
    };
  }
  const parsed = parseStateFromSearch(window.location.search);
  return {
    ...parsed,
    returnFilters:
      parsed.activeNav === 'statlab'
        ? readReturnFilters(currentHistoryState(), parsed.filters.dataset)
        : null,
  };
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

/** Apply a change and mirror the result into the URL. */
function commit(
  state: DashboardStoreState,
  change: Partial<SyncedState>,
  historyMode: 'replace' | 'push' = 'replace',
): Partial<SyncedState> {
  syncStateToUrl({ ...state, ...change }, historyMode);
  return change;
}

/** A filter edit by hand: the result is now the user's own cohort. */
function editFilters(state: DashboardStoreState, next: Filters): Partial<SyncedState> {
  const filters = cleanFilters(next);
  const returnFilters = sameFilters(filters, state.filters) ? state.returnFilters : null;
  return commit(state, { filters, returnFilters });
}

export const useDashboardStore = create<DashboardStoreState>((set) => ({
  ...getInitialState(),
  statLabSession: 0,
  filterHistory: [],
  comparisonMode: null,
  comparisonWindow: null,
  kpiThresholds: null,

  setLens: (lens) => set((state) => commit(state, { lens })),

  toggleLens: () =>
    set((state) =>
      commit(state, { lens: state.lens === 'traditional' ? 'statistical' : 'traditional' }),
    ),

  setActiveNav: (activeNav) =>
    set((state) => {
      if (state.activeNav === activeNav) return state;
      const staying = activeNav === 'statlab';
      return commit(
        state,
        {
          activeNav,
          statLabPreset: staying ? state.statLabPreset : null,
          filters: staying ? state.filters : (state.returnFilters ?? state.filters),
          returnFilters: staying ? state.returnFilters : null,
        },
        'push',
      );
    }),

  setDataset: (dataset) =>
    set((state) => {
      const nextDataset = dataset || DEFAULT_DATASET;
      return {
        ...commit(state, {
          filters: { dataset: nextDataset },
          statLabPreset: state.filters.dataset !== nextDataset ? null : state.statLabPreset,
          returnFilters: null,
        }),
        filterHistory: [],
        comparisonMode: null,
        comparisonWindow: null,
      };
    }),

  setDateRange: (dateFrom, dateTo) =>
    set((state) => ({
      ...editFilters(state, {
        ...state.filters,
        date_from: dateFrom || undefined,
        date_to: dateTo || undefined,
      }),
      filterHistory: [],
    })),

  setFilterValues: (key, values) =>
    set((state) => ({
      ...editFilters(state, {
        ...state.filters,
        [key]: values.length > 0 ? values : undefined,
      }),
      filterHistory: [],
    })),

  toggleFilterValue: (key, value) =>
    set((state) => {
      const current = state.filters[key] ?? [];
      const nextValues = current.includes(value)
        ? current.filter((item) => item !== value)
        : [...current, value];
      return {
        ...editFilters(state, {
          ...state.filters,
          [key]: nextValues.length > 0 ? nextValues : undefined,
        }),
        filterHistory: [],
      };
    }),

  setFilters: (incoming) =>
    set((state) => ({ ...editFilters(state, incoming), filterHistory: [] })),

  resetFilters: () =>
    set((state) => ({
      ...editFilters(state, { dataset: state.filters.dataset || DEFAULT_DATASET }),
      filterHistory: [],
    })),

  applyChartFilter: (updater) =>
    set((state) => {
      const next = cleanFilters(updater(state.filters));
      if (sameFilters(next, state.filters)) return state;
      const nextHistory = [...state.filterHistory, state.filters].slice(-MAX_FILTER_HISTORY);
      return {
        ...editFilters(state, next),
        filterHistory: nextHistory,
      };
    }),

  toggleChartFilter: (key, value) =>
    set((state) => {
      if (!value) return state;
      const current = state.filters[key] ?? [];
      const sole = current.length === 1 && current[0] === value;
      const nextValues = current.includes(value)
        ? current.filter((item) => item !== value)
        : [...current, value];
      const next = cleanFilters({
        ...state.filters,
        [key]: nextValues.length > 0 ? nextValues : undefined,
      });
      if (sameFilters(next, state.filters)) return state;
      if (sole) {
        // Re-clicking the only active slice undoes the click that selected it (API.md 1a).
        const previous = state.filterHistory[state.filterHistory.length - 1];
        if (previous && sameFilters(cleanFilters(previous), next)) {
          return {
            ...editFilters(state, previous),
            filterHistory: state.filterHistory.slice(0, -1),
          };
        }
      }
      const nextHistory = [...state.filterHistory, state.filters].slice(-MAX_FILTER_HISTORY);
      return {
        ...editFilters(state, next),
        filterHistory: nextHistory,
      };
    }),

  brushDateRange: (dateFrom, dateTo) =>
    set((state) => {
      if (!isValidIsoDate(dateFrom) || !isValidIsoDate(dateTo) || dateFrom > dateTo) {
        return state;
      }
      const next = cleanFilters({
        ...state.filters,
        date_from: dateFrom,
        date_to: dateTo,
      });
      if (sameFilters(next, state.filters)) return state;
      const nextHistory = [...state.filterHistory, state.filters].slice(-MAX_FILTER_HISTORY);
      return {
        ...editFilters(state, next),
        filterHistory: nextHistory,
      };
    }),

  undoFilter: () =>
    set((state) => {
      if (state.filterHistory.length === 0) return state;
      const previous = state.filterHistory[state.filterHistory.length - 1];
      const remaining = state.filterHistory.slice(0, -1);
      return {
        ...editFilters(state, previous),
        filterHistory: remaining,
      };
    }),

  setComparisonMode: (mode, windowSpec = null) =>
    set(() => ({
      comparisonMode: mode,
      comparisonWindow: mode === 'custom' ? windowSpec : null,
    })),

  setKpiThresholds: (kpiThresholds) => set(() => ({ kpiThresholds })),

  openStatLabWithPreset: (preset) =>
    set((state) => {
      const filters = cleanFilters(preset.filters);
      const own = state.returnFilters ?? state.filters;
      return commit(
        state,
        {
          activeNav: 'statlab',
          filters,
          statLabPreset: { ...preset, filters },
          returnFilters: own.dataset === filters.dataset ? own : null,
        },
        'push',
      );
    }),

  clearStatLabPreset: () => set((state) => commit(state, { statLabPreset: null })),

  hydrateFromUrl: (search) =>
    set((state) => {
      const parsed = parseStateFromSearch(search);
      const stored =
        parsed.activeNav === 'statlab'
          ? readReturnFilters(currentHistoryState(), parsed.filters.dataset)
          : null;
      // Keep the object when the cohort is unchanged, so nothing is fetched again.
      const known = [state.filters, state.returnFilters];
      const reuse = (filters: Filters) =>
        known.find((other) => other && sameFilters(other, filters)) ?? filters;
      const filters = reuse(parsed.filters);
      return {
        // Browser back/forward changed the filters by hand: earlier snapshots no longer apply.
        ...(sameFilters(filters, state.filters) ? {} : { filterHistory: [] }),
        lens: parsed.lens,
        filters,
        activeNav: parsed.activeNav,
        statLabPreset: parsed.statLabPreset,
        returnFilters: stored ? reuse(stored) : null,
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
