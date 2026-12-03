import { useState, type ReactNode } from 'react';
import type { Data, Layout } from 'plotly.js';
import type { components } from '../api/types';
import { PlotlyChart } from '../charts/PlotlyChart';
import { useDashboardStore } from '../state/lens';
import { theme } from '../theme';

type ChartResponse = components['schemas']['ChartResponse'];
export type ChartId = ChartResponse['chart_id'];
type Blindspot = components['schemas']['Blindspot'];
type SqlTraceEntry = components['schemas']['SqlTraceEntry'];
type StatLabPreset = components['schemas']['StatLabPreset'];

export interface ChartSlotState {
  data: ChartResponse | null;
  loading: boolean;
  error: string | null;
}

/* Local view types for untyped v1 ChartData shapes documented in docs/contracts/API.md */
interface TrendPoint {
  period: string;
  sessions: number;
  orders: number;
  conversion_pct: number;
  revenue: number;
  aov: number;
}

interface TrendChartData {
  granularity?: string;
  points?: TrendPoint[];
}

interface ChannelQuarter {
  sessions: number;
  orders: number;
  conversion_pct: number;
  spend: number;
}

interface ChannelRow {
  channel: string;
  q2: ChannelQuarter;
  q3: ChannelQuarter;
}

interface ChannelChartData {
  periods?: string[];
  rows?: ChannelRow[];
  overall?: {
    q2: ChannelQuarter;
    q3: ChannelQuarter;
  };
}

interface CampaignRow {
  campaign_id: number;
  campaign_name: string;
  channel: string;
  start_date: string;
  end_date: string;
  sessions: number;
  orders: number;
  conversion_pct: number;
  spend: number;
  revenue: number;
  roi: number;
}

interface CampaignsChartData {
  rows?: CampaignRow[];
}

interface AovQuarterRow {
  period: string;
  orders: number;
  revenue: number;
  mean_order_value: number;
  median_order_value: number;
}

interface AovPromoRow {
  group: string;
  customers: number;
  orders: number;
  mean_ltv: number;
  mean_net_margin: number;
}

interface AovChartData {
  quarters?: AovQuarterRow[];
  promo?: AovPromoRow[];
}

export interface DashboardGridProps {
  charts: Record<ChartId, ChartSlotState>;
  blindspots?: Blindspot[];
  onInspectSql: (title: string, traces: SqlTraceEntry[]) => void;
  onInvestigate?: (preset: StatLabPreset) => void;
  /** Slot for L-FE-LENS to replace or augment the per-card blindspot badge UI. */
  renderBlindspotSlot?: (chartId: ChartId, items: Blindspot[]) => ReactNode;
  /** Slot for L-FE-LENS to mount interactive statistical overlays and controls on each chart card. */
  renderLensOverlay?: (chartId: ChartId, response: ChartResponse) => ReactNode;
}

function severityStyle(severity: Blindspot['severity']): {
  symbol: string;
  srLabel: string;
  badgeClasses: string;
} {
  switch (severity) {
    case 'critical':
      return {
        symbol: '●',
        srLabel: 'Critical',
        badgeClasses: 'border-critical/25 bg-critical-subtle text-critical',
      };
    case 'warn':
      return {
        symbol: '▲',
        srLabel: 'Warning',
        badgeClasses: 'border-warning/25 bg-warning-subtle text-warning',
      };
    case 'info':
    default:
      return {
        symbol: '○',
        srLabel: 'Info',
        badgeClasses: 'border-accent/25 bg-accent-subtle text-accent-ink',
      };
  }
}

