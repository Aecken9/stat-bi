import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { get, isUsingMocks, post } from './api/client';
import { describeError } from './api/errors';
import { DEFAULT_SERVER_INFO, formatUploadLimit, serverInfoFromHeaders } from './api/serverInfo';
import type { components } from './api/types';
import { CsvUploadModal } from './components/CsvUploadModal';
import { DemoUploadNotice } from './components/DemoUploadNotice';
import {
  DashboardGrid,
  type ChartId,
  type ChartSlotState,
} from './components/DashboardGrid';
import { DatasetOverview } from './components/DatasetOverview';
import { HeaderBar } from './components/HeaderBar';
import {
  ExploreView,
  SessionBudgetDrawer,
  WhatChangedBrief,
} from './components/insights';
import { KpiStrip } from './components/KpiStrip';
import { MethodsView } from './components/methods';
import { ErrorPanel } from './components/PanelMessage';
import { SqlDrawer } from './components/SqlDrawer';
import {
  SqlWorkbenchModal,
  type SqlWorkbenchInitialQuery,
} from './components/SqlWorkbench';
import { StatLabWorkbench } from './components/StatLab';
import { toModuleError } from './components/StatLab/format';
import type { ModuleErrorState, StatLabPreset } from './components/StatLab/types';
import { dashboardCoverage, economicsCoverage } from './state/coverage';
import { focusWhenShown, statLabTab } from './state/focus';
import { useDashboardStore, type NavSection } from './state/lens';
import { installStatLabSessionRecorder, useSessionBudgetStore } from './state/sessionBudget';
import { usePanel } from './state/usePanel';
import { datasetLabel } from './state/datasetLabel';
import { DEFAULT_DATASET } from './state/urlSync';
import { holdsUserView } from './tour/restore';
import { LiveAnnouncer } from './components/LiveAnnouncer';

type HealthResponse = components['schemas']['HealthResponse'];
type Dataset = components['schemas']['Dataset'];
type DatasetOverviewRequest = components['schemas']['DatasetOverviewRequest'];
type DatasetOverviewResponse = components['schemas']['DatasetOverviewResponse'];
type DatasetUploadResponse = components['schemas']['DatasetUploadResponse'];
type FilterOptionsResponse = components['schemas']['FilterOptionsResponse'];
type StatLabOptionsResponse = components['schemas']['StatLabOptionsResponse'];
type KpisResponse = components['schemas']['KpisResponse'];
type ChartResponse = components['schemas']['ChartResponse'];
type BlindspotsResponse = components['schemas']['BlindspotsResponse'];
type SqlTraceEntry = components['schemas']['SqlTraceEntry'];

// 'methods' is a view of its own, held in local state so it needs no change to the shared nav type.
type NavId = NavSection | 'methods';

const NAV_ITEMS: { id: NavId; label: string; description: string }[] = [
  { id: 'dashboard', label: 'Dashboard', description: 'Executive BI & Lens' },
  { id: 'explore', label: 'Explore', description: 'BH-FDR scan & root cause' },
  { id: 'statlab', label: 'Stat Lab', description: '5 modeling studios' },
  { id: 'methods', label: 'Methods', description: 'Validation by simulation' },
  { id: 'data', label: 'Data', description: 'NovaCart & BYO CSV' },
];

