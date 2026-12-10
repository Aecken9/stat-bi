import { useEffect, useMemo, useState, type ReactNode } from 'react';
import type { Annotation, Data, Layout, PlotMouseEvent, PlotSelectionEvent } from 'plotly.js';
import { isUsingMocks, post } from '../api/client';
import { describeError } from '../api/errors';
import type { components } from '../api/types';
import { PlotlyChart } from '../charts/PlotlyChart';
import { LoadingBlock } from './LoadingBlock';
import {
  buildAovLensChart,
  buildCampaignsLensChart,
  buildChannelLensChart,
  computeAovQuarterSummaries,
  effectiveCampaignMode as resolveCampaignMode,
  type AovSegment,
  type CampaignLensMode,
} from '../charts/lensBuilders';
import {
  buildSmallMultipleChart,
  buildTraditionalTrendMetricChart,
  buildTrendLensMetricChart,
  extractBrushedDateRange,
  getTrendMetricConfig,
  pointMetricValue,
  TREND_METRIC_OPTIONS,
  type SplitBy,
  type TrendMetric,
} from '../charts/trendBuilders';
import { ChannelEconomicsCard } from './ChannelEconomicsCard';
import { CardVerdictPill, CardWindow } from './lens/CardFields';
import { EmptyPanel, ErrorPanel } from './PanelMessage';
import { RevenueBridgeCard } from './RevenueBridgeCard';
import { Term, type EvidenceLevel } from './explain';
import type { Coverage, Notice } from '../state/coverage';
import { countActiveFilters, useDashboardStore } from '../state/lens';
import { theme } from '../theme';
import {
  AovLensBanner,
  arrayMax,
  BlindspotPanel,
  CampaignsLensBanner,
  ChannelLensBanner,
  parseAovData,
  parseAovOverlay,
  parseCampaignsData,
  parseCampaignsOverlay,
  parseChannelData,
  parseChannelOverlay,
  parseTrendData,
  parseTrendOverlay,
  TrendLensBanner,
  type AovChartData,
  type CampaignsChartData,
  type ChannelChartData,
} from './lens';

type ChartRequest = components['schemas']['ChartRequest'];
type ChartResponse = components['schemas']['ChartResponse'];
// The grid's four cards. The revenue bridge (API.md Wave 5 pin 3) gets its card from L-KPI.
export type ChartId = Exclude<ChartResponse['chart_id'], 'revenue_bridge'>;
type Blindspot = components['schemas']['Blindspot'];
type SqlTraceEntry = components['schemas']['SqlTraceEntry'];
type StatLabPreset = components['schemas']['StatLabPreset'];

export interface ChartSlotState {
  data: ChartResponse | null;
  loading: boolean;
  error: string | null;
  /** Set when there is nothing to show and nothing went wrong. */
  notice: Notice | null;
}

export interface DashboardGridProps {
  charts: Record<ChartId, ChartSlotState>;
  /** Whether the date range can answer Channel Economics under the active comparison mode. */
  economicsCoverage?: Coverage;
  blindspots?: Blindspot[];
  onInspectSql: (title: string, traces: SqlTraceEntry[]) => void;
  onInvestigate?: (preset: StatLabPreset) => void;
  onRetry?: () => void;
  /** Optional override to replace the per-card blindspot badge UI. */
  renderBlindspotSlot?: (chartId: ChartId, items: Blindspot[]) => ReactNode;
  /** Optional override to replace or augment the per-card lens overlay slot. */
  renderLensOverlay?: (chartId: ChartId, response: ChartResponse) => ReactNode;
}

function fmtOptInt(val: number | null): string {
  return val !== null ? Math.round(val).toLocaleString() : 'n/a';
}

function fmtOptUsd(val: number | null): string {
  return val !== null ? `$${Math.round(val).toLocaleString()}` : 'n/a';
}

function fmtOptUsd2(val: number | null): string {
  return val !== null ? `$${val.toFixed(2)}` : 'n/a';
}

/* -------------------------------------------------------------------------- */
/* Traditional BI chart builders (unchanged in Traditional BI mode)           */
/* -------------------------------------------------------------------------- */

function buildTraditionalChannelChart(data: ChannelChartData): {
  traces: Data[];
  layout: Partial<Layout>;
  overallNote: string | null;
  periodLabel: string;
} {
  const rows = data.rows;
  const periodLabels = data.periods;
  const firstPeriod = periodLabels[0] ?? 'Prior period';
  const secondPeriod = periodLabels[1] ?? 'Current period';
  const periodLabel =
    periodLabels.length >= 2
      ? `${firstPeriod} vs ${secondPeriod}`
      : '';

  const categories = rows.map((r) => r.channel);
  const firstRates = rows.map((r) => r.q2.conversion_pct);
  const secondRates = rows.map((r) => r.q3.conversion_pct);
  const firstMeta = rows.map((r) => [
    fmtOptInt(r.q2.orders),
    fmtOptInt(r.q2.sessions),
    fmtOptUsd(r.q2.spend),
  ]);
  const secondMeta = rows.map((r) => [
    fmtOptInt(r.q3.orders),
    fmtOptInt(r.q3.sessions),
    fmtOptUsd(r.q3.spend),
  ]);

  let overallNote: string | null = null;
  if (data.overall) {
    categories.push('Overall');
    firstRates.push(data.overall.q2.conversion_pct);
    secondRates.push(data.overall.q3.conversion_pct);
    firstMeta.push([
      fmtOptInt(data.overall.q2.orders),
      fmtOptInt(data.overall.q2.sessions),
      fmtOptUsd(data.overall.q2.spend),
    ]);
    secondMeta.push([
      fmtOptInt(data.overall.q3.orders),
      fmtOptInt(data.overall.q3.sessions),
      fmtOptUsd(data.overall.q3.spend),
    ]);
    const diffPp =
      data.overall.q3.conversion_pct - data.overall.q2.conversion_pct;
    overallNote = `Overall ${data.overall.q2.conversion_pct.toFixed(2)}% → ${data.overall.q3.conversion_pct.toFixed(2)}% (${diffPp >= 0 ? '+' : ''}${diffPp.toFixed(2)} pp)`;
  }

  const traces: Data[] = [
    {
      type: 'bar',
      name: firstPeriod,
      x: categories,
      y: firstRates,
      customdata: firstMeta,
      marker: { color: theme.colors.chartPalette[4] },
      hovertemplate: `<b>%{x} (${firstPeriod})</b><br>Conversion: %{y:.2f}%<br>Orders / Sessions: %{customdata[0]} / %{customdata[1]}<br>Spend: %{customdata[2]}<extra></extra>`,
    },
    {
      type: 'bar',
      name: secondPeriod,
      x: categories,
      y: secondRates,
      customdata: secondMeta,
      marker: { color: theme.colors.chartPalette[0] },
      hovertemplate: `<b>%{x} (${secondPeriod})</b><br>Conversion: %{y:.2f}%<br>Orders / Sessions: %{customdata[0]} / %{customdata[1]}<br>Spend: %{customdata[2]}<extra></extra>`,
    },
  ];

  const layout: Partial<Layout> = {
    barmode: 'group',
    yaxis: {
      title: { text: 'Conversion (%)' },
      ticksuffix: '%',
      rangemode: 'tozero',
    },
    xaxis: {
      tickangle: -18,
    },
    margin: { l: 50, r: 16, t: 28, b: 56, pad: 4 },
    showlegend: true,
  };

  return { traces, layout, overallNote, periodLabel };
}

