import { useEffect, useState } from 'react';
import type { Data } from 'plotly.js';
import { get, isUsingMocks } from './api/client';
import { PlotlyChart } from './charts/PlotlyChart';
import { theme } from './theme';

type NavSection = 'dashboard' | 'statlab' | 'data';
type LensMode = 'traditional' | 'statistical';

interface HealthResponse {
  status: string;
  dataset_version: string;
}

interface KpiPlaceholder {
  id: string;
  label: string;
  value: string;
  delta: string;
  lensNote: string;
  badgeLabel: string;
  badgeTone: 'signal' | 'noise' | 'warning';
}

interface ChartPlaceholder {
  id: string;
  title: string;
  subtitle: string;
  badgeText: string;
  traces: Data[];
  yAxisTitle: string;
}

const KPI_PLACEHOLDERS: KpiPlaceholder[] = [
  {
    id: 'sessions',
    label: 'Sessions',
    value: '60,000',
    delta: '+2.4% MoM',
    lensNote: '95% CI [59.1k, 60.9k]',
    badgeLabel: 'Signal · p < 0.01',
    badgeTone: 'signal',
  },
  {
    id: 'conversion',
    label: 'Conversion Rate',
    value: '12.40%',
    delta: '-6.0% MoM',
    lensNote: '95% Wilson CI [11.9%, 12.9%]',
    badgeLabel: 'Noise · p = 0.31',
    badgeTone: 'noise',
  },
  {
    id: 'revenue',
    label: 'Gross Revenue',
    value: '$892,410',
    delta: '+4.8% MoM',
    lensNote: '95% CI [$868k, $917k]',
    badgeLabel: 'Signal · p = 0.02',
    badgeTone: 'signal',
  },
  {
    id: 'aov',
    label: 'Average Order Value',
    value: '$119.95',
    delta: '+18.3% QoQ',
    lensNote: 'Median $84.20 (-4.1%)',
    badgeLabel: 'Skew Warning · γ₁ > 3',
    badgeTone: 'warning',
  },
  {
    id: 'net_margin',
    label: 'Net Margin',
    value: '34.2%',
    delta: '-1.2 pp',
    lensNote: 'Controlled β = -4.8 pp',
    badgeLabel: 'Confounded',
    badgeTone: 'warning',
  },
];

const CHART_PLACEHOLDERS: ChartPlaceholder[] = [
  {
    id: 'trend',
    title: 'Daily Performance Trend',
    subtitle: 'Conversion rate & session volume over time',
    badgeText: 'Trend + CI Ribbon Slot',
    yAxisTitle: 'Rate (%)',
    traces: [
      {
        type: 'scatter',
        mode: 'lines',
        name: 'Placeholder series',
        x: ['Jan', 'Mar', 'May', 'Jul', 'Sep', 'Nov'],
        y: [12.6, 12.9, 12.5, 12.8, 12.2, 12.4],
        line: { color: theme.colors.chartPalette[0], width: 2, dash: 'dot' },
      },
    ],
  },
  {
    id: 'channel',
    title: 'Channel Funnel & Mix',
    subtitle: 'Acquisition channel conversion & volume composition',
    badgeText: 'Simpson Mix-Shift Slot',
    yAxisTitle: 'Conversion (%)',
    traces: [
      {
        type: 'bar',
        name: 'Placeholder channels',
        x: ['Organic', 'Paid Search', 'Email', 'Paid Social'],
        y: [15.4, 13.8, 18.2, 7.6],
        marker: { color: theme.colors.borderStrong },
      },
    ],
  },
  {
    id: 'campaigns',
    title: 'Campaign Leaderboard',
    subtitle: 'Campaign conversion vs. sample size shrinkage',
    badgeText: 'Funnel / EB Shrinkage Slot',
    yAxisTitle: 'Lift (%)',
    traces: [
      {
        type: 'bar',
        name: 'Placeholder campaigns',
        x: ['Camp A', 'Camp B', 'Camp C', 'Camp D', 'Camp E'],
        y: [19.5, 14.2, 13.1, 11.9, 9.8],
        marker: { color: theme.colors.borderStrong },
      },
    ],
  },
  {
    id: 'aov',
    title: 'Order Value & Promo Distribution',
    subtitle: 'Mean vs. median AOV & outlier sensitivity',
    badgeText: 'Skew & Trim Slot',
    yAxisTitle: 'Order Value ($)',
    traces: [
      {
        type: 'bar',
        name: 'Placeholder segments',
        x: ['No Promo', '10% Promo', '20% Promo'],
        y: [92, 108, 134],
        marker: { color: theme.colors.borderStrong },
      },
    ],
  },
];

