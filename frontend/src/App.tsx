import { useCallback, useEffect, useState } from 'react';
import { get, isUsingMocks, post } from './api/client';
import type { components } from './api/types';
import { CsvUploadModal } from './components/CsvUploadModal';
import {
  DashboardGrid,
  type ChartId,
  type ChartSlotState,
} from './components/DashboardGrid';
import { DatasetOverview } from './components/DatasetOverview';
import { HeaderBar } from './components/HeaderBar';
import { KpiStrip } from './components/KpiStrip';
import { SqlDrawer } from './components/SqlDrawer';
import { StatLabWorkbench } from './components/StatLab';
import { toModuleError } from './components/StatLab/format';
import type { ModuleErrorState } from './components/StatLab/types';
import { useDashboardStore, type NavSection } from './state/lens';
import { DEFAULT_DATASET } from './state/urlSync';

type HealthResponse = components['schemas']['HealthResponse'];
type Dataset = components['schemas']['Dataset'];
type DatasetOverviewRequest = components['schemas']['DatasetOverviewRequest'];
type DatasetOverviewResponse = components['schemas']['DatasetOverviewResponse'];
type DatasetUploadResponse = components['schemas']['DatasetUploadResponse'];
type FilterOptionsResponse = components['schemas']['FilterOptionsResponse'];
type StatLabOptionsResponse = components['schemas']['StatLabOptionsResponse'];
type KpisRequest = components['schemas']['KpisRequest'];
type KpisResponse = components['schemas']['KpisResponse'];
type ChartRequest = components['schemas']['ChartRequest'];
type ChartResponse = components['schemas']['ChartResponse'];
type BlindspotsRequest = components['schemas']['BlindspotsRequest'];
type BlindspotsResponse = components['schemas']['BlindspotsResponse'];
type SqlTraceEntry = components['schemas']['SqlTraceEntry'];
type StatLabPreset = components['schemas']['StatLabPreset'];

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
  // NovaCart is the only built-in dataset; every other id is an upload, which has
  // an overview instead of the dashboard (the dashboard endpoints reject it).
  const isUploadDataset = filters.dataset !== DEFAULT_DATASET;

  const [filterOptionsData, setFilterOptionsData] =
    useState<FilterOptionsResponse | null>(null);
  const [loadingFilterOptions, setLoadingFilterOptions] = useState<boolean>(true);

  const [statLabOptionsData, setStatLabOptionsData] =
    useState<StatLabOptionsResponse | null>(null);
  const [statLabOptionsFailure, setStatLabOptionsFailure] = useState<{
    dataset: string;
    error: ModuleErrorState;
  } | null>(null);
  const [statLabOptionsRetrySeq, setStatLabOptionsRetrySeq] = useState<number>(0);

  const [uploadModalOpen, setUploadModalOpen] = useState<boolean>(false);

  const [overviewData, setOverviewData] =
    useState<DatasetOverviewResponse | null>(null);
  const [overviewLoading, setOverviewLoading] = useState<boolean>(false);
  const [overviewFailure, setOverviewError] = useState<{
    dataset: string;
    message: string;
  } | null>(null);
  const [overviewRetrySeq, setOverviewRetrySeq] = useState<number>(0);

  // Responses still in state from the previous dataset are never shown.
  const filterOptions = isUploadDataset ? null : filterOptionsData;
  const statLabOptions =
    statLabOptionsData?.dataset === filters.dataset ? statLabOptionsData : null;
  const statLabOptionsError =
    statLabOptionsFailure?.dataset === filters.dataset
      ? statLabOptionsFailure.error
      : null;
  const overview =
    isUploadDataset && overviewData?.dataset_id === filters.dataset
      ? overviewData
      : null;
  const overviewError =
    overviewFailure?.dataset === filters.dataset ? overviewFailure.message : null;
  const overviewDateCard = overview?.cards.find(
    (c) => c.column === overview.date_column,
  );
  const dateBounds = isUploadDataset
    ? overviewDateCard?.role === 'date'
      ? { min: overviewDateCard.min, max: overviewDateCard.max }
      : undefined
    : { min: filterOptions?.date_min, max: filterOptions?.date_max };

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

  const activeDatasetName =
    datasets.find((d) => d.id === filters.dataset)?.name ?? filters.dataset;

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

  // Fetch filter options for NovaCart (uploads have no segment filters).
  useEffect(() => {
    if (isUploadDataset) return;
    const controller = new AbortController();
    setLoadingFilterOptions(true);

    get<FilterOptionsResponse>('/api/dashboard/filter-options', {
      params: { dataset: filters.dataset },
      signal: controller.signal,
    })
      .then((res) => {
        setFilterOptionsData(res);
        setLoadingFilterOptions(false);
      })
      .catch((err: unknown) => {
        if (isAbortError(err)) return;
        setFilterOptionsData(null);
        setLoadingFilterOptions(false);
      });

    return () => controller.abort();
  }, [filters.dataset, isUploadDataset]);

  // Fetch the Stat Lab vocabulary of the active dataset.
  useEffect(() => {
    const controller = new AbortController();
    setStatLabOptionsFailure(null);

    get<StatLabOptionsResponse>(
      `/api/statlab/options/${encodeURIComponent(filters.dataset)}`,
      { signal: controller.signal },
    )
      .then((res) => {
        setStatLabOptionsData(res);
      })
      .catch((err: unknown) => {
        if (isAbortError(err)) return;
        setStatLabOptionsData(null);
        setStatLabOptionsFailure({ dataset: filters.dataset, error: toModuleError(err) });
      });

    return () => controller.abort();
  }, [filters.dataset, statLabOptionsRetrySeq]);

  // Fetch the overview of an uploaded dataset; the lens decides whether it has checks.
  useEffect(() => {
    if (!isUploadDataset) return;
    const controller = new AbortController();
    setOverviewLoading(true);
    setOverviewError(null);

    post<DatasetOverviewResponse, DatasetOverviewRequest>(
      `/api/datasets/${encodeURIComponent(filters.dataset)}/overview`,
      { lens },
      { signal: controller.signal },
    )
      .then((res) => {
        setOverviewData(res);
        setOverviewLoading(false);
      })
      .catch((err: unknown) => {
        if (isAbortError(err)) return;
        setOverviewData(null);
        setOverviewError({ dataset: filters.dataset, message: errorMessage(err) });
        setOverviewLoading(false);
      });

    return () => controller.abort();
  }, [filters.dataset, lens, isUploadDataset, overviewRetrySeq]);

  // Fetch KPIs and each of the 4 charts independently for built-in NovaCart only.
  // Failed refetches clear stale card data and disable View SQL only on the failed card.
  useEffect(() => {
    if (isUploadDataset) {
      setKpisData(null);
      setKpisLoading(true);
      setKpisError(null);
      setChartsState(createInitialChartsState());
      return;
    }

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
  }, [filters, lens, isUploadDataset]);

  // Fetch blindspot audit only when filters change for built-in NovaCart (lens toggle does not refetch).
  useEffect(() => {
    if (isUploadDataset) {
      setBlindspotsData(null);
      setBlindspotsLoading(true);
      setBlindspotsError(null);
      return;
    }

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
  }, [filters, isUploadDataset]);

  // The checks sit far down the overview; Stat Lab should open at its top.
  const handleOverviewInvestigate = useCallback(
    (preset: StatLabPreset) => {
      openStatLabWithPreset(preset);
      window.scrollTo({ top: 0 });
    },
    [openStatLabWithPreset],
  );

  const handleInspectSql = useCallback(
    (title: string, traces: SqlTraceEntry[]) => {
      setSqlDrawerState({ open: true, title, traces });
    },
    [],
  );

  const handleCloseSql = useCallback(() => {
    setSqlDrawerState((prev) => ({ ...prev, open: false }));
  }, []);

  const handleUploadSuccess = useCallback(
    (res: DatasetUploadResponse, fileName: string) => {
      setUploadModalOpen(false);
      setDatasets((prev) => {
        if (prev.some((d) => d.id === res.dataset_id)) return prev;
        return [
          ...prev,
          {
            id: res.dataset_id,
            name: fileName,
            source: 'upload',
            row_counts: {},
          },
        ];
      });
      get<Dataset[]>('/api/datasets')
        .then((list) => {
          setDatasets((prev) => {
            if (list.some((d) => d.id === res.dataset_id)) return list;
            const fallback = prev.find((d) => d.id === res.dataset_id);
            return fallback ? [...list, fallback] : list;
          });
        })
        .catch(() => {
          // Keep optimistic dataset entry if background refresh fails.
        });
      setDataset(res.dataset_id);
      setActiveNav('dashboard');
    },
    [setActiveNav, setDataset],
  );

  const allBlindspots = blindspotsData?.blindspots ?? [];
  const kpiBlindspots = allBlindspots.filter((b) => b.target === 'kpi');
  const navBadgeCount = isUploadDataset
    ? (overview?.checks?.length ?? 0)
    : allBlindspots.length;
  const auditSqlDisabled = isUploadDataset
    ? overviewLoading || !overview || overview.sql.length === 0
    : blindspotsLoading ||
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
                      navBadgeCount > 0 && (
                        <span className="tabular-nums rounded-full bg-accent px-1.5 py-0.5 text-[10px] font-semibold leading-none text-surface">
                          {navBadgeCount}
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
          {!isUploadDataset && blindspotsError ? (
            <div className="rounded-md border border-warning/30 bg-warning-subtle px-3 py-2 text-[11px] font-medium text-warning">
              Audit unavailable
            </div>
          ) : (
            <button
              type="button"
              disabled={auditSqlDisabled}
              onClick={() =>
                isUploadDataset
                  ? handleInspectSql(
                      `Dataset Overview · ${overview?.table ?? filters.dataset}`,
                      overview?.sql ?? [],
                    )
                  : handleInspectSql('Blindspot Auditor', blindspotsData?.sql ?? [])
              }
              className="flex w-full items-center justify-between rounded-md border border-border bg-surface-subtle px-3 py-2 text-xs font-medium text-ink-secondary transition-colors hover:border-border-strong hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:cursor-not-allowed disabled:opacity-50"
            >
              <span>
                {isUploadDataset ? 'Inspect Overview SQL' : 'Inspect Audit SQL'}
              </span>
              <span className="tabular-nums rounded-sm bg-surface-muted px-1.5 py-0.5 font-mono text-[10px] text-ink-muted">
                {isUploadDataset
                  ? (overview?.sql.length ?? 0)
                  : (blindspotsData?.sql.length ?? 0)}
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
          statLabOptions={statLabOptions}
          dateBounds={dateBounds}
          isLoadingOptions={!isUploadDataset && loadingFilterOptions}
          onOpenUpload={() => setUploadModalOpen(true)}
        />

        {/* Guided Tour Banner Slot (L-TOUR) */}
        <div data-slot="guided-tour" />

        <main className="flex-1 p-6">
          {activeNav === 'dashboard' && (
            <div className="mx-auto max-w-[1440px] space-y-6">
              {isUploadDataset ? (
                <DatasetOverview
                  datasetName={activeDatasetName}
                  overview={overview}
                  loading={overviewLoading}
                  error={overviewError}
                  onRetry={() => setOverviewRetrySeq((n) => n + 1)}
                  onLeave={() => setDataset(DEFAULT_DATASET)}
                  onInspectSql={handleInspectSql}
                  onInvestigate={handleOverviewInvestigate}
                />
              ) : (
                <>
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
                </>
              )}
            </div>
          )}

          {activeNav === 'statlab' && (
            <div
              data-slot="statlab-workbench"
              className="mx-auto min-w-0 max-w-[1440px]"
            >
              <StatLabWorkbench
                preset={statLabPreset}
                filters={filters}
                filterOptions={filterOptions}
                options={statLabOptions}
                optionsError={statLabOptionsError}
                onRetryOptions={() => setStatLabOptionsRetrySeq((n) => n + 1)}
                overview={overview}
                overviewError={isUploadDataset ? overviewError : null}
                onClearPreset={clearStatLabPreset}
                onInspectSql={handleInspectSql}
              />
            </div>
          )}

          {activeNav === 'data' && (
            <div className="mx-auto max-w-[1440px] space-y-4">
              <div className="rounded-lg border border-border bg-surface p-6 shadow-card">
                <h2 className="text-sm font-semibold text-ink">
                  Registered Datasets
                </h2>
                <p className="mt-1 text-xs text-ink-muted">
                  Switch the active dataset or upload your own CSV.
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
                    className="flex flex-col justify-between rounded-md border border-dashed border-border-strong bg-surface-subtle p-4"
                  >
                    <div>
                      <div className="text-sm font-medium text-ink">
                        Upload Custom CSV (BYO Data)
                      </div>
                      <p className="mt-1 text-xs text-ink-muted">
                        Drag and drop any UTF-8 CSV (≤ 50 MB) with a header row.
                        DuckDB auto-profiles columns, flags skew, small-n, missingness,
                        and multiple-testing checks, and unlocks all Stat Lab studios.
                      </p>
                    </div>
                    <div className="mt-3">
                      <button
                        type="button"
                        data-testid="data-tab-upload-button"
                        onClick={() => setUploadModalOpen(true)}
                        className="rounded-sm border border-accent/30 bg-accent-subtle px-3 py-1.5 text-xs font-medium text-accent-ink transition-colors hover:bg-accent hover:text-surface focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                      >
                        Upload CSV File…
                      </button>
                    </div>
                  </div>
                </div>
              </div>
            </div>
          )}
        </main>
      </div>

      <CsvUploadModal
        open={uploadModalOpen}
        onClose={() => setUploadModalOpen(false)}
        onSuccess={handleUploadSuccess}
      />

      <SqlDrawer
        open={sqlDrawerState.open}
        title={sqlDrawerState.title}
        traces={sqlDrawerState.traces}
        onClose={handleCloseSql}
      />
    </div>
  );
}