function buildTraditionalCampaignsChart(
  data: CampaignsChartData,
  showAll: boolean,
): {
  traces: Data[];
  layout: Partial<Layout>;
  totalCount: number;
} {
  const sorted = [...data.rows].sort(
    (a, b) => (b.conversion_pct ?? -1) - (a.conversion_pct ?? -1),
  );
  const visible = showAll ? sorted : sorted.slice(0, 10);

  const names = visible.map((r) => r.campaign_name);
  const rates = visible.map((r) => r.conversion_pct);
  const customdata = visible.map((r) => [
    r.channel,
    fmtOptInt(r.orders),
    r.sessions.toLocaleString(),
    fmtOptUsd(r.spend),
    fmtOptUsd(r.revenue),
    r.roi !== null
      ? `${r.roi >= 0 ? '+' : ''}${(r.roi * 100).toFixed(1)}%`
      : 'n/a',
  ]);

  const traces: Data[] = [
    {
      type: 'bar',
      orientation: 'h',
      name: 'Conversion Rate',
      y: names,
      x: rates,
      customdata,
      text: visible.map((r) =>
        r.conversion_pct === null ? '' : `${r.conversion_pct.toFixed(1)}%`,
      ),
      textposition: 'outside',
      textfont: {
        family: theme.typography.fontSans,
        size: 10,
        color: theme.colors.textSecondary,
      },
      cliponaxis: false,
      marker: { color: theme.colors.chartPalette[1] },
      hovertemplate:
        '<b>%{y}</b> (%{customdata[0]})<br>Conversion: %{x:.2f}%<br>Orders / Sessions: %{customdata[1]} / %{customdata[2]}<br>Spend: %{customdata[3]} · ROI: %{customdata[5]}<extra></extra>',
    },
  ];

  const maxRate = arrayMax(
    rates.filter((r): r is number => r !== null),
    30,
  );

  // A campaign that spent without a session has no bar: say so, with its spend, not 0%.
  // Annotations, not a trace, so the chart's data table never lists a zero for it.
  const idleNotes: Partial<Annotation>[] = visible
    .filter((r) => r.conversion_pct === null)
    .map((r) => ({
      x: 0,
      y: r.campaign_name,
      xref: 'x',
      yref: 'y',
      xanchor: 'left',
      showarrow: false,
      text: `n/a (no sessions) · spend ${fmtOptUsd(r.spend)}`,
      font: {
        family: theme.typography.fontSans,
        size: 10,
        color: theme.colors.textSecondary,
      },
    }));

  const layout: Partial<Layout> = {
    xaxis: {
      title: { text: 'Conversion (%)' },
      ticksuffix: '%',
      range: [0, Math.ceil(maxRate * 1.18)],
      showgrid: true,
      griddash: 'dot',
    },
    yaxis: {
      autorange: 'reversed',
      showgrid: false,
    },
    margin: { l: 132, r: 40, t: 12, b: 38, pad: 4 },
    showlegend: false,
    annotations: idleNotes,
  };

  return { traces, layout, totalCount: sorted.length };
}

function buildTraditionalAovChart(
  data: AovChartData,
  view: 'quarters' | 'promo',
): {
  traces: Data[];
  layout: Partial<Layout>;
  summaryNote: string | null;
  subtitle: string;
} {
  if (view === 'promo') {
    const promo = data.promo;
    const groups = promo.map((p) => p.group);
    const ltv = promo.map((p) => p.mean_ltv);
    const customdata = promo.map((p) => [
      fmtOptInt(p.customers),
      fmtOptInt(p.orders),
      fmtOptUsd2(p.mean_net_margin),
    ]);

    const traces: Data[] = [
      {
        type: 'bar',
        name: 'Mean Customer LTV',
        x: groups,
        y: ltv,
        customdata,
        width: 0.45,
        text: ltv.map((v) => `$${v.toFixed(0)}`),
        textposition: 'outside',
        cliponaxis: false,
        marker: { color: theme.colors.chartPalette[2] },
        hovertemplate:
          '<b>%{x}</b><br>Mean LTV: $%{y:,.2f}<br>Mean Net Margin / Order: %{customdata[2]}<br>Customers: %{customdata[0]} · Orders: %{customdata[1]}<extra></extra>',
      },
    ];

    const maxVal = ltv.length > 0 ? arrayMax(ltv, 550) : 550;
    const marginRows = promo.filter(
      (row): row is typeof row & { mean_net_margin: number } =>
        row.mean_net_margin !== null,
    );
    const summaryNote =
      marginRows.length > 0
        ? `Net margin per order: ${marginRows
            .map((row) => `${row.group} $${row.mean_net_margin.toFixed(2)}`)
            .join(' vs. ')}`
        : null;

    return {
      traces,
      layout: {
        yaxis: {
          title: { text: 'Mean LTV ($)' },
          tickprefix: '$',
          range: [0, Math.ceil(maxVal * 1.18)],
        },
        margin: { l: 54, r: 18, t: 24, b: 36, pad: 4 },
        showlegend: false,
      },
      summaryNote,
      subtitle: 'Bars: lifetime revenue per customer (LTV), by promo segment',
    };
  }

  const quarters = data.quarters;
  const periods = quarters.map((q) => q.period);
  const means = quarters.map((q) => q.mean_order_value);
  const customdata = quarters.map((q) => [
    fmtOptInt(q.orders),
    fmtOptUsd(q.revenue),
  ]);

  let summaryNote: string | null = null;
  if (quarters.length >= 2) {
    const first = quarters[0];
    const last = quarters[quarters.length - 1];
    if (first.mean_order_value > 0) {
      const pctChange =
        ((last.mean_order_value - first.mean_order_value) /
          first.mean_order_value) *
        100;
      summaryNote = `Mean AOV ${pctChange >= 0 ? '+' : ''}${pctChange.toFixed(1)}%`;
    }
  }

  const subtitle =
    periods.length >= 2
      ? `Mean order value (${periods[0]} vs ${periods[periods.length - 1]})`
      : 'Quarterly mean order value';

  const maxMean = means.length > 0 ? arrayMax(means, 160) : 160;

  const traces: Data[] = [
    {
      type: 'bar',
      name: 'Mean Order Value',
      x: periods,
      y: means,
      customdata,
      width: 0.45,
      text: means.map((v) => `$${v.toFixed(2)}`),
      textposition: 'outside',
      cliponaxis: false,
      marker: { color: theme.colors.chartPalette[0] },
      hovertemplate:
        '<b>%{x}</b><br>Mean AOV: $%{y:,.2f}<br>Orders: %{customdata[0]}<br>Revenue: %{customdata[1]}<extra></extra>',
    },
  ];

  return {
    traces,
    layout: {
      yaxis: {
        title: { text: 'Mean AOV ($)' },
        tickprefix: '$',
        range: [0, Math.ceil(maxMean * 1.18)],
      },
      margin: { l: 54, r: 18, t: 24, b: 36, pad: 4 },
      showlegend: false,
    },
    summaryNote,
    subtitle,
  };
}