function NavIcon({ id }: { id: NavId }) {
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
  if (id === 'explore') {
    return (
      <svg
        className="h-4 w-4 shrink-0"
        viewBox="0 0 20 20"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.75"
        aria-hidden="true"
      >
        <circle cx="9.25" cy="9.25" r="5.75" />
        <path d="M13.5 13.5L17 17" strokeLinecap="round" />
        <path d="M9.25 6.75v5M6.75 9.25h5" strokeLinecap="round" />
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
  if (id === 'methods') {
    return (
      <svg
        className="h-4 w-4 shrink-0"
        viewBox="0 0 20 20"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.75"
        aria-hidden="true"
      >
        <path d="M7.5 3h5M8.5 3v4.5L4.25 15a1.5 1.5 0 0 0 1.3 2.25h8.9a1.5 1.5 0 0 0 1.3-2.25L11.5 7.5V3" strokeLinecap="round" strokeLinejoin="round" />
        <path d="M6.5 12.5h7" strokeLinecap="round" />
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

export default function App() {
  const activeNav = useDashboardStore((s) => s.activeNav);
  const lens = useDashboardStore((s) => s.lens);
  const filters = useDashboardStore((s) => s.filters);
  const statLabPreset = useDashboardStore((s) => s.statLabPreset);
  const statLabSession = useDashboardStore((s) => s.statLabSession);
  const comparisonMode = useDashboardStore((s) => s.comparisonMode);
  const comparisonWindow = useDashboardStore((s) => s.comparisonWindow);
  const kpiThresholds = useDashboardStore((s) => s.kpiThresholds);
  // What the dashboard shows: during a Stat Lab handoff, still the user's own filters.
  const dashboardFilters = useDashboardStore((s) => s.returnFilters ?? s.filters);
  const setActiveNav = useDashboardStore((s) => s.setActiveNav);
  const setDataset = useDashboardStore((s) => s.setDataset);
  const openStatLabWithPreset = useDashboardStore((s) => s.openStatLabWithPreset);
  const investigate = (preset: StatLabPreset) => {
    openStatLabWithPreset(preset);
    focusWhenShown(statLabTab(preset.module));
  };
  const clearStatLabPreset = useDashboardStore((s) => s.clearStatLabPreset);
  const hydrateFromUrl = useDashboardStore((s) => s.hydrateFromUrl);

  const mocksEnabled = isUsingMocks();
  const [methodsOpen, setMethodsOpen] = useState<boolean>(false);
  // What the main column shows: the Methods page, or the active section.
  const shownNav: NavSection | null = methodsOpen ? null : activeNav;
  // Any navigation made elsewhere leaves the Methods page: a section change, browser history, or
  // a button on the guided tour, whose steps point at the data views.
  useEffect(() => setMethodsOpen(false), [activeNav]);
  useEffect(() => {
    if (!methodsOpen) return;
    const leave = () => setMethodsOpen(false);
    const onClick = (event: MouseEvent) => {
      if ((event.target as Element).closest('[data-testid="guided-tour-bar"]')) leave();
    };
    window.addEventListener('popstate', leave);
    document.addEventListener('click', onClick, true);
    return () => {
      window.removeEventListener('popstate', leave);
      document.removeEventListener('click', onClick, true);
    };
  }, [methodsOpen]);

  const [healthLabel, setHealthLabel] = useState<string>('Checking connection…');
  const [serverInfo, setServerInfo] = useState(DEFAULT_SERVER_INFO);
  const [datasets, setDatasets] = useState<Dataset[]>([]);
  const [datasetsError, setDatasetsError] = useState<string | null>(null);
  // Bumped by every Retry button: whatever failed is asked for again.
  const [attempt, setAttempt] = useState<number>(0);
  const retry = useCallback(() => setAttempt((n) => n + 1), []);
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

  const [uploadModalOpen, setUploadModalOpen] = useState<boolean>(false);

  const [overviewData, setOverviewData] =
    useState<DatasetOverviewResponse | null>(null);
  const [overviewLoading, setOverviewLoading] = useState<boolean>(false);
  const [overviewFailure, setOverviewError] = useState<{
    dataset: string;
    message: string;
  } | null>(null);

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

  const [sqlWorkbenchState, setSqlWorkbenchState] = useState<{
    open: boolean;
    sessionKey: number;
    initial: SqlWorkbenchInitialQuery;
  }>({
    open: false,
    sessionKey: 0,
    initial: { dataset: DEFAULT_DATASET },
  });

  // Sync browser back/forward history changes (including Stat Lab presets) into zustand store.
  useEffect(() => {
    function handlePopState() {
      hydrateFromUrl(window.location.search);
    }
    window.addEventListener('popstate', handlePopState);
    return () => window.removeEventListener('popstate', handlePopState);
  }, [hydrateFromUrl]);

  // Passively log Stat Lab test runs into the advisory session multiplicity budget.
  useEffect(() => installStatLabSessionRecorder(), []);

  // Fetch API health and dataset list once on mount.
  useEffect(() => {
    const controller = new AbortController();

    setDatasetsError(null);

    get<HealthResponse>('/api/health', {
      signal: controller.signal,
      onHeaders: (headers) => setServerInfo(serverInfoFromHeaders(headers)),
    })
      .then((res) => {
        setHealthLabel(`${res.status.toUpperCase()} · ${res.dataset_version}`);
      })
      .catch((err: unknown) => {
        if (isAbortError(err)) return;
        setHealthLabel(mocksEnabled ? 'Mock fixture missing' : 'API offline');
      });

    get<Dataset[]>('/api/datasets', { signal: controller.signal })
      .then((res) => {
        setDatasets(res);
      })
      .catch((err: unknown) => {
        if (isAbortError(err)) return;
        setDatasets([]);
        setDatasetsError(describeError(err));
      });

    return () => controller.abort();
  }, [mocksEnabled, attempt]);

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
  }, [filters.dataset, isUploadDataset, attempt]);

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
  }, [filters.dataset, attempt]);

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
        setOverviewError({ dataset: filters.dataset, message: describeError(err) });
        setOverviewLoading(false);
      });

    return () => controller.abort();
  }, [filters.dataset, lens, isUploadDataset, attempt]);

  // The dashboard's requests (NovaCart only). A view the date range cannot answer
  // is not asked for: it shows why instead.
  const enabled = !isUploadDataset;
  const coverage = dashboardCoverage(
    dashboardFilters,
    filterOptions,
    loadingFilterOptions,
    comparisonMode,
  );
  const comparisonPayload = {
    ...(comparisonMode ? { comparison_mode: comparisonMode } : {}),
    ...(comparisonMode === 'custom' && comparisonWindow
      ? { comparison_window: comparisonWindow }
      : {}),
  };
  const kpiBody = JSON.stringify({
    filters: dashboardFilters,
    lens,
    include_sparklines: true,
    ...(kpiThresholds ? { thresholds: kpiThresholds } : {}),
    ...comparisonPayload,
  });
  const panelBody = JSON.stringify({ filters: dashboardFilters, lens });
  const comparisonChartBody = comparisonMode
    ? JSON.stringify({ filters: dashboardFilters, lens, options: comparisonPayload })
    : panelBody;
  const kpis = usePanel<KpisResponse>({
    enabled,
    path: '/api/dashboard/kpis',
    body: kpiBody,
    coverage: coverage.kpis,
    attempt,
  });
  const chartRequest = (chartId: ChartId) => ({
    enabled,
    path: `/api/dashboard/chart/${chartId}`,
    body: chartId === 'channel' || chartId === 'aov' ? comparisonChartBody : panelBody,
    coverage: coverage[chartId],
    attempt,
  });
  const charts: Record<ChartId, ChartSlotState> = {
    trend: usePanel<ChartResponse>(chartRequest('trend')),
    channel: usePanel<ChartResponse>(chartRequest('channel')),
    campaigns: usePanel<ChartResponse>(chartRequest('campaigns')),
    aov: usePanel<ChartResponse>(chartRequest('aov')),
  };
  // The lens only changes how the audit is shown, so it is not part of its request;
  // an audit of another cohort is never left on screen.
  const audit = usePanel<BlindspotsResponse>({
    enabled,
    path: '/api/dashboard/blindspots',
    body: JSON.stringify({ filters: dashboardFilters }),
    keepStale: false,
    attempt,
  });

  // Record Statistical Lens KPI tests into the advisory session multiplicity budget.
  const recordBudgetTests = useSessionBudgetStore((s) => s.recordTests);
  useEffect(() => {
    if (lens !== 'statistical' || !kpis.data) return;
    const now = new Date().toISOString();
    const kpiRecords = kpis.data.kpis
      .filter((k) => k.verdict && k.verdict.p_value !== null && k.verdict.p_value !== undefined)
      .map((k) => ({
        id: `kpi-${k.id}-${k.comparison_window ?? kpis.data?.comparison_window ?? 'win'}`,
        ran_at: now,
        source: 'kpi' as const,
        label: `KPI ${k.label} (${k.comparison_window ?? kpis.data?.comparison_window ?? ''})`,
        metric: k.id,
        p_value: k.verdict?.p_value ?? null,
        verdict_state: k.verdict?.state ?? null,
        sql: kpis.data?.sql ?? [],
      }));
    if (kpiRecords.length > 0) {
      recordBudgetTests(kpiRecords);
    }
  }, [lens, kpis.data, recordBudgetTests]);

  // Each view opens at its top; the dashboard comes back where it was left.
  const dashboardScroll = useRef(0);
  useEffect(() => {
    window.history.scrollRestoration = 'manual';
  }, []);
  useLayoutEffect(() => {
    dashboardScroll.current = 0;
  }, [filters.dataset]);
  useLayoutEffect(() => {
    if (shownNav !== 'dashboard') {
      window.scrollTo(0, 0);
      return;
    }
    window.scrollTo(0, dashboardScroll.current);
    const record = () => {
      // The tour's own scrolling is not where the user left the dashboard.
      if (!holdsUserView()) dashboardScroll.current = window.scrollY;
    };
    window.addEventListener('scroll', record, { passive: true });
    return () => window.removeEventListener('scroll', record);
  }, [shownNav]);

  const handleInspectSql = useCallback(
    (title: string, traces: SqlTraceEntry[]) => {
      setSqlDrawerState({ open: true, title, traces });
    },
    [],
  );

  const handleCloseSql = useCallback(() => {
    setSqlDrawerState((prev) => ({ ...prev, open: false }));
  }, []);

  const handleOpenSqlWorkbench = useCallback(() => {
    setSqlWorkbenchState((prev) => ({
      open: true,
      sessionKey: prev.sessionKey + 1,
      initial: { dataset: filters.dataset },
    }));
  }, [filters.dataset]);

  const handleOpenTraceInWorkbench = useCallback(
    (entry: SqlTraceEntry) => {
      setSqlDrawerState((prev) => ({ ...prev, open: false }));
      setSqlWorkbenchState((prev) => ({
        open: true,
        sessionKey: prev.sessionKey + 1,
        initial: {
          dataset: filters.dataset,
          sql: entry.sql,
          params: entry.params,
          label: entry.label,
        },
      }));
    },
    [filters.dataset],
  );

  const handleCloseSqlWorkbench = useCallback(() => {
    setSqlWorkbenchState((prev) => ({ ...prev, open: false }));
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

  const allBlindspots = audit.data?.blindspots ?? [];
  const kpiBlindspots = allBlindspots.filter((b) => b.target === 'kpi');
  const navBadgeCount = isUploadDataset
    ? (overview?.checks?.length ?? 0)
    : allBlindspots.length;
  const auditSqlDisabled = isUploadDataset
    ? overviewLoading || !overview || overview.sql.length === 0
    : audit.loading || !audit.data || audit.data.sql.length === 0;

  return (
    <div className="flex min-h-screen bg-canvas text-ink">
      {/* First stop for keyboard users: jump over the rail and the filter bar. */}
      <a
        href="#main-content"
        onClick={(event) => {
          event.preventDefault();
          document.getElementById('main-content')?.focus();
        }}
        className="sr-only z-[60] rounded-md bg-accent px-4 py-2 text-sm font-semibold text-surface focus:not-sr-only focus:fixed focus:left-3 focus:top-3 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-offset-2 focus-visible:ring-accent"
      >
        Skip to main content
      </a>
      <LiveAnnouncer />
      {/* Left Navigation Rail */}
      <aside
        aria-label="Primary navigation"
        // A narrow rail below xl, so the header controls and charts keep their width.
        className="sticky top-0 flex h-screen w-[88px] shrink-0 flex-col self-start overflow-y-auto border-r border-border bg-surface xl:w-sidebar"
      >
        <div className="flex h-header shrink-0 items-center justify-center gap-3 border-b border-border px-2 xl:justify-start xl:px-5">
          <div className="flex h-8 w-8 items-center justify-center rounded-md bg-accent text-sm font-semibold text-surface shadow-card">
            SL
          </div>
          <div className="sr-only min-w-0 xl:not-sr-only">
            <div className="truncate text-sm font-semibold tracking-tight text-ink">
              StatLens BI
            </div>
            <div className="truncate text-xs text-ink-muted">
              Statistical Intelligence
            </div>
          </div>
        </div>

        <nav aria-label="Views" className="flex-1 space-y-1 p-2 xl:p-3">
          {NAV_ITEMS.map((item) => {
            const isActive = item.id === 'methods' ? methodsOpen : shownNav === item.id;
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => {
                  if (item.id === 'methods') {
                    setMethodsOpen(true);
                    return;
                  }
                  setMethodsOpen(false);
                  setActiveNav(item.id);
                }}
                aria-current={isActive ? 'page' : undefined}
                className={`relative flex w-full flex-col items-center gap-1 rounded-md px-1 py-2 text-center transition-colors xl:flex-row xl:gap-3 xl:px-3 xl:py-2.5 xl:text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent ${
                  isActive
                    ? 'bg-accent-subtle text-accent-ink'
                    : 'text-ink-secondary hover:bg-surface-muted hover:text-ink'
                }`}
              >
                <NavIcon id={item.id} />
                <div className="min-w-0 xl:flex-1">
                  <div className="flex items-center justify-center gap-2 xl:justify-between">
                    <span className="text-[13px] font-medium leading-tight xl:text-sm">
                      {item.label}
                    </span>
                    {item.id === 'dashboard' &&
                      lens === 'statistical' &&
                      navBadgeCount > 0 && (
                        <span className="tabular-nums absolute right-1.5 top-1 rounded-full bg-accent px-1.5 py-0.5 text-[13px] font-semibold leading-none text-surface xl:static">
                          {navBadgeCount}
                        </span>
                      )}
                  </div>
                  <div className="hidden truncate text-xs text-ink-muted xl:block">
                    {item.description}
                  </div>
                </div>
              </button>
            );
          })}
        </nav>

        {/* Audit SQL quick action & Data source status */}
        <div className="space-y-2 border-t border-border p-2 xl:space-y-2.5 xl:p-4">
          {!isUploadDataset && audit.error ? (
            <div
              title="Audit unavailable"
              className="rounded-md border border-warning/30 bg-warning-subtle px-1 py-2 text-center text-[13px] font-medium text-warning xl:px-3 xl:text-left xl:text-[13px]"
            >
              <span className="xl:hidden">No audit</span>
              <span className="hidden xl:inline">Audit unavailable</span>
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
                  : handleInspectSql('Blindspot Auditor', audit.data?.sql ?? [])
              }
              title={isUploadDataset ? 'Inspect Overview SQL' : 'Inspect Audit SQL'}
              className="flex w-full flex-col items-center justify-between gap-1 rounded-md border border-border bg-surface-subtle px-1 py-2 text-[13px] font-medium xl:flex-row xl:px-3 xl:text-xs text-ink-secondary transition-colors hover:border-border-strong hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:cursor-not-allowed disabled:opacity-50"
            >
              <span aria-hidden="true" className="xl:hidden">
                SQL
              </span>
              <span className="sr-only xl:not-sr-only">
                {isUploadDataset ? 'Inspect Overview SQL' : 'Inspect Audit SQL'}
              </span>
              <span className="tabular-nums rounded-sm bg-surface-muted px-1.5 py-0.5 font-mono text-[13px] text-ink-muted">
                {isUploadDataset
                  ? (overview?.sql.length ?? 0)
                  : (audit.data?.sql.length ?? 0)}
              </span>
            </button>
          )}

          <div
            title={healthLabel}
            className="rounded-md border border-border bg-surface-subtle p-2 text-center xl:p-3 xl:text-left"
          >
            <div className="flex items-center justify-center text-xs font-medium text-ink-secondary xl:justify-between">
              <span className="hidden xl:inline">Data Source</span>
              <span className="rounded-sm bg-accent-subtle px-1.5 py-0.5 font-mono text-[13px] text-accent-ink">
                {mocksEnabled ? 'MOCK' : 'API'}
              </span>
            </div>
            <p className="mt-1 truncate font-mono text-[13px] text-ink-secondary xl:hidden">
              {healthLabel.split(' · ')[0]}
            </p>
            <p className="mt-1 hidden truncate font-mono text-[13px] text-ink-secondary xl:block">
              {healthLabel}
            </p>
            <p className="mt-0.5 hidden text-[13px] text-ink-muted xl:block">
              DuckDB semantic layer
            </p>
          </div>
        </div>
      </aside>

      {/* Main Content Column */}
      <div className="flex min-w-0 flex-1 flex-col">
        {/* The header's title and filters belong to the data views, not to Methods. */}
        {!methodsOpen && (
          <HeaderBar
            datasets={datasets}
            filterOptions={filterOptions}
            statLabOptions={statLabOptions}
            dateBounds={dateBounds}
            isLoadingOptions={!isUploadDataset && loadingFilterOptions}
            onOpenUpload={() => setUploadModalOpen(true)}
            onOpenSqlWorkbench={handleOpenSqlWorkbench}
          />
        )}

        {/* Guided Tour Banner Slot (L-TOUR) */}
        <div data-slot="guided-tour" hidden={methodsOpen} />

        <main id="main-content" tabIndex={-1} className="flex-1 p-4 outline-none xl:p-6">
          {shownNav === 'dashboard' && (
            <div className="mx-auto w-full max-w-[1800px] space-y-6">
              {isUploadDataset ? (
                <DatasetOverview
                  datasetName={activeDatasetName}
                  overview={overview}
                  loading={overviewLoading}
                  error={overviewError}
                  onRetry={retry}
                  onLeave={() => setDataset(DEFAULT_DATASET)}
                  onInspectSql={handleInspectSql}
                  onInvestigate={investigate}
                />
              ) : (
                <>
                  <WhatChangedBrief
                    filters={dashboardFilters}
                    statLabOptions={statLabOptions}
                    onInspectSql={handleInspectSql}
                    onInvestigate={investigate}
                    onOpenExplore={() => setActiveNav('explore')}
                  />

                  <KpiStrip
                    kpis={kpis.data?.kpis ?? []}
                    sql={kpis.data?.sql ?? []}
                    blindspots={kpiBlindspots}
                    blindspotsLoading={audit.loading}
                    blindspotsError={audit.error}
                    loading={kpis.loading}
                    error={kpis.error}
                    notice={kpis.notice}
                    onRetry={retry}
                    onInspectSql={handleInspectSql}
                    onInvestigate={investigate}
                  />

                  <DashboardGrid
                    charts={charts}
                    economicsCoverage={economicsCoverage(
                      dashboardFilters,
                      filterOptions,
                      loadingFilterOptions,
                      comparisonMode,
                    )}
                    blindspots={allBlindspots}
                    onRetry={retry}
                    onInspectSql={handleInspectSql}
                    onInvestigate={investigate}
                  />
                </>
              )}
            </div>
          )}

          {shownNav === 'explore' && (
            <ExploreView
              filters={filters}
              datasetName={datasetLabel(filters.dataset, datasets)}
              statLabOptions={statLabOptions}
              onInspectSql={handleInspectSql}
              onInvestigate={investigate}
            />
          )}

          {shownNav === 'statlab' && (
            <div
              data-slot="statlab-workbench"
              className="mx-auto min-w-0 max-w-[1440px]"
            >
              <StatLabWorkbench
                key={statLabSession}
                preset={statLabPreset}
                filters={filters}
                datasetName={datasetLabel(filters.dataset, datasets)}
                filterOptions={filterOptions}
                options={statLabOptions}
                optionsError={statLabOptionsError}
                onRetryOptions={retry}
                overview={overview}
                overviewError={isUploadDataset ? overviewError : null}
                onClearPreset={clearStatLabPreset}
                onInspectSql={handleInspectSql}
              />
            </div>
          )}

          {methodsOpen && <MethodsView />}

          {shownNav === 'data' && (
            <div className="mx-auto max-w-[1440px] space-y-4">
              <div className="rounded-lg border border-border bg-surface p-6 shadow-card">
                <h2 className="text-sm font-semibold text-ink">
                  Registered Datasets
                </h2>
                <p className="mt-1 text-xs text-ink-muted">
                  Switch the active dataset or upload your own CSV.
                </p>

                {datasetsError && (
                  <div className="mt-4">
                    <ErrorPanel
                      title="Unable to list datasets"
                      message={datasetsError}
                      onRetry={retry}
                    />
                  </div>
                )}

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
                              {ds.source === 'builtin' ? ds.name : datasetLabel(ds.id, datasets)}
                            </span>
                            <span
                              className={`rounded-sm px-2 py-0.5 text-[13px] font-medium ${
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
                                className="tabular-nums rounded-sm border border-border bg-surface px-2 py-0.5 font-mono text-[13px] text-ink-secondary"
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
                        Drag and drop any UTF-8 CSV (≤{' '}
                        {formatUploadLimit(serverInfo.maxUploadBytes)}) with a header row.
                        DuckDB auto-profiles columns, flags skew, small-n, missingness,
                        and multiple-testing checks, and unlocks all Stat Lab studios.
                      </p>
                      {serverInfo.demo && (
                        <div className="mt-2">
                          <DemoUploadNotice />
                        </div>
                      )}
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
        server={serverInfo}
      />

      <SqlDrawer
        open={sqlDrawerState.open}
        title={sqlDrawerState.title}
        traces={sqlDrawerState.traces}
        onClose={handleCloseSql}
        onOpenInWorkbench={handleOpenTraceInWorkbench}
      />

      <SqlWorkbenchModal
        open={sqlWorkbenchState.open}
        sessionKey={sqlWorkbenchState.sessionKey}
        datasets={datasets}
        initial={sqlWorkbenchState.initial}
        onClose={handleCloseSqlWorkbench}
      />

      <SessionBudgetDrawer onInspectSql={handleInspectSql} />
    </div>
  );
}
