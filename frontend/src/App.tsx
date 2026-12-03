import { useCallback, useEffect, useState } from 'react';
import { get, isUsingMocks, post } from './api/client';
import type { components } from './api/types';
import {
  DashboardGrid,
  type ChartId,
  type ChartSlotState,
} from './components/DashboardGrid';
import { HeaderBar } from './components/HeaderBar';
import { KpiStrip } from './components/KpiStrip';
import { SqlDrawer } from './components/SqlDrawer';
import { useDashboardStore, type NavSection } from './state/lens';

type HealthResponse = components['schemas']['HealthResponse'];
type Dataset = components['schemas']['Dataset'];
type FilterOptionsResponse = components['schemas']['FilterOptionsResponse'];
type KpisRequest = components['schemas']['KpisRequest'];
type KpisResponse = components['schemas']['KpisResponse'];
type ChartRequest = components['schemas']['ChartRequest'];
type ChartResponse = components['schemas']['ChartResponse'];
type BlindspotsRequest = components['schemas']['BlindspotsRequest'];
type BlindspotsResponse = components['schemas']['BlindspotsResponse'];
type SqlTraceEntry = components['schemas']['SqlTraceEntry'];

const CHART_IDS: readonly ChartId[] = ['trend', 'channel', 'campaigns', 'aov'];

function createInitialChartsState(): Record<ChartId, ChartSlotState> {
  return {
    trend: { data: null, loading: true, error: null },
    channel: { data: null, loading: true, error: null },
    campaigns: { data: null, loading: true, error: null },
    aov: { data: null, loading: true, error: null },
  };
}

const NAV_ITEMS: { id: NavSection; label: string; description: string }[] = [
  { id: 'dashboard', label: 'Dashboard', description: 'Executive BI & Lens' },
  { id: 'statlab', label: 'Stat Lab', description: '4 modeling studios' },
  { id: 'data', label: 'Data', description: 'NovaCart & BYO CSV' },
];

const STATLAB_MODULES = [
  {
    id: 'hypothesis',
    title: 'Hypothesis & A/B Studio',
    description:
      'Auto-selected parametric/non-parametric tests, bootstrap CIs, power & BH-FDR',
  },
  {
    id: 'regression',
    title: 'Driver & Confounding Modeler',
    description:
      'Naive vs. adjusted OLS/logit forest plots, VIF diagnostics & residuals',
  },
  {
    id: 'timeseries',
    title: 'Time-Series Intelligence',
    description: 'STL decomposition, CUSUM changepoints & prediction intervals',
  },
  {
    id: 'distribution',
    title: 'Distribution & Outlier Sensitivity',
    description:
      'Histogram + KDE + Q-Q diagnostics and interactive trim sensitivity',
  },
] as const;

function NavIcon({ id }: { id: NavSection }) {
  if (id === 'dashboard') {
    return (
      <svg
        className="h-4 w-4 shrink-0"
        viewBox="0 0 20 20"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.75"
        aria-hidden="true"
      >
        <rect x="2.5" y="2.5" width="6" height="6" rx="1.25" />
        <rect x="11.5" y="2.5" width="6" height="6" rx="1.25" />
        <rect x="2.5" y="11.5" width="6" height="6" rx="1.25" />
        <rect x="11.5" y="11.5" width="6" height="6" rx="1.25" />
      </svg>
    );
  }
  if (id === 'statlab') {
    return (
      <svg
        className="h-4 w-4 shrink-0"
        viewBox="0 0 20 20"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.75"
        aria-hidden="true"
      >
        <path d="M3 15.5h14" strokeLinecap="round" />
        <path
          d="M5 13c1.5-5 3-7 5-7s3.5 2 5 7"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
        <circle cx="10" cy="6" r="1.25" fill="currentColor" />
      </svg>
    );
  }
  return (
    <svg
      className="h-4 w-4 shrink-0"
      viewBox="0 0 20 20"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.75"
      aria-hidden="true"
    >
      <ellipse cx="10" cy="5" rx="6.5" ry="2.25" />
      <path d="M3.5 5v5c0 1.24 2.91 2.25 6.5 2.25s6.5-1.01 6.5-2.25V5" />
      <path d="M3.5 10v5c0 1.24 2.91 2.25 6.5 2.25s6.5-1.01 6.5-2.25v-5" />
    </svg>
  );
}