function BlindspotSlot({
  chartId,
  items,
  isStatistical,
  onInvestigate,
  renderBlindspotSlot,
}: {
  chartId: ChartId;
  items: Blindspot[];
  isStatistical: boolean;
  onInvestigate?: (preset: StatLabPreset) => void;
  renderBlindspotSlot?: (chartId: ChartId, items: Blindspot[]) => ReactNode;
}) {
  const [expandedId, setExpandedId] = useState<string | null>(null);

  return (
    <div data-slot="blindspot-badge" data-chart-id={chartId} aria-live="polite">
      {isStatistical &&
        items.length > 0 &&
        (renderBlindspotSlot ? (
          renderBlindspotSlot(chartId, items)
        ) : (
          <div className="mt-2.5 space-y-2">
            <div className="flex flex-wrap items-center gap-1.5">
              {items.map((bs) => {
                const style = severityStyle(bs.severity);
                const isExpanded = expandedId === bs.id;
                return (
                  <button
                    key={bs.id}
                    type="button"
                    aria-expanded={isExpanded}
                    onClick={() =>
                      setExpandedId((prev) => (prev === bs.id ? null : bs.id))
                    }
                    className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-[11px] font-medium transition-opacity hover:opacity-90 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent ${style.badgeClasses}`}
                  >
                    <span aria-hidden="true" className="text-[9px]">
                      {style.symbol}
                    </span>
                    <span className="sr-only">{style.srLabel}: </span>
                    <span className="truncate">{bs.title}</span>
                  </button>
                );
              })}
            </div>

            {items
              .filter((bs) => bs.id === expandedId)
              .map((bs) => (
                <div
                  key={bs.id}
                  className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-border bg-surface-subtle px-3 py-2 text-xs"
                >
                  <p className="text-ink-secondary">{bs.summary}</p>
                  {onInvestigate && (
                    <button
                      type="button"
                      onClick={() => onInvestigate(bs.investigate)}
                      className="shrink-0 font-medium text-accent-ink underline-offset-2 hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                    >
                      Investigate in Stat Lab →
                    </button>
                  )}
                </div>
              ))}
          </div>
        ))}
    </div>
  );
}

function buildTrendChart(data: TrendChartData): {
  traces: Data[];
  layout: Partial<Layout>;
} {
  const points = data.points ?? [];
  const periods = points.map((p) => p.period);
  const conversion = points.map((p) => p.conversion_pct);
  const sessions = points.map((p) => p.sessions);
  const customdata = points.map((p) => [p.orders, p.revenue, p.aov]);

  // Sessions bars sit on the base `y` axis (right) so the Conversion line on
  // overlaying `y2` (left) renders cleanly in front of the bars.
  const traces: Data[] = [
    {
      type: 'bar',
      name: 'Sessions',
      x: periods,
      y: sessions,
      yaxis: 'y',
      opacity: 0.35,
      marker: { color: theme.colors.borderStrong },
      hovertemplate: '<b>%{x}</b><br>Sessions: %{y:,}<extra></extra>',
    },
    {
      type: 'scatter',
      mode: 'lines+markers',
      name: 'Conversion Rate',
      x: periods,
      y: conversion,
      yaxis: 'y2',
      customdata,
      line: { color: theme.colors.chartPalette[0], width: 2.5 },
      marker: { color: theme.colors.chartPalette[0], size: 6 },
      hovertemplate:
        '<b>%{x}</b><br>Conversion: %{y:.2f}%<br>Orders: %{customdata[0]:,}<br>Revenue: $%{customdata[1]:,.0f}<extra></extra>',
    },
  ];

  const layout: Partial<Layout> = {
    yaxis: {
      title: { text: 'Sessions' },
      side: 'right',
      showgrid: false,
      rangemode: 'tozero',
    },
    yaxis2: {
      title: { text: 'Conversion (%)' },
      overlaying: 'y',
      side: 'left',
      showgrid: true,
      griddash: 'dot',
      ticksuffix: '%',
      rangemode: 'normal',
    },
    margin: { l: 50, r: 50, t: 28, b: 36, pad: 4 },
    showlegend: true,
  };

  return { traces, layout };
}

function buildChannelChart(data: ChannelChartData): {
  traces: Data[];
  layout: Partial<Layout>;
  overallNote: string | null;
  periodLabel: string;
} {
  const rows = data.rows ?? [];
  const periodLabels = data.periods ?? [];
  const firstPeriod = periodLabels[0] ?? 'Prior period';
  const secondPeriod = periodLabels[1] ?? 'Current period';
  const periodLabel =
    periodLabels.length >= 2
      ? `${firstPeriod} vs ${secondPeriod}`
      : 'Period comparison';

  const categories = rows.map((r) => r.channel);
  const firstRates = rows.map((r) => r.q2.conversion_pct);
  const secondRates = rows.map((r) => r.q3.conversion_pct);
  const firstMeta = rows.map((r) => [r.q2.orders, r.q2.sessions, r.q2.spend]);
  const secondMeta = rows.map((r) => [r.q3.orders, r.q3.sessions, r.q3.spend]);

  let overallNote: string | null = null;
  if (data.overall) {
    categories.push('Overall');
    firstRates.push(data.overall.q2.conversion_pct);
    secondRates.push(data.overall.q3.conversion_pct);
    firstMeta.push([
      data.overall.q2.orders,
      data.overall.q2.sessions,
      data.overall.q2.spend,
    ]);
    secondMeta.push([
      data.overall.q3.orders,
      data.overall.q3.sessions,
      data.overall.q3.spend,
    ]);
    const diffPp = data.overall.q3.conversion_pct - data.overall.q2.conversion_pct;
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
      hovertemplate: `<b>%{x} (${firstPeriod})</b><br>Conversion: %{y:.2f}%<br>Orders / Sessions: %{customdata[0]:,} / %{customdata[1]:,}<br>Spend: $%{customdata[2]:,.0f}<extra></extra>`,
    },
    {
      type: 'bar',
      name: secondPeriod,
      x: categories,
      y: secondRates,
      customdata: secondMeta,
      marker: { color: theme.colors.chartPalette[0] },
      hovertemplate: `<b>%{x} (${secondPeriod})</b><br>Conversion: %{y:.2f}%<br>Orders / Sessions: %{customdata[0]:,} / %{customdata[1]:,}<br>Spend: $%{customdata[2]:,.0f}<extra></extra>`,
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

function buildCampaignsChart(
  data: CampaignsChartData,
  showAll: boolean,
): {
  traces: Data[];
  layout: Partial<Layout>;
  totalCount: number;
} {
  const sorted = [...(data.rows ?? [])].sort(
    (a, b) => b.conversion_pct - a.conversion_pct,
  );
  const visible = showAll ? sorted : sorted.slice(0, 10);

  const names = visible.map((r) => r.campaign_name);
  const rates = visible.map((r) => r.conversion_pct);
  const customdata = visible.map((r) => [
    r.channel,
    r.orders,
    r.sessions,
    r.spend,
    r.revenue,
    r.roi * 100,
  ]);

  const traces: Data[] = [
    {
      type: 'bar',
      orientation: 'h',
      name: 'Conversion Rate',
      y: names,
      x: rates,
      customdata,
      text: visible.map((r) => `${r.conversion_pct.toFixed(1)}%`),
      textposition: 'outside',
      textfont: {
        family: theme.typography.fontSans,
        size: 10,
        color: theme.colors.textSecondary,
      },
      cliponaxis: false,
      marker: { color: theme.colors.chartPalette[1] },
      hovertemplate:
        '<b>%{y}</b> (%{customdata[0]})<br>Conversion: %{x:.2f}%<br>Orders / Sessions: %{customdata[1]:,} / %{customdata[2]:,}<br>Spend: $%{customdata[3]:,.0f} · ROI: %{customdata[5]:+.1f}%<extra></extra>',
    },
  ];

  const maxRate = rates.length > 0 ? Math.max(...rates) : 30;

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
  };

  return { traces, layout, totalCount: sorted.length };
}

function buildAovChart(
  data: AovChartData,
  view: 'quarters' | 'promo',
): {
  traces: Data[];
  layout: Partial<Layout>;
  summaryNote: string | null;
  subtitle: string;
} {
  if (view === 'promo') {
    const promo = data.promo ?? [];
    const groups = promo.map((p) => p.group);
    const ltv = promo.map((p) => p.mean_ltv);
    const customdata = promo.map((p) => [
      p.customers,
      p.orders,
      p.mean_net_margin,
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
          '<b>%{x}</b><br>Mean LTV: $%{y:,.2f}<br>Mean Net Margin / Order: $%{customdata[2]:.2f}<br>Customers: %{customdata[0]:,} · Orders: %{customdata[1]:,}<extra></extra>',
      },
    ];

    const maxVal = ltv.length > 0 ? Math.max(...ltv) : 550;
    const summaryNote =
      promo.length > 0
        ? `Margin: ${promo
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
      subtitle: 'Mean customer lifetime value by promo segment',
    };
  }

  const quarters = data.quarters ?? [];
  const periods = quarters.map((q) => q.period);
  const means = quarters.map((q) => q.mean_order_value);
  const customdata = quarters.map((q) => [q.orders, q.revenue]);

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

  const maxMean = means.length > 0 ? Math.max(...means) : 160;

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
        '<b>%{x}</b><br>Mean AOV: $%{y:,.2f}<br>Orders: %{customdata[0]:,}<br>Revenue: $%{customdata[1]:,.0f}<extra></extra>',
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

interface CardShellProps {
  chartId: ChartId;
  title: string;
  subtitle: string;
  summaryNote?: string | null;
  headerControls?: ReactNode;
  slot: ChartSlotState;
  blindspots: Blindspot[];
  isStatistical: boolean;
  onInspectSql: (title: string, traces: SqlTraceEntry[]) => void;
  onInvestigate?: (preset: StatLabPreset) => void;
  renderBlindspotSlot?: (chartId: ChartId, items: Blindspot[]) => ReactNode;
  renderLensOverlay?: (chartId: ChartId, response: ChartResponse) => ReactNode;
  children: ReactNode;
}

function ChartCardShell({
  chartId,
  title,
  subtitle,
  summaryNote,
  headerControls,
  slot,
  blindspots,
  isStatistical,
  onInspectSql,
  onInvestigate,
  renderBlindspotSlot,
  renderLensOverlay,
  children,
}: CardShellProps) {
  const response = slot.data;
  const sql = response?.sql ?? [];
  const isRefetching = slot.loading && response !== null;
  const sqlDisabled = slot.loading || Boolean(slot.error) || sql.length === 0;

  return (
    <article
      data-chart-card={chartId}
      aria-busy={slot.loading}
      className={`flex flex-col rounded-lg border bg-surface p-card shadow-card transition-colors ${
        isStatistical && blindspots.length > 0
          ? 'border-accent/30'
          : 'border-border'
      }`}
    >
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="text-sm font-semibold text-ink">{title}</h3>
            {summaryNote && !slot.error && response && (
              <span className="tabular-nums rounded-sm bg-surface-muted px-2 py-0.5 text-[11px] font-medium text-ink-secondary">
                {summaryNote}
              </span>
            )}
            {isRefetching && (
              <span className="rounded-sm bg-accent-subtle px-2 py-0.5 text-[11px] font-medium text-accent-ink">
                Updating…
              </span>
            )}
          </div>
          <p className="mt-0.5 text-xs text-ink-muted">{subtitle}</p>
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
      <BlindspotSlot
        chartId={chartId}
        items={blindspots}
        isStatistical={isStatistical}
        onInvestigate={onInvestigate}
        renderBlindspotSlot={renderBlindspotSlot}
      />

      {/* Lens Overlay Slot (L-FE-LENS mounts CI ribbons, Kitagawa, EB shrinkage, violin trim here) */}
      {isStatistical && response && !slot.error && renderLensOverlay && (
        <div data-slot="lens-overlay" data-chart-id={chartId} className="mt-3">
          {renderLensOverlay(chartId, response)}
        </div>
      )}

      <div className="mt-3 flex-1">
        {slot.error ? (
          <div
            role="alert"
            className="flex h-[260px] flex-col items-center justify-center rounded-md border border-critical/25 bg-critical-subtle/60 px-4 text-center"
          >
            <p className="text-xs font-semibold text-critical">
              Unable to load {title}
            </p>
            <p className="mt-1 text-xs text-ink-secondary">{slot.error}</p>
          </div>
        ) : slot.loading && !response ? (
          <div className="flex h-[260px] animate-pulse items-center justify-center rounded-md bg-surface-muted/60 text-xs text-ink-muted">
            Loading chart data…
          </div>
        ) : (
          <div
            className={`transition-opacity ${
              isRefetching ? 'opacity-60' : 'opacity-100'
            }`}
          >
            {children}
          </div>
        )}
      </div>
    </article>
  );
}

export function DashboardGrid({
  charts,
  blindspots = [],
  onInspectSql,
  onInvestigate,
  renderBlindspotSlot,
  renderLensOverlay,
}: DashboardGridProps) {
  const lens = useDashboardStore((s) => s.lens);
  const isStatistical = lens === 'statistical';

  const [showAllCampaigns, setShowAllCampaigns] = useState(false);
  const [aovView, setAovView] = useState<'quarters' | 'promo'>('quarters');

  const blindspotsFor = (target: ChartId) =>
    blindspots.filter((b) => b.target === target);

  const trendSlot = charts.trend;
  const channelSlot = charts.channel;
  const campaignsSlot = charts.campaigns;
  const aovSlot = charts.aov;

  const trendPlot = buildTrendChart(
    (trendSlot.data?.data ?? {}) as TrendChartData,
  );
  const channelPlot = buildChannelChart(
    (channelSlot.data?.data ?? {}) as ChannelChartData,
  );
  const campaignsPlot = buildCampaignsChart(
    (campaignsSlot.data?.data ?? {}) as CampaignsChartData,
    showAllCampaigns,
  );
  const aovPlot = buildAovChart(
    (aovSlot.data?.data ?? {}) as AovChartData,
    aovView,
  );

  return (
    <section aria-label="Dashboard chart grid" className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-xs font-semibold uppercase tracking-wider text-ink-muted">
          Analytical Views
        </h2>
        <span className="text-xs text-ink-muted">
          {isStatistical
            ? 'Blindspot badges active · Click any badge for details & Stat Lab handoff'
            : 'Traditional BI charts · Inspect underlying DuckDB SQL on any card'}
        </span>
      </div>

      <div className="grid grid-cols-1 gap-grid-gap xl:grid-cols-2">
        {/* 1. Performance Trend */}
        <ChartCardShell
          chartId="trend"
          title="Monthly Performance Trend"
          subtitle="Conversion rate (%) overlaid on monthly session volume"
          slot={trendSlot}
          blindspots={blindspotsFor('trend')}
          isStatistical={isStatistical}
          onInspectSql={onInspectSql}
          onInvestigate={onInvestigate}
          renderBlindspotSlot={renderBlindspotSlot}
          renderLensOverlay={renderLensOverlay}
        >
          <PlotlyChart
            data={trendPlot.traces}
            layout={trendPlot.layout}
            heightPx={260}
          />
        </ChartCardShell>

        {/* 2. Channel Funnel & Mix */}
        <ChartCardShell
          chartId="channel"
          title="Channel Funnel & Mix"
          subtitle={`Acquisition channel conversion rate, ${channelPlot.periodLabel}`}
          summaryNote={channelPlot.overallNote}
          slot={channelSlot}
          blindspots={blindspotsFor('channel')}
          isStatistical={isStatistical}
          onInspectSql={onInspectSql}
          onInvestigate={onInvestigate}
          renderBlindspotSlot={renderBlindspotSlot}
          renderLensOverlay={renderLensOverlay}
        >
          <PlotlyChart
            data={channelPlot.traces}
            layout={channelPlot.layout}
            heightPx={260}
          />
        </ChartCardShell>

        {/* 3. Campaign Leaderboard */}
        <ChartCardShell
          chartId="campaigns"
          title="Campaign Leaderboard"
          subtitle="Attributed conversion rate ranked highest to lowest"
          headerControls={
            campaignsPlot.totalCount > 10 ? (
              <div
                role="group"
                aria-label="Campaigns displayed"
                className="inline-flex rounded-sm border border-border bg-surface-muted p-0.5 text-[11px]"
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
          slot={campaignsSlot}
          blindspots={blindspotsFor('campaigns')}
          isStatistical={isStatistical}
          onInspectSql={onInspectSql}
          onInvestigate={onInvestigate}
          renderBlindspotSlot={renderBlindspotSlot}
          renderLensOverlay={renderLensOverlay}
        >
          <PlotlyChart
            data={campaignsPlot.traces}
            layout={campaignsPlot.layout}
            heightPx={showAllCampaigns ? 380 : 260}
          />
        </ChartCardShell>

        {/* 4. Order Value & Promo */}
        <ChartCardShell
          chartId="aov"
          title="Order Value & Promo"
          subtitle={aovPlot.subtitle}
          summaryNote={aovPlot.summaryNote}
          headerControls={
            <div
              role="group"
              aria-label="Order value view"
              className="inline-flex rounded-sm border border-border bg-surface-muted p-0.5 text-[11px]"
            >
              <button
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
          slot={aovSlot}
          blindspots={blindspotsFor('aov')}
          isStatistical={isStatistical}
          onInspectSql={onInspectSql}
          onInvestigate={onInvestigate}
          renderBlindspotSlot={renderBlindspotSlot}
          renderLensOverlay={renderLensOverlay}
        >
          <PlotlyChart
            data={aovPlot.traces}
            layout={aovPlot.layout}
            heightPx={260}
          />
        </ChartCardShell>
      </div>
    </section>
  );
}