const NAV_ITEMS: { id: NavSection; label: string; description: string }[] = [
  { id: 'dashboard', label: 'Dashboard', description: 'Executive BI & Lens' },
  { id: 'statlab', label: 'Stat Lab', description: '4 modeling studios' },
  { id: 'data', label: 'Data', description: 'NovaCart & BYO CSV' },
];

const STATLAB_MODULES = [
  'Hypothesis & A/B Studio',
  'Driver & Confounding Modeler',
  'Time-Series Intelligence',
  'Distribution & Outlier Sensitivity',
];

function NavIcon({ id }: { id: NavSection }) {
  if (id === 'dashboard') {
    return (
      <svg className="h-4 w-4 shrink-0" viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="1.75" aria-hidden="true">
        <rect x="2.5" y="2.5" width="6" height="6" rx="1.25" />
        <rect x="11.5" y="2.5" width="6" height="6" rx="1.25" />
        <rect x="2.5" y="11.5" width="6" height="6" rx="1.25" />
        <rect x="11.5" y="11.5" width="6" height="6" rx="1.25" />
      </svg>
    );
  }
  if (id === 'statlab') {
    return (
      <svg className="h-4 w-4 shrink-0" viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="1.75" aria-hidden="true">
        <path d="M3 15.5h14" strokeLinecap="round" />
        <path d="M5 13c1.5-5 3-7 5-7s3.5 2 5 7" strokeLinecap="round" strokeLinejoin="round" />
        <circle cx="10" cy="6" r="1.25" fill="currentColor" />
      </svg>
    );
  }
  return (
    <svg className="h-4 w-4 shrink-0" viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="1.75" aria-hidden="true">
      <ellipse cx="10" cy="5" rx="6.5" ry="2.25" />
      <path d="M3.5 5v5c0 1.24 2.91 2.25 6.5 2.25s6.5-1.01 6.5-2.25V5" />
      <path d="M3.5 10v5c0 1.24 2.91 2.25 6.5 2.25s6.5-1.01 6.5-2.25v-5" />
    </svg>
  );
}

function badgeClasses(tone: KpiPlaceholder['badgeTone']): string {
  switch (tone) {
    case 'signal':
      return 'bg-signal-subtle text-signal border-signal/20';
    case 'warning':
      return 'bg-warning-subtle text-warning border-warning/20';
    case 'noise':
    default:
      return 'bg-noise-subtle text-noise border-border';
  }
}