/* -------------------------------------------------------------------------- */
/* Lens overlay loading skeleton (prevents layout jump when toggling to Lens) */
/* -------------------------------------------------------------------------- */

const LENS_SKELETON_HEIGHT: Record<ChartId, string> = {
  trend: 'h-[66px]',
  channel: 'h-[144px]',
  campaigns: 'h-[82px]',
  aov: 'h-[118px]',
};

function LensOverlaySkeleton({ chartId }: { chartId: ChartId }) {
  return (
    <div
      data-lens-skeleton={chartId}
      role="status"
      aria-label="Loading Statistical Lens overlay"
      className={`flex ${LENS_SKELETON_HEIGHT[chartId]} animate-pulse flex-col justify-center gap-2 rounded-md border border-border bg-surface-subtle px-3 py-2.5`}
    >
      <div className="flex items-center justify-between gap-2">
        <div className="h-3.5 w-36 rounded bg-surface-muted" />
        <div className="h-3.5 w-28 rounded bg-surface-muted" />
      </div>
      <div className="h-3 w-3/4 rounded bg-surface-muted" />
    </div>
  );
}

/* -------------------------------------------------------------------------- */
/* Card Shell                                                                 */
/* -------------------------------------------------------------------------- */

interface CardShellProps {
  chartId: ChartId;
  title: string;
  subtitle: ReactNode;
  summaryNote?: string | null;
  headerControls?: ReactNode;
  lensBanner?: ReactNode;
  hasLensOverlay: boolean;
  slot: ChartSlotState;
  blindspots: Blindspot[];
  isStatistical: boolean;
  chartHeightPx: number;
  onInspectSql: (title: string, traces: SqlTraceEntry[]) => void;
  onInvestigate?: (preset: StatLabPreset) => void;
  onRetry?: () => void;
  renderBlindspotSlot?: (chartId: ChartId, items: Blindspot[]) => ReactNode;
  renderLensOverlay?: (chartId: ChartId, response: ChartResponse) => ReactNode;
  /** The response holds no rows to draw. */
  isEmpty: boolean;
  /** Stands in the callout row for a callout the card's controls have set aside. */
  setAsideNote?: string | null;
  /** What the card's verdict judges, for its detail text (e.g. "Blended conversion"). */
  verdictSubject?: string;
  /** Optional evidence-level override when a sub-view uses a different method (e.g. Promo OLS). */
  evidenceLevelOverride?: EvidenceLevel | null;
  /** Optional extra CSS class on the card container (e.g. `xl:col-span-2`). */
  className?: string;
  children: ReactNode;
}

const NO_ROWS: Notice = {
  title: 'No records match these filters',
  detail: 'Widen the date range or clear a filter in the header.',
};

function ChartCardShell({
  chartId,
  title,
  subtitle,
  summaryNote,
  headerControls,
  lensBanner,
  hasLensOverlay,
  slot,
  blindspots,
  isStatistical,
  chartHeightPx,
  onInspectSql,
  onInvestigate,
  onRetry,
  renderBlindspotSlot,
  renderLensOverlay,
  isEmpty,
  setAsideNote,
  verdictSubject,
  evidenceLevelOverride,
  className = '',
  children,
}: CardShellProps) {
  const resetFilters = useDashboardStore((s) => s.resetFilters);
  const hasFilters = useDashboardStore((s) => countActiveFilters(s.filters) > 0);
  const response = slot.data;
  const empty = slot.notice ?? (!slot.loading && response && isEmpty ? NO_ROWS : null);
  const sql = response?.sql ?? [];
  const isRefetching = slot.loading && response !== null;
  const awaitingLensOverlay = isStatistical && slot.loading && !hasLensOverlay;
  const sqlDisabled = slot.loading || Boolean(slot.error) || sql.length === 0;
  // One verdict or insight pill per card; the rest behind "n more findings" (D15).
  const verdict = isStatistical && !slot.error && !empty ? (response?.verdict ?? null) : null;

  const overlayContent =
    isStatistical && !slot.error && !empty
      ? awaitingLensOverlay
        ? <LensOverlaySkeleton chartId={chartId} />
        : response
          ? renderLensOverlay
            ? renderLensOverlay(chartId, response)
            : lensBanner
          : null
      : null;

  return (
    <article
      data-chart-card={chartId}
      aria-busy={slot.loading}
      className={`flex flex-col rounded-lg border bg-surface p-card shadow-card transition-colors ${
        isStatistical && blindspots.length > 0
          ? 'border-accent/30'
          : 'border-border'
      } ${className}`}
    >
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="text-sm font-semibold text-ink">{title}</h3>
            {summaryNote && !slot.error && !empty && response && (
              <span className="tabular-nums rounded-sm bg-surface-muted px-2 py-0.5 text-[13px] font-medium text-ink-secondary">
                {summaryNote}
              </span>
            )}
            {isRefetching && (
              <span className="rounded-sm bg-accent-subtle px-2 py-0.5 text-[13px] font-medium text-accent-ink">
                Updating…
              </span>
            )}
          </div>
          <p className="mt-0.5 text-[13px] text-ink-muted">{subtitle}</p>
          {!slot.error && !empty && (
            <CardWindow
              chartId={chartId}
              window={response?.comparison_window}
              evidenceLevel={evidenceLevelOverride ?? response?.evidence_level}
              isStatistical={isStatistical}
            />
          )}
        </div>

        <div className="flex shrink-0 items-center gap-2">
          {headerControls}
          <button
            type="button"
            disabled={sqlDisabled}
            onClick={() => onInspectSql(title, sql)}
            className="inline-flex items-center gap-1 rounded-sm border border-border bg-surface-subtle px-2.5 py-1 text-xs font-medium text-ink-secondary transition-colors hover:border-border-strong hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:cursor-not-allowed disabled:opacity-50"
          >
            <svg
              className="h-3.5 w-3.5 text-ink-muted"
              viewBox="0 0 16 16"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.6"
              aria-hidden="true"
            >
              <path
                d="M5.5 4.5L2 8l3.5 3.5M10.5 4.5L14 8l-3.5 3.5"
                strokeLinecap="round"
                strokeLinejoin="round"
              />
            </svg>
            View SQL
          </button>
        </div>
      </div>

      {/* Blindspot Badge Slot */}
      <div data-slot="blindspot-badge" data-chart-id={chartId} aria-live="polite">
        {isStatistical &&
          (blindspots.length > 0 || verdict) &&
          (renderBlindspotSlot && blindspots.length > 0 ? (
            renderBlindspotSlot(chartId, blindspots)
          ) : (
            <BlindspotPanel
              items={blindspots}
              isStatistical={isStatistical}
              variant="pills"
              onInvestigate={onInvestigate}
              maxVisible={verdict ? 0 : 1}
              leading={verdict ? <CardVerdictPill verdict={verdict} subject={verdictSubject} /> : undefined}
            />
          ))}
        {isStatistical && setAsideNote && (
          <p
            data-testid={`callout-set-aside-${chartId}`}
            className="mt-2.5 inline-flex max-w-full items-center gap-1.5 rounded-full border border-dashed border-border-strong bg-surface-subtle px-2.5 py-0.5 text-[13px] text-ink-secondary"
          >
            <span aria-hidden="true" className="text-[13px]">
              ○
            </span>
            {setAsideNote}
          </p>
        )}
      </div>

      {/* Statistical Lens Overlay Controls & Readout (or loading skeleton) */}
      {overlayContent && (
        <div data-slot="lens-overlay" data-chart-id={chartId} className="mt-3">
          {overlayContent}
        </div>
      )}

      <div className="mt-3 flex-1">
        {slot.error ? (
          <ErrorPanel
            title={`Unable to load ${title}`}
            message={slot.error}
            heightPx={chartHeightPx}
            onRetry={onRetry}
          />
        ) : empty ? (
          <EmptyPanel
            notice={empty}
            heightPx={chartHeightPx}
            actionLabel="Reset filters"
            onAction={hasFilters ? resetFilters : undefined}
          />
        ) : (slot.loading && !response) || awaitingLensOverlay ? (
          <LoadingBlock heightPx={chartHeightPx}>
            {awaitingLensOverlay
              ? 'Loading Statistical Lens view…'
              : 'Loading chart data…'}
          </LoadingBlock>
        ) : (
          <div aria-busy={isRefetching} className={isRefetching ? 'cursor-progress' : ''}>
            {children}
          </div>
        )}
      </div>
    </article>
  );
}