function isAbortError(err: unknown): boolean {
  return err instanceof DOMException && err.name === 'AbortError';
}

function errorMessage(err: unknown): string {
  if (err instanceof Error) return err.message;
  return 'Unexpected error';
}

export default function App() {
  const activeNav = useDashboardStore((s) => s.activeNav);
  const lens = useDashboardStore((s) => s.lens);
  const filters = useDashboardStore((s) => s.filters);
  const statLabPreset = useDashboardStore((s) => s.statLabPreset);
  const setActiveNav = useDashboardStore((s) => s.setActiveNav);
  const setDataset = useDashboardStore((s) => s.setDataset);
  const openStatLabWithPreset = useDashboardStore((s) => s.openStatLabWithPreset);
  const clearStatLabPreset = useDashboardStore((s) => s.clearStatLabPreset);
  const hydrateFromUrl = useDashboardStore((s) => s.hydrateFromUrl);

  const mocksEnabled = isUsingMocks();

  const [healthLabel, setHealthLabel] = useState<string>('Checking connection…');
  const [datasets, setDatasets] = useState<Dataset[]>([]);
  const [filterOptions, setFilterOptions] =
    useState<FilterOptionsResponse | null>(null);
  const [loadingOptions, setLoadingOptions] = useState<boolean>(true);

  const [kpisData, setKpisData] = useState<KpisResponse | null>(null);
  const [kpisLoading, setKpisLoading] = useState<boolean>(true);
  const [kpisError, setKpisError] = useState<string | null>(null);

  const [chartsState, setChartsState] = useState<Record<ChartId, ChartSlotState>>(
    createInitialChartsState,
  );

  const [blindspotsData, setBlindspotsData] =
    useState<BlindspotsResponse | null>(null);
  const [blindspotsLoading, setBlindspotsLoading] = useState<boolean>(true);
  const [blindspotsError, setBlindspotsError] = useState<string | null>(null);

  const [sqlDrawerState, setSqlDrawerState] = useState<{
    open: boolean;
    title: string;
    traces: SqlTraceEntry[];
  }>({
    open: false,
    title: '',
    traces: [],
  });

  // Sync browser back/forward history changes (including Stat Lab presets) into zustand store.
  useEffect(() => {
    function handlePopState() {
      hydrateFromUrl(window.location.search);
    }
    window.addEventListener('popstate', handlePopState);
    return () => window.removeEventListener('popstate', handlePopState);
  }, [hydrateFromUrl]);

  // Fetch API health and dataset list once on mount.
  useEffect(() => {
    const controller = new AbortController();

    get<HealthResponse>('/api/health', { signal: controller.signal })
      .then((res) => {
        setHealthLabel(`${res.status.toUpperCase()} · ${res.dataset_version}`);
      })
      .catch((err: unknown) => {
        if (isAbortError(err)) return;
        setHealthLabel(
          mocksEnabled ? 'Mock fixture missing' : 'API offline (dev mode)',
        );
      });

    get<Dataset[]>('/api/datasets', { signal: controller.signal })
      .then((res) => {
        setDatasets(res);
      })
      .catch((err: unknown) => {
        if (isAbortError(err)) return;
        setDatasets([]);
      });

    return () => controller.abort();
  }, [mocksEnabled]);

  // Fetch filter options whenever active dataset changes.
  useEffect(() => {
    const controller = new AbortController();
    setLoadingOptions(true);

    get<FilterOptionsResponse>('/api/dashboard/filter-options', {
      params: { dataset: filters.dataset },
      signal: controller.signal,
    })
      .then((res) => {
        setFilterOptions(res);
        setLoadingOptions(false);
      })
      .catch((err: unknown) => {
        if (isAbortError(err)) return;
        setFilterOptions(null);
        setLoadingOptions(false);
      });

    return () => controller.abort();
  }, [filters.dataset]);

  // Fetch KPIs and each of the 4 charts independently whenever filters or lens change.
  // Failed refetches clear stale card data and disable View SQL only on the failed card.
  useEffect(() => {
    const controller = new AbortController();
    const signal = controller.signal;

    setKpisLoading(true);
    setKpisError(null);
    setChartsState((prev) => ({
      trend: { ...prev.trend, loading: true, error: null },
      channel: { ...prev.channel, loading: true, error: null },
      campaigns: { ...prev.campaigns, loading: true, error: null },
      aov: { ...prev.aov, loading: true, error: null },
    }));

    const kpisBody: KpisRequest = { filters, lens };
    const chartBody: ChartRequest = { filters, lens };

    post<KpisResponse, KpisRequest>('/api/dashboard/kpis', kpisBody, { signal })
      .then((res) => {
        setKpisData(res);
        setKpisLoading(false);
      })
      .catch((err: unknown) => {
        if (isAbortError(err)) return;
        setKpisData(null);
        setKpisError(errorMessage(err));
        setKpisLoading(false);
      });

    for (const chartId of CHART_IDS) {
      post<ChartResponse, ChartRequest>(
        `/api/dashboard/chart/${chartId}`,
        chartBody,
        { signal },
      )
        .then((res) => {
          setChartsState((prev) => ({
            ...prev,
            [chartId]: { data: res, loading: false, error: null },
          }));
        })
        .catch((err: unknown) => {
          if (isAbortError(err)) return;
          setChartsState((prev) => ({
            ...prev,
            [chartId]: { data: null, loading: false, error: errorMessage(err) },
          }));
        });
    }

    return () => controller.abort();
  }, [filters, lens]);

  // Fetch blindspot audit only when filters change (lens toggle does not refetch).
  useEffect(() => {
    const controller = new AbortController();
    const blindspotsBody: BlindspotsRequest = { filters };

    setBlindspotsData(null);
    setBlindspotsLoading(true);
    setBlindspotsError(null);

    post<BlindspotsResponse, BlindspotsRequest>(
      '/api/dashboard/blindspots',
      blindspotsBody,
      { signal: controller.signal },
    )
      .then((res) => {
        setBlindspotsData(res);
        setBlindspotsLoading(false);
      })
      .catch((err: unknown) => {
        if (isAbortError(err)) return;
        setBlindspotsData(null);
        setBlindspotsError(errorMessage(err));
        setBlindspotsLoading(false);
      });

    return () => controller.abort();
  }, [filters]);

  const handleInspectSql = useCallback(
    (title: string, traces: SqlTraceEntry[]) => {
      setSqlDrawerState({ open: true, title, traces });
    },
    [],
  );

  const handleCloseSql = useCallback(() => {
    setSqlDrawerState((prev) => ({ ...prev, open: false }));
  }, []);

  const allBlindspots = blindspotsData?.blindspots ?? [];
  const kpiBlindspots = allBlindspots.filter((b) => b.target === 'kpi');
  const auditSqlDisabled =
    blindspotsLoading ||
    Boolean(blindspotsError) ||
    !blindspotsData ||
    blindspotsData.sql.length === 0;

  return (
    <div className="flex min-h-screen bg-canvas text-ink">
      {/* Left Navigation Rail */}
      <aside
        aria-label="Primary navigation"
        className="flex w-sidebar shrink-0 flex-col border-r border-border bg-surface"
      >
        <div className="flex h-header items-center gap-3 border-b border-border px-5">
          <div className="flex h-8 w-8 items-center justify-center rounded-md bg-accent text-sm font-semibold text-surface shadow-card">
            SL
          </div>
          <div className="min-w-0">
            <div className="truncate text-sm font-semibold tracking-tight text-ink">
              StatLens BI
            </div>
            <div className="truncate text-xs text-ink-muted">
              Statistical Intelligence
            </div>
          </div>
        </div>

        <nav className="flex-1 space-y-1 p-3">
          {NAV_ITEMS.map((item) => {
            const isActive = activeNav === item.id;
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => setActiveNav(item.id)}
                aria-current={isActive ? 'page' : undefined}
                className={`flex w-full items-center gap-3 rounded-md px-3 py-2.5 text-left transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent ${
                  isActive
                    ? 'bg-accent-subtle text-accent-ink'
                    : 'text-ink-secondary hover:bg-surface-muted hover:text-ink'
                }`}
              >
                <NavIcon id={item.id} />
                <div className="min-w-0 flex-1">
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-sm font-medium leading-tight">
                      {item.label}
                    </span>
                    {item.id === 'dashboard' &&
                      lens === 'statistical' &&
                      allBlindspots.length > 0 && (
                        <span className="tabular-nums rounded-full bg-accent px-1.5 py-0.5 text-[10px] font-semibold leading-none text-surface">
                          {allBlindspots.length}
                        </span>
                      )}
                  </div>
                  <div className="truncate text-xs text-ink-muted">
                    {item.description}
                  </div>
                </div>
              </button>
            );
          })}
        </nav>

        {/* Audit SQL quick action & Data source status */}
        <div className="space-y-2.5 border-t border-border p-4">
          {blindspotsError ? (
            <div className="rounded-md border border-warning/30 bg-warning-subtle px-3 py-2 text-[11px] font-medium text-warning">
              Audit unavailable
            </div>
          ) : (
            <button
              type="button"
              disabled={auditSqlDisabled}
              onClick={() =>
                handleInspectSql('Blindspot Auditor', blindspotsData?.sql ?? [])
              }
              className="flex w-full items-center justify-between rounded-md border border-border bg-surface-subtle px-3 py-2 text-xs font-medium text-ink-secondary transition-colors hover:border-border-strong hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:cursor-not-allowed disabled:opacity-50"
            >
              <span>Inspect Audit SQL</span>
              <span className="tabular-nums rounded-sm bg-surface-muted px-1.5 py-0.5 font-mono text-[10px] text-ink-muted">
                {blindspotsData?.sql.length ?? 0}
              </span>
            </button>
          )}

          <div className="rounded-md border border-border bg-surface-subtle p-3">
            <div className="flex items-center justify-between text-xs font-medium text-ink-secondary">
              <span>Data Source</span>
              <span className="rounded-sm bg-accent-subtle px-1.5 py-0.5 font-mono text-[11px] text-accent-ink">
                {mocksEnabled ? 'MOCK' : 'API'}
              </span>
            </div>
            <p className="mt-1 truncate font-mono text-[11px] text-ink-secondary">
              {healthLabel}
            </p>
            <p className="mt-0.5 text-[11px] text-ink-muted">
              DuckDB semantic layer
            </p>
          </div>
        </div>
      </aside>

      {/* Main Content Column */}
      <div className="flex min-w-0 flex-1 flex-col">
        <HeaderBar
          datasets={datasets}
          filterOptions={filterOptions}
          isLoadingOptions={loadingOptions}
        />

        {/* Guided Tour Banner Slot (L-TOUR) */}
        <div data-slot="guided-tour" />

        <main className="flex-1 p-6">
          {activeNav === 'dashboard' && (
            <div className="mx-auto max-w-[1440px] space-y-6">
              <KpiStrip
                kpis={kpisData?.kpis ?? []}
                sql={kpisData?.sql ?? []}
                blindspots={kpiBlindspots}
                blindspotsLoading={blindspotsLoading}
                blindspotsError={blindspotsError}
                loading={kpisLoading}
                error={kpisError}
                onInspectSql={handleInspectSql}
                onInvestigate={openStatLabWithPreset}
              />

              <DashboardGrid
                charts={chartsState}
                blindspots={allBlindspots}
                onInspectSql={handleInspectSql}
                onInvestigate={openStatLabWithPreset}
              />
            </div>
          )}

          {activeNav === 'statlab' && (
            <div
              data-slot="statlab-workbench"
              className="mx-auto max-w-[1440px] space-y-4"
            >
              {statLabPreset && (
                <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-accent/25 bg-accent-subtle px-4 py-3 text-xs">
                  <div className="min-w-0">
                    <span className="font-semibold text-accent-ink">
                      Handoff preset received ({statLabPreset.module}):
                    </span>{' '}
                    <span className="font-mono text-ink-secondary">
                      {JSON.stringify(statLabPreset.params)}
                    </span>
                  </div>
                  <button
                    type="button"
                    onClick={clearStatLabPreset}
                    className="rounded-sm border border-accent/25 bg-surface px-2 py-1 font-medium text-accent-ink hover:bg-surface-subtle focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                  >
                    Clear preset
                  </button>
                </div>
              )}

              <div className="rounded-lg border border-border bg-surface p-6 shadow-card">
                <h2 className="text-sm font-semibold text-ink">
                  Stat Lab Workbench Slot (L-FE-LAB)
                </h2>
                <p className="mt-1 text-xs text-ink-muted">
                  Four statistical studios will mount here with Executive Summary and
                  Statistical Details tabs wired to the active filter store.
                </p>
                <div className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
                  {STATLAB_MODULES.map((mod) => {
                    const isTargeted = statLabPreset?.module === mod.id;
                    return (
                      <div
                        key={mod.id}
                        className={`rounded-md border p-4 ${
                          isTargeted
                            ? 'border-accent bg-accent-subtle/60'
                            : 'border-dashed border-border-strong bg-surface-subtle'
                        }`}
                      >
                        <div className="text-sm font-medium text-ink">
                          {mod.title}
                        </div>
                        <p className="mt-1 text-xs text-ink-muted">
                          {mod.description}
                        </p>
                      </div>
                    );
                  })}
                </div>
              </div>
            </div>
          )}

          {activeNav === 'data' && (
            <div className="mx-auto max-w-[1440px] space-y-4">
              <div className="rounded-lg border border-border bg-surface p-6 shadow-card">
                <h2 className="text-sm font-semibold text-ink">
                  Registered Datasets
                </h2>
                <p className="mt-1 text-xs text-ink-muted">
                  Switch active dataset or upload a custom CSV in the BYO CSV slot.
                </p>

                <div className="mt-4 grid grid-cols-1 gap-grid-gap md:grid-cols-2">
                  {datasets.map((ds) => {
                    const isSelected = filters.dataset === ds.id;
                    return (
                      <div
                        key={ds.id}
                        className={`flex flex-col justify-between rounded-md border p-4 ${
                          isSelected
                            ? 'border-accent bg-accent-subtle/40'
                            : 'border-border bg-surface-subtle'
                        }`}
                      >
                        <div>
                          <div className="flex items-center justify-between gap-2">
                            <span className="text-sm font-medium text-ink">
                              {ds.name}
                            </span>
                            <span
                              className={`rounded-sm px-2 py-0.5 text-[11px] font-medium ${
                                ds.source === 'builtin'
                                  ? 'bg-signal-subtle text-signal'
                                  : 'bg-accent-subtle text-accent-ink'
                              }`}
                            >
                              {ds.source === 'builtin' ? 'Built-in' : 'Upload'}
                            </span>
                          </div>
                          <div className="mt-2 flex flex-wrap gap-1.5">
                            {Object.entries(ds.row_counts).map(([table, count]) => (
                              <span
                                key={table}
                                className="tabular-nums rounded-sm border border-border bg-surface px-2 py-0.5 font-mono text-[11px] text-ink-secondary"
                              >
                                {table}: {count.toLocaleString()}
                              </span>
                            ))}
                          </div>
                        </div>

                        <div className="mt-3">
                          <button
                            type="button"
                            disabled={isSelected}
                            onClick={() => {
                              setDataset(ds.id);
                              setActiveNav('dashboard');
                            }}
                            className="rounded-sm border border-border bg-surface px-2.5 py-1 text-xs font-medium text-ink-secondary transition-colors hover:border-border-strong hover:text-ink disabled:cursor-default disabled:border-accent/30 disabled:bg-accent-subtle disabled:text-accent-ink"
                          >
                            {isSelected ? 'Active dataset' : 'Open in Dashboard'}
                          </button>
                        </div>
                      </div>
                    );
                  })}

                  <div
                    data-slot="csv-upload"
                    className="rounded-md border border-dashed border-border-strong bg-surface-subtle p-4"
                  >
                    <div className="text-sm font-medium text-ink">
                      BYO CSV Upload Slot (L-CSV)
                    </div>
                    <p className="mt-1 text-xs text-ink-muted">
                      Drag-and-drop CSV ingestion (≤ 50 MB) with automatic DuckDB
                      profiling &amp; Stat Lab unlock will mount here.
                    </p>
                  </div>
                </div>
              </div>
            </div>
          )}
        </main>
      </div>

      <SqlDrawer
        open={sqlDrawerState.open}
        title={sqlDrawerState.title}
        traces={sqlDrawerState.traces}
        onClose={handleCloseSql}
      />
    </div>
  );
}