export default function App() {
  const [activeNav, setActiveNav] = useState<NavSection>('dashboard');
  const [lens, setLens] = useState<LensMode>('traditional');
  const [healthLabel, setHealthLabel] = useState<string>('Checking connection…');
  const mocksEnabled = isUsingMocks();

  useEffect(() => {
    const controller = new AbortController();
    get<HealthResponse>('/api/health', { signal: controller.signal })
      .then((res) => {
        setHealthLabel(`${res.status.toUpperCase()} · ${res.dataset_version}`);
      })
      .catch((err: unknown) => {
        if (err instanceof DOMException && err.name === 'AbortError') return;
        setHealthLabel(mocksEnabled ? 'Mock fixture missing' : 'API offline (dev shell)');
      });
    return () => controller.abort();
  }, [mocksEnabled]);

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
              Statistical BI Shell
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
                <div className="min-w-0">
                  <div className="text-sm font-medium leading-tight">{item.label}</div>
                  <div className="truncate text-xs text-ink-muted">{item.description}</div>
                </div>
              </button>
            );
          })}
        </nav>

        <div className="border-t border-border p-4">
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
            <p className="mt-0.5 text-xs text-ink-muted">
              W0 scaffold shell · NovaCart schema ready
            </p>
          </div>
        </div>
      </aside>

      {/* Main Content Column */}
      <div className="flex min-w-0 flex-1 flex-col">
        {/* Top Header Slot */}
        <header className="sticky top-0 z-10 flex min-h-header flex-wrap items-center justify-between gap-4 border-b border-border bg-surface/95 px-6 py-3 backdrop-blur">
          <div className="flex flex-wrap items-center gap-3">
            <div>
              <h1 className="text-base font-semibold tracking-tight text-ink">
                {activeNav === 'dashboard' && 'Executive BI Dashboard'}
                {activeNav === 'statlab' && 'Integrated Stat Lab'}
                {activeNav === 'data' && 'Datasets & CSV Ingestion'}
              </h1>
              <p className="text-xs text-ink-muted">
                Header slot · Dataset switcher &amp; global filter bar attach here
              </p>
            </div>

            {/* Filter Placeholder Pills */}
            <div className="hidden items-center gap-2 border-l border-border pl-4 md:flex">
              {['Dataset: NovaCart', 'Date: 12M', 'Channel: All', 'Region: All'].map(
                (chip) => (
                  <span
                    key={chip}
                    className="rounded-sm border border-dashed border-border-strong bg-surface-subtle px-2.5 py-1 text-xs text-ink-secondary"
                  >
                    {chip}
                  </span>
                ),
              )}
            </div>
          </div>

          {/* Lens Toggle Slot */}
          <div
            role="group"
            aria-label="Analysis lens mode"
            className="inline-flex items-center rounded-md border border-border bg-surface-muted p-0.5"
          >
            <button
              type="button"
              onClick={() => setLens('traditional')}
              aria-pressed={lens === 'traditional'}
              className={`rounded-sm px-3 py-1.5 text-xs font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent ${
                lens === 'traditional'
                  ? 'bg-surface text-ink shadow-card'
                  : 'text-ink-secondary hover:text-ink'
              }`}
            >
              Traditional BI
            </button>
            <button
              type="button"
              onClick={() => setLens('statistical')}
              aria-pressed={lens === 'statistical'}
              className={`rounded-sm px-3 py-1.5 text-xs font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent ${
                lens === 'statistical'
                  ? 'bg-accent text-surface shadow-card'
                  : 'text-ink-secondary hover:text-ink'
              }`}
            >
              Statistical Lens
            </button>
          </div>
        </header>

        {/* Main Grid Slot */}
        <main className="flex-1 p-6">
          {activeNav === 'dashboard' && (
            <div className="mx-auto max-w-[1440px] space-y-6">
              {/* 5 KPI Placeholders */}
              <section aria-label="KPI summary strip">
                <div className="mb-3 flex items-center justify-between">
                  <h2 className="text-xs font-semibold uppercase tracking-wider text-ink-muted">
                    Key Performance Indicators (Placeholder Strip)
                  </h2>
                  <span className="text-xs text-ink-muted">
                    Mode:{' '}
                    <span className="font-medium text-ink-secondary">
                      {lens === 'traditional' ? 'Traditional BI' : 'Statistical Lens'}
                    </span>
                  </span>
                </div>

                <div className="grid grid-cols-1 gap-grid-gap sm:grid-cols-2 lg:grid-cols-5">
                  {KPI_PLACEHOLDERS.map((kpi) => (
                    <article
                      key={kpi.id}
                      className="rounded-lg border border-border bg-surface p-4 shadow-card"
                    >
                      <div className="flex items-start justify-between gap-2">
                        <span className="text-xs font-medium text-ink-secondary">
                          {kpi.label}
                        </span>
                        <span className="rounded-sm border border-dashed border-border-strong px-1.5 py-0.5 text-[10px] font-medium uppercase tracking-wide text-ink-muted">
                          W0 Slot
                        </span>
                      </div>

                      <div className="mt-2 flex items-baseline justify-between gap-2">
                        <span className="tabular-nums text-kpi font-semibold tracking-tight text-ink">
                          {kpi.value}
                        </span>
                        <span className="tabular-nums text-xs font-medium text-ink-secondary">
                          {kpi.delta}
                        </span>
                      </div>

                      {lens === 'statistical' ? (
                        <div className="mt-3 space-y-1.5 border-t border-border pt-2.5">
                          <div className="tabular-nums text-xs text-ink-secondary">
                            {kpi.lensNote}
                          </div>
                          <span
                            className={`inline-flex items-center rounded-full border px-2 py-0.5 text-[11px] font-medium ${badgeClasses(
                              kpi.badgeTone,
                            )}`}
                          >
                            {kpi.badgeLabel}
                          </span>
                        </div>
                      ) : (
                        <div className="mt-3 border-t border-border pt-2.5 text-xs text-ink-muted">
                          Toggle Statistical Lens for CI &amp; p-value
                        </div>
                      )}
                    </article>
                  ))}
                </div>
              </section>

              {/* 4 Placeholder Chart Cards */}
              <section aria-label="Dashboard chart grid">
                <div className="mb-3 flex items-center justify-between">
                  <h2 className="text-xs font-semibold uppercase tracking-wider text-ink-muted">
                    Analytical Views (4 Chart Card Slots)
                  </h2>
                  <span className="text-xs text-ink-muted">
                    Plotly layout helper · displayModeBar disabled
                  </span>
                </div>

                <div className="grid grid-cols-1 gap-grid-gap xl:grid-cols-2">
                  {CHART_PLACEHOLDERS.map((card) => (
                    <article
                      key={card.id}
                      className="flex flex-col rounded-lg border border-border bg-surface p-card shadow-card"
                    >
                      <div className="flex flex-wrap items-start justify-between gap-3">
                        <div>
                          <div className="flex items-center gap-2">
                            <h3 className="text-sm font-semibold text-ink">{card.title}</h3>
                            {lens === 'statistical' && (
                              <span className="rounded-full border border-accent/25 bg-accent-subtle px-2 py-0.5 text-[11px] font-medium text-accent-ink">
                                {card.badgeText}
                              </span>
                            )}
                          </div>
                          <p className="mt-0.5 text-xs text-ink-muted">{card.subtitle}</p>
                        </div>

                        <button
                          type="button"
                          disabled
                          title="SQL Inspector wired in L-FE-SHELL"
                          className="rounded-sm border border-border bg-surface-subtle px-2.5 py-1 text-xs font-medium text-ink-secondary opacity-75"
                        >
                          View SQL
                        </button>
                      </div>

                      <div className="mt-3 flex-1 rounded-md border border-dashed border-border bg-surface-subtle/60 p-2">
                        <PlotlyChart
                          data={card.traces}
                          heightPx={220}
                          layout={{
                            yaxis: { title: { text: card.yAxisTitle } },
                            showlegend: false,
                          }}
                        />
                      </div>
                    </article>
                  ))}
                </div>
              </section>
            </div>
          )}

          {activeNav === 'statlab' && (
            <div className="mx-auto max-w-[1440px] space-y-4">
              <div className="rounded-lg border border-border bg-surface p-6 shadow-card">
                <h2 className="text-sm font-semibold text-ink">
                  Stat Lab Workbench Slot (L-FE-LAB)
                </h2>
                <p className="mt-1 text-xs text-ink-muted">
                  Four statistical studios will mount here with Executive Summary and
                  Statistical Details tabs.
                </p>
                <div className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
                  {STATLAB_MODULES.map((mod) => (
                    <div
                      key={mod}
                      className="rounded-md border border-dashed border-border-strong bg-surface-subtle p-4"
                    >
                      <div className="text-sm font-medium text-ink">{mod}</div>
                      <div className="mt-1 text-xs text-ink-muted">Placeholder slot</div>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          )}

          {activeNav === 'data' && (
            <div className="mx-auto max-w-[1440px] space-y-4">
              <div className="rounded-lg border border-border bg-surface p-6 shadow-card">
                <h2 className="text-sm font-semibold text-ink">
                  Dataset Manager &amp; BYO CSV Slot (L-CSV)
                </h2>
                <p className="mt-1 text-xs text-ink-muted">
                  Built-in NovaCart star schema and drag-and-drop CSV profiler will mount here.
                </p>
                <div className="mt-4 grid grid-cols-1 gap-grid-gap md:grid-cols-2">
                  <div className="rounded-md border border-border bg-surface-subtle p-4">
                    <div className="flex items-center justify-between">
                      <span className="text-sm font-medium text-ink">
                        NovaCart E-Commerce (Built-in)
                      </span>
                      <span className="rounded-sm bg-signal-subtle px-2 py-0.5 text-xs font-medium text-signal">
                        Flagship
                      </span>
                    </div>
                    <p className="mt-1 text-xs text-ink-muted">
                      ~60,000 sessions · ~7,500 orders · 5 planted statistical traps
                    </p>
                  </div>
                  <div className="rounded-md border border-dashed border-border-strong bg-surface-subtle p-4">
                    <div className="text-sm font-medium text-ink">BYO CSV Upload Slot</div>
                    <p className="mt-1 text-xs text-ink-muted">
                      Drop CSV ≤ 50 MB for automatic DuckDB profiling &amp; Stat Lab unlock
                    </p>
                  </div>
                </div>
              </div>
            </div>
          )}
        </main>
      </div>
    </div>
  );
}