/* -------------------------------------------------------------------------- */
/* Dashboard Grid                                                             */
/* -------------------------------------------------------------------------- */

export function DashboardGrid({
  charts,
  economicsCoverage,
  blindspots = [],
  onInspectSql,
  onInvestigate,
  onRetry,
  renderBlindspotSlot,
  renderLensOverlay,
}: DashboardGridProps) {
  const lens = useDashboardStore((s) => s.lens);
  const dashboardFilters = useDashboardStore((s) => s.returnFilters ?? s.filters);
  const comparisonMode = useDashboardStore((s) => s.comparisonMode);
  const comparisonWindow = useDashboardStore((s) => s.comparisonWindow);
  const toggleChartFilter = useDashboardStore((s) => s.toggleChartFilter);
  const brushDateRange = useDashboardStore((s) => s.brushDateRange);
  const isStatistical = lens === 'statistical';

  // Trend metric picker & small-multiples split state (L-VIZ)
  const [trendMetric, setTrendMetric] = useState<TrendMetric>('conversion_pct');
  const [trendSplitBy, setTrendSplitBy] = useState<SplitBy>(null);
  const [trendOptRetry, setTrendOptRetry] = useState(0);
  const [trendOptSlot, setTrendOptSlot] = useState<{
    key: string;
    data: ChartResponse | null;
    loading: boolean;
    error: string | null;
  } | null>(null);

  const [showAllCampaigns, setShowAllCampaigns] = useState(false);
  // The funnel plot is the campaigns card's default Lens view (stats-audit D10).
  const [campaignLensMode, setCampaignLensMode] =
    useState<CampaignLensMode>('funnel');
  const [aovView, setAovView] = useState<'quarters' | 'promo'>('quarters');
  const [aovSegment, setAovSegment] = useState<AovSegment>('all');
  const [aovSegmentRetry, setAovSegmentRetry] = useState(0);
  const [aovSegmentSlot, setAovSegmentSlot] = useState<{
    key: string;
    data: ChartResponse | null;
    loading: boolean;
    error: string | null;
  } | null>(null);

  // Reset lens-specific view state whenever returning to Traditional BI so no stale
  // overlays or toggles carry over across lens flips.
  useEffect(() => {
    if (!isStatistical) {
      setCampaignLensMode('funnel');
      setAovSegment('all');
    }
  }, [isStatistical]);

  // Fetch custom Trend options whenever metric !== conversion_pct or split_by is active.
  const trendOptKey = useMemo(
    () =>
      trendMetric !== 'conversion_pct' || trendSplitBy !== null
        ? JSON.stringify({
            filters: dashboardFilters,
            lens,
            metric: trendMetric,
            split_by: trendSplitBy,
            retry: trendOptRetry,
          })
        : null,
    [trendMetric, trendSplitBy, dashboardFilters, lens, trendOptRetry],
  );

  useEffect(() => {
    if (!trendOptKey || isUsingMocks()) {
      setTrendOptSlot(null);
      return;
    }
    const controller = new AbortController();
    setTrendOptSlot((prev) => ({
      key: trendOptKey,
      data: prev?.data ?? null,
      loading: true,
      error: null,
    }));

    post<ChartResponse, ChartRequest>(
      '/api/dashboard/chart/trend',
      {
        filters: dashboardFilters,
        lens,
        options: {
          metric: trendMetric,
          ...(trendSplitBy ? { split_by: trendSplitBy } : {}),
        },
      },
      { signal: controller.signal },
    )
      .then((res) => {
        setTrendOptSlot({
          key: trendOptKey,
          data: res,
          loading: false,
          error: null,
        });
      })
      .catch((err: unknown) => {
        if (err instanceof DOMException && err.name === 'AbortError') return;
        setTrendOptSlot({
          key: trendOptKey,
          data: null,
          loading: false,
          error: describeError(err),
        });
      });

    return () => controller.abort();
  }, [trendOptKey, dashboardFilters, lens, trendMetric, trendSplitBy]);

  const aovSegmentKey = useMemo(
    () =>
      isStatistical && aovSegment !== 'all'
        ? JSON.stringify({
            filters: dashboardFilters,
            lens,
            segment: aovSegment,
            comparisonMode,
            comparisonWindow,
            retry: aovSegmentRetry,
          })
        : null,
    [
      isStatistical,
      aovSegment,
      dashboardFilters,
      lens,
      comparisonMode,
      comparisonWindow,
      aovSegmentRetry,
    ],
  );

  // Fetch segment-filtered Order value chart from the API so SQL Inspector and
  // distributions reflect the selected segment (Retail / Wholesale).
  useEffect(() => {
    if (!aovSegmentKey || isUsingMocks()) {
      setAovSegmentSlot(null);
      return;
    }
    const controller = new AbortController();
    setAovSegmentSlot((prev) => ({
      key: aovSegmentKey,
      data: prev?.data ?? null,
      loading: true,
      error: null,
    }));

    post<ChartResponse, ChartRequest>(
      '/api/dashboard/chart/aov',
      {
        filters: dashboardFilters,
        lens,
        options: {
          segment: aovSegment,
          ...(comparisonMode ? { comparison_mode: comparisonMode } : {}),
          ...(comparisonMode === 'custom' && comparisonWindow
            ? { comparison_window: comparisonWindow }
            : {}),
        },
      },
      { signal: controller.signal },
    )
      .then((res) => {
        setAovSegmentSlot({
          key: aovSegmentKey,
          data: res,
          loading: false,
          error: null,
        });
      })
      .catch((err: unknown) => {
        if (err instanceof DOMException && err.name === 'AbortError') return;
        setAovSegmentSlot({
          key: aovSegmentKey,
          data: null,
          loading: false,
          error: describeError(err),
        });
      });

    return () => controller.abort();
  }, [
    aovSegmentKey,
    dashboardFilters,
    lens,
    aovSegment,
    comparisonMode,
    comparisonWindow,
  ]);

  const trendSlot = charts.trend;
  const activeTrendSlot: ChartSlotState = useMemo(() => {
    if (!trendOptKey || isUsingMocks()) return trendSlot;
    if (trendOptSlot && trendOptSlot.key === trendOptKey) {
      return {
        data: trendOptSlot.data ?? trendSlot.data,
        loading: trendOptSlot.loading,
        error: trendOptSlot.error,
        notice: trendSlot.notice,
      };
    }
    return {
      data: trendSlot.data,
      loading: true,
      error: null,
      notice: trendSlot.notice,
    };
  }, [trendOptKey, trendOptSlot, trendSlot]);
  const channelSlot = charts.channel;
  const campaignsSlot = charts.campaigns;
  const aovSlot = charts.aov;
  const activeAovSlot: ChartSlotState = useMemo(() => {
    if (!aovSegmentKey || isUsingMocks()) return aovSlot;
    if (aovSegmentSlot && aovSegmentSlot.key === aovSegmentKey) {
      return {
        data: aovSegmentSlot.data ?? aovSlot.data,
        loading: aovSegmentSlot.loading,
        error: aovSegmentSlot.error,
        notice: aovSlot.notice,
      };
    }
    return {
      data: aovSlot.data,
      loading: true,
      error: null,
      notice: aovSlot.notice,
    };
  }, [aovSegmentKey, aovSegmentSlot, aovSlot]);

  const blindspotsByTarget = useMemo(
    () => ({
      trend: blindspots.filter((b) => b.target === 'trend'),
      channel: blindspots.filter((b) => b.target === 'channel'),
      campaigns: blindspots.filter((b) => b.target === 'campaigns'),
      aov: blindspots.filter((b) => b.target === 'aov'),
    }),
    [blindspots],
  );

  // Memoized defensive parsing of open ChartData and LensOverlay shapes
  const trendData = useMemo(
    () => parseTrendData(activeTrendSlot.data?.data),
    [activeTrendSlot.data?.data],
  );
  const trendOverlay = useMemo(
    () =>
      isStatistical ? parseTrendOverlay(activeTrendSlot.data?.lens_overlay) : null,
    [isStatistical, activeTrendSlot.data?.lens_overlay],
  );
  const trendMetricCfg = getTrendMetricConfig(trendMetric);

  const channelData = useMemo(
    () => parseChannelData(channelSlot.data?.data),
    [channelSlot.data?.data],
  );
  const channelOverlay = useMemo(
    () =>
      isStatistical
        ? parseChannelOverlay(channelSlot.data?.lens_overlay)
        : null,
    [isStatistical, channelSlot.data?.lens_overlay],
  );

  const campaignsData = useMemo(
    () => parseCampaignsData(campaignsSlot.data?.data),
    [campaignsSlot.data?.data],
  );
  const campaignsOverlay = useMemo(
    () =>
      isStatistical
        ? parseCampaignsOverlay(campaignsSlot.data?.lens_overlay)
        : null,
    [isStatistical, campaignsSlot.data?.lens_overlay],
  );

  const aovData = useMemo(
    () => parseAovData(activeAovSlot.data?.data),
    [activeAovSlot.data?.data],
  );
  const aovOverlay = useMemo(
    () =>
      isStatistical ? parseAovOverlay(activeAovSlot.data?.lens_overlay) : null,
    [isStatistical, activeAovSlot.data?.lens_overlay],
  );
  const aovBaselineMeans = useMemo(() => {
    const baseData = parseAovData(aovSlot.data?.data);
    const map: Record<string, number> = {};
    for (const q of baseData.quarters) {
      map[q.period] = q.mean_order_value;
    }
    return map;
  }, [aovSlot.data?.data]);

  // Single memoized sort/summary pass for AOV distributions shared by plot & banner
  const aovQuarterSummaries = useMemo(
    () =>
      computeAovQuarterSummaries(
        aovOverlay,
        aovSegment,
        activeAovSlot.data?.lens_overlay,
      ),
    [aovOverlay, aovSegment, activeAovSlot.data?.lens_overlay],
  );

  // 1. Trend plot (memoized)
  const trendPlot = useMemo(
    () =>
      isStatistical && trendOverlay
        ? buildTrendLensMetricChart(trendData, trendOverlay, trendMetric)
        : buildTraditionalTrendMetricChart(trendData, trendMetric),
    [isStatistical, trendData, trendOverlay, trendMetric],
  );

  // Shared y-range across small multiples so facets are visually comparable.
  const smallMultiplesRange = useMemo<[number, number] | undefined>(() => {
    if (trendData.small_multiples.length === 0) return undefined;
    const allVals = trendData.small_multiples
      .flatMap((m) => m.points.map((p) => pointMetricValue(p, trendMetric)))
      .filter(Number.isFinite);
    if (allVals.length === 0) return undefined;
    const minVal = Math.min(...allVals);
    const maxVal = Math.max(...allVals);
    const pad = Math.max((maxVal - minVal) * 0.12, maxVal * 0.05 || 1);
    const lo = trendMetric === 'net_margin' ? minVal - pad : Math.max(0, minVal - pad);
    return [lo, maxVal + pad];
  }, [trendData.small_multiples, trendMetric]);

  const handleTrendSelected = (event: Readonly<PlotSelectionEvent>) => {
    const periods = trendData.points.map((p) => p.period);
    const brushed = extractBrushedDateRange(event, periods);
    if (brushed) {
      brushDateRange(brushed.dateFrom, brushed.dateTo);
    }
  };

  const validChannelNames = useMemo(
    () => new Set(channelData.rows.map((r) => r.channel)),
    [channelData.rows],
  );
  const handleChannelClick = (event: Readonly<PlotMouseEvent>) => {
    const pt = event.points?.[0];
    if (!pt) return;
    const candidate =
      typeof pt.x === 'string' && validChannelNames.has(pt.x)
        ? pt.x
        : typeof pt.y === 'string' && validChannelNames.has(pt.y)
          ? pt.y
          : null;
    if (candidate) {
      toggleChartFilter('channels', candidate);
    }
  };

  const campaignChannelByName = useMemo(() => {
    const map = new Map<string, string>();
    for (const row of campaignsData.rows) {
      map.set(row.campaign_name, row.channel);
    }
    return map;
  }, [campaignsData.rows]);
  const handleCampaignClick = (event: Readonly<PlotMouseEvent>) => {
    const pt = event.points?.[0];
    if (!pt) return;
    const cd = pt.customdata as unknown;
    // Traditional bar chart stores channel at customdata[0]; funnel/shrinkage use campaign_name on y/text.
    let channel: string | null = null;
    if (typeof pt.y === 'string' && campaignChannelByName.has(pt.y)) {
      channel = campaignChannelByName.get(pt.y) ?? null;
    } else if (typeof pt.text === 'string' && campaignChannelByName.has(pt.text)) {
      channel = campaignChannelByName.get(pt.text) ?? null;
    } else if (Array.isArray(cd)) {
      for (const item of cd) {
        if (typeof item === 'string' && campaignChannelByName.has(item)) {
          channel = campaignChannelByName.get(item) ?? null;
          break;
        }
        if (typeof item === 'string' && validChannelNames.has(item)) {
          channel = item;
          break;
        }
      }
    }
    if (channel) {
      toggleChartFilter('channels', channel);
    }
  };

  // 2. Channel plot (memoized)
  const channelPlot = useMemo(
    () =>
      isStatistical && channelOverlay
        ? buildChannelLensChart(channelData, channelOverlay)
        : { ...buildTraditionalChannelChart(channelData), isBreakdown: false },
    [isStatistical, channelData, channelOverlay],
  );
  const channelPeriods = channelPlot.periodLabel ? `, ${channelPlot.periodLabel}` : '';

  // 3. Campaigns plot (memoized)
  const campaignsLensActive = isStatistical && campaignsOverlay !== null;
  const campaignsPlot = useMemo(
    () =>
      campaignsLensActive
        ? buildCampaignsLensChart(
            campaignsData,
            campaignsOverlay,
            campaignLensMode,
            showAllCampaigns,
          )
        : {
            ...buildTraditionalCampaignsChart(campaignsData, showAllCampaigns),
            hasFunnel: false,
            hasAdjusted: false,
            hasAdjustedRevenue: false,
          },
    [
      campaignsLensActive,
      campaignsData,
      campaignsOverlay,
      campaignLensMode,
      showAllCampaigns,
    ],
  );
  const effectiveCampaignMode: CampaignLensMode = campaignsLensActive
    ? resolveCampaignMode(
        campaignLensMode,
        campaignsPlot.hasFunnel,
        campaignsPlot.hasAdjusted,
        campaignsPlot.hasAdjustedRevenue,
      )
    : 'shrinkage';

  // 4. AOV plot (memoized)
  const aovTraditionalPlot = useMemo(
    () => buildTraditionalAovChart(aovData, aovView),
    [aovData, aovView],
  );
  const aovLensCandidate = useMemo(
    () =>
      isStatistical && aovOverlay
        ? buildAovLensChart(
            aovData,
            aovOverlay,
            aovView,
            aovSegment,
            aovQuarterSummaries,
          )
        : null,
    [isStatistical, aovData, aovOverlay, aovView, aovSegment, aovQuarterSummaries],
  );
  const aovLensActive = Boolean(
    aovLensCandidate &&
      (aovLensCandidate.hasDistributionOverlay ||
        aovLensCandidate.hasPromoOverlay),
  );
  const aovPlot =
    aovLensActive && aovLensCandidate ? aovLensCandidate : aovTraditionalPlot;

  // With retail separated from wholesale, the card no longer shows the surge the
  // wholesale callout describes.
  const wholesaleSeparated =
    aovLensActive && aovView === 'quarters' && aovSegment === 'retail';
  const aovCallouts = wholesaleSeparated
    ? blindspotsByTarget.aov.filter((b) => b.kind !== 'whale_skew')
    : blindspotsByTarget.aov;
  const calloutSetAside = aovCallouts.length < blindspotsByTarget.aov.length;

  const channelHeightPx = isStatistical
    ? channelPlot.isBreakdown || channelSlot.loading
      ? 340
      : 268
    : 260;
  const trendHeightPx = isStatistical ? 300 : 260;
  const campaignsHeightPx = isStatistical
    ? effectiveCampaignMode === 'funnel'
      ? // Taller than the other views: the card shares a row with the order value card, and a
        // 280 px plot left a blank band under it.
        400
      : showAllCampaigns
        ? 410
        : 280
    : showAllCampaigns
      ? 380
      : 260;
  const aovHeightPx = isStatistical ? 280 : 260;

  return (
    <section aria-label="Dashboard chart grid" className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-[13px] font-semibold uppercase tracking-wider text-ink-muted">
          Analytical Views
        </h2>
        <span className="text-[13px] text-ink-muted">
          {isStatistical ? (
            <>
              Statistical Lens active ·{' '}
              <Term id="confidence_interval">Confidence intervals</Term>,{' '}
              <Term id="eb_shrinkage">small-sample adjusted rates</Term>, expected ranges
              &amp; click/brush cross-filtering
            </>
          ) : (
            'Traditional BI charts · Drag on Trend or click any channel bar to filter'
          )}
        </span>
      </div>

      {/* Revenue bridge (L-KPI, API.md Wave 5 pin 3): sits right under the KPI strip. */}
      <div data-slot="revenue-bridge">
        <RevenueBridgeCard onInspectSql={onInspectSql} onRetry={onRetry} />
      </div>

      <div className="grid grid-cols-1 gap-grid-gap xl:grid-cols-2">
        {/* 1. Performance Trend (full-width row for expected-range band, brush & small multiples) */}
        <ChartCardShell
          chartId="trend"
          className="xl:col-span-2"
          isEmpty={trendData.points.length === 0}
          onRetry={
            trendOptKey
              ? () => {
                  setTrendOptRetry((n) => n + 1);
                  if (trendSlot.error) onRetry?.();
                }
              : onRetry
          }
          title="Monthly Performance Trend"
          subtitle={
            !isStatistical || !trendOverlay ? (
              `${trendMetricCfg.label} by month · Drag horizontally on the chart to filter dates`
            ) : trendData.points.length < 2 ? (
              <>
                {trendMetricCfg.label} with its{' '}
                <Term id="confidence_interval">95% CI</Term>; one period shows no trend
                or <Term id="changepoint">changepoint</Term>
              </>
            ) : (
              <>
                {trendMetricCfg.label} with trailing expected-range band
                {trendMetric === 'conversion_pct' && (
                  <>
                    {' '}
                    and <Term id="confidence_interval">95% CI</Term>
                  </>
                )}{' '}
                · Drag horizontally to brush dates
              </>
            )
          }
          headerControls={
            <div className="flex flex-wrap items-center gap-2">
              <label className="inline-flex items-center gap-1.5 text-xs text-ink-muted">
                <span className="sr-only">Trend metric</span>
                <select
                  aria-label="Trend metric"
                  data-testid="trend-metric-select"
                  value={trendMetric}
                  onChange={(e) => setTrendMetric(e.target.value as TrendMetric)}
                  className="rounded-sm border border-border bg-surface-subtle px-2 py-1 text-xs font-medium text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                >
                  {TREND_METRIC_OPTIONS.map((opt) => (
                    <option key={opt.id} value={opt.id}>
                      {opt.shortLabel}
                    </option>
                  ))}
                </select>
              </label>

              <div
                role="group"
                aria-label="Trend small multiples"
                className="inline-flex rounded-sm border border-border bg-surface-muted p-0.5 text-xs"
              >
                {(
                  [
                    { id: null, label: 'None', testId: 'none' },
                    { id: 'device', label: 'By device', testId: 'device' },
                    { id: 'region', label: 'By region', testId: 'region' },
                  ] as const
                ).map((item) => (
                  <button
                    key={item.testId}
                    type="button"
                    data-testid={`trend-split-${item.testId}`}
                    aria-pressed={trendSplitBy === item.id}
                    onClick={() => setTrendSplitBy(item.id)}
                    className={`rounded-sm px-2 py-0.5 font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent ${
                      trendSplitBy === item.id
                        ? 'bg-surface text-ink shadow-card'
                        : 'text-ink-secondary hover:text-ink'
                    }`}
                  >
                    {item.label}
                  </button>
                ))}
              </div>
            </div>
          }
          lensBanner={<TrendLensBanner overlay={trendOverlay} metric={trendMetric} />}
          hasLensOverlay={trendOverlay !== null}
          slot={activeTrendSlot}
          blindspots={blindspotsByTarget.trend}
          isStatistical={isStatistical}
          chartHeightPx={trendHeightPx}
          onInspectSql={onInspectSql}
          onInvestigate={onInvestigate}
          renderBlindspotSlot={renderBlindspotSlot}
          renderLensOverlay={renderLensOverlay}
        >
          <PlotlyChart
            key={`trend-${trendMetric}-${isStatistical && trendOverlay ? 'stat' : 'trad'}`}
            data={trendPlot.traces}
            layout={trendPlot.layout}
            heightPx={trendHeightPx}
            onSelected={handleTrendSelected}
          />

          {trendSplitBy !== null && trendData.small_multiples.length > 0 && (
            <div
              data-testid="trend-small-multiples"
              className="mt-4 border-t border-border pt-3"
            >
              <div className="mb-2 flex items-center justify-between text-xs text-ink-muted">
                <span className="font-medium text-ink-secondary">
                  {trendMetricCfg.label} by {trendSplitBy} (click a panel to filter)
                </span>
                <span>Shared y-axis scale</span>
              </div>
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
                {trendData.small_multiples.map((facet) => {
                  const filterKey = trendSplitBy === 'device' ? 'devices' : 'regions';
                  const isActive = (dashboardFilters[filterKey] ?? []).includes(facet.group);
                  const latestPt = facet.points[facet.points.length - 1];
                  const mini = buildSmallMultipleChart(
                    facet.group,
                    facet.points,
                    trendMetric,
                    isStatistical,
                    smallMultiplesRange,
                  );
                  return (
                    <div
                      key={facet.group}
                      data-testid={`small-multiple-${facet.group}`}
                      className={`rounded-md border p-2.5 transition-colors ${
                        isActive
                          ? 'border-accent bg-accent-subtle/35'
                          : 'border-border bg-surface-subtle/60 hover:border-border-strong'
                      }`}
                    >
                      <button
                        type="button"
                        data-testid={`small-multiple-filter-${facet.group}`}
                        aria-pressed={isActive}
                        onClick={() => toggleChartFilter(filterKey, facet.group)}
                        className="mb-1 flex w-full items-center justify-between gap-2 text-left text-xs focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                      >
                        <span className="font-semibold capitalize text-ink">
                          {facet.group}
                        </span>
                        {latestPt && (
                          <span className="tabular-nums font-medium text-ink-secondary">
                            {trendMetricCfg.formatValue(
                              pointMetricValue(latestPt, trendMetric),
                            )}
                          </span>
                        )}
                      </button>
                      <PlotlyChart
                        key={`sm-${trendSplitBy}-${facet.group}-${trendMetric}-${isStatistical ? 's' : 't'}`}
                        data={mini.traces}
                        layout={mini.layout}
                        heightPx={135}
                      />
                    </div>
                  );
                })}
              </div>
            </div>
          )}
        </ChartCardShell>

        {/* 2. Channel Funnel & Mix */}
        <ChartCardShell
          chartId="channel"
          isEmpty={channelData.rows.length === 0}
          onRetry={onRetry}
          title="Channel Funnel & Mix"
          subtitle={
            isStatistical && channelOverlay ? (
              <>
                <Term id="kitagawa">Rate vs. mix breakdown</Term> and each channel&apos;s
                change with its <Term id="confidence_interval">95% CI</Term> · Click a channel to filter
              </>
            ) : (
              `Acquisition channel conversion rate${channelPeriods} · Click a channel bar to filter`
            )
          }
          summaryNote={channelPlot.overallNote}
          verdictSubject="Blended conversion"
          lensBanner={
            <ChannelLensBanner data={channelData} overlay={channelOverlay} />
          }
          hasLensOverlay={channelOverlay !== null}
          slot={channelSlot}
          blindspots={blindspotsByTarget.channel}
          isStatistical={isStatistical}
          chartHeightPx={channelHeightPx}
          onInspectSql={onInspectSql}
          onInvestigate={onInvestigate}
          renderBlindspotSlot={renderBlindspotSlot}
          renderLensOverlay={renderLensOverlay}
        >
          <PlotlyChart
            key={
              isStatistical && channelOverlay ? 'channel-stat' : 'channel-trad'
            }
            data={channelPlot.traces}
            layout={channelPlot.layout}
            heightPx={channelHeightPx}
            onClick={handleChannelClick}
          />
        </ChartCardShell>

        {/* 2b. Channel Economics (standalone card next to Channel per L-VIZ Decision #1) */}
        <ChannelEconomicsCard
          coverage={economicsCoverage}
          onInspectSql={onInspectSql}
          onRetry={onRetry}
        />

        {/* 3. Campaign Leaderboard */}
        <ChartCardShell
          chartId="campaigns"
          isEmpty={campaignsData.rows.length === 0}
          onRetry={onRetry}
          title="Campaign Leaderboard"
          subtitle={
            campaignsLensActive ? (
              effectiveCampaignMode === 'funnel' ? (
                <>
                  Raw conversion vs. sessions with{' '}
                  <Term id="funnel_plot">95% &amp; 99.8% control limits</Term>
                </>
              ) : effectiveCampaignMode === 'revenue' ? (
                <>
                  Sorted by <Term id="eb_shrinkage">small-sample adjusted</Term> revenue per
                  session (<Term id="credible_interval">95% credible interval</Term>) with rank
                  ranges; hollow dots are raw
                </>
              ) : campaignsPlot.hasAdjusted ? (
                <>
                  Sorted by <Term id="eb_shrinkage">small-sample adjusted rate</Term>{' '}
                  (<Term id="credible_interval">95% credible interval</Term>) with rank ranges;
                  hollow dots are raw rates
                </>
              ) : (
                <>
                  Raw conversion (<Term id="confidence_interval">95% CI</Term>) vs.{' '}
                  <Term id="eb_shrinkage">small-sample adjusted rate</Term> &amp; rank
                  shift
                </>
              )
            ) : (
              'Attributed conversion rate ranked highest to lowest · Click a campaign to filter its channel'
            )
          }
          headerControls={
            campaignsPlot.totalCount > 10 &&
            effectiveCampaignMode !== 'funnel' ? (
              <div
                role="group"
                aria-label="Campaigns displayed"
                className="inline-flex rounded-sm border border-border bg-surface-muted p-0.5 text-[13px]"
              >
                <button
                  type="button"
                  aria-pressed={!showAllCampaigns}
                  onClick={() => setShowAllCampaigns(false)}
                  className={`rounded-sm px-2 py-0.5 font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent ${
                    !showAllCampaigns
                      ? 'bg-surface text-ink shadow-card'
                      : 'text-ink-secondary hover:text-ink'
                  }`}
                >
                  Top 10
                </button>
                <button
                  type="button"
                  aria-pressed={showAllCampaigns}
                  onClick={() => setShowAllCampaigns(true)}
                  className={`rounded-sm px-2 py-0.5 font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent ${
                    showAllCampaigns
                      ? 'bg-surface text-ink shadow-card'
                      : 'text-ink-secondary hover:text-ink'
                  }`}
                >
                  All {campaignsPlot.totalCount}
                </button>
              </div>
            ) : null
          }
          lensBanner={
            <CampaignsLensBanner
              data={campaignsData}
              overlay={campaignsOverlay}
              mode={effectiveCampaignMode}
              onModeChange={setCampaignLensMode}
            />
          }
          hasLensOverlay={campaignsOverlay !== null}
          slot={campaignsSlot}
          blindspots={blindspotsByTarget.campaigns}
          isStatistical={isStatistical}
          chartHeightPx={campaignsHeightPx}
          onInspectSql={onInspectSql}
          onInvestigate={onInvestigate}
          renderBlindspotSlot={renderBlindspotSlot}
          renderLensOverlay={renderLensOverlay}
        >
          <PlotlyChart
            key={
              campaignsLensActive
                ? `campaigns-stat-${effectiveCampaignMode}`
                : 'campaigns-trad'
            }
            data={campaignsPlot.traces}
            layout={campaignsPlot.layout}
            heightPx={campaignsHeightPx}
            onClick={handleCampaignClick}
          />
        </ChartCardShell>

        {/* 4. Order Value & Promo */}
        <ChartCardShell
          chartId="aov"
          isEmpty={aovSegment === 'all' && aovData.quarters.length === 0}
          onRetry={
            aovSegment !== 'all'
              ? () => {
                  setAovSegmentRetry((n) => n + 1);
                  if (aovSlot.error) onRetry?.();
                }
              : onRetry
          }
          title="Order Value & Promo"
          subtitle={aovPlot.subtitle}
          evidenceLevelOverride={
            isStatistical && aovView === 'promo' && aovLensActive
              ? 'adjusted_association'
              : undefined
          }
          summaryNote={aovPlot.summaryNote}
          headerControls={
            <div
              role="group"
              aria-label="Order value view"
              className="inline-flex rounded-sm border border-border bg-surface-muted p-0.5 text-[13px]"
            >
              <button
                data-testid="aov-view-quarters"
                type="button"
                aria-pressed={aovView === 'quarters'}
                onClick={() => setAovView('quarters')}
                className={`rounded-sm px-2 py-0.5 font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent ${
                  aovView === 'quarters'
                    ? 'bg-surface text-ink shadow-card'
                    : 'text-ink-secondary hover:text-ink'
                }`}
              >
                Quarterly AOV
              </button>
              <button
                type="button"
                aria-pressed={aovView === 'promo'}
                onClick={() => setAovView('promo')}
                className={`rounded-sm px-2 py-0.5 font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent ${
                  aovView === 'promo'
                    ? 'bg-surface text-ink shadow-card'
                    : 'text-ink-secondary hover:text-ink'
                }`}
              >
                Promo LTV
              </button>
            </div>
          }
          lensBanner={
            <AovLensBanner
              data={aovData}
              overlay={aovOverlay}
              view={aovView}
              segment={aovSegment}
              onSegmentChange={setAovSegment}
              summaries={aovQuarterSummaries}
              baselineMeans={aovBaselineMeans}
            />
          }
          hasLensOverlay={aovOverlay !== null}
          slot={activeAovSlot}
          blindspots={aovCallouts}
          setAsideNote={
            calloutSetAside
              ? 'Wholesale callout set aside: viewing retail orders only'
              : null
          }
          isStatistical={isStatistical}
          chartHeightPx={aovHeightPx}
          onInspectSql={onInspectSql}
          onInvestigate={onInvestigate}
          renderBlindspotSlot={renderBlindspotSlot}
          renderLensOverlay={renderLensOverlay}
        >
          {isStatistical &&
          aovView === 'quarters' &&
          aovSegment !== 'all' &&
          aovQuarterSummaries.length === 0 ? (
            <div
              style={{ height: `${aovHeightPx}px` }}
              className="flex flex-col items-center justify-center rounded-md border border-dashed border-border bg-surface-subtle/60 px-4 text-center text-xs text-ink-muted"
            >
              <p className="font-medium text-ink-secondary">
                No {aovSegment} orders match the current filters
              </p>
              <p className="mt-1">
                Switch segment above to compare All or Retail orders.
              </p>
            </div>
          ) : (
            <PlotlyChart
              key={
                aovLensActive
                  ? `aov-stat-${aovView}-${aovSegment}`
                  : `aov-trad-${aovView}`
              }
              data={aovPlot.traces}
              layout={aovPlot.layout}
              heightPx={aovHeightPx}
            />
          )}
        </ChartCardShell>
      </div>
    </section>
  );
}
