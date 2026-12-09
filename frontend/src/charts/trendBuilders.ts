import type { Annotation, Data, Layout, PlotSelectionEvent, Shape } from 'plotly.js';
import type { components } from '../api/types';
import {
  arrayMax,
  arrayMin,
  type TrendChangepoint,
  type TrendChartData,
  type TrendLensOverlay,
  type TrendPoint,
} from '../components/lens/types';
import { theme } from '../theme';
import { hexToRgba } from './layout';
import { monthTicks } from './lensBuilders';

export type TrendMetric = NonNullable<components['schemas']['ChartOptions']['metric']>;
export type SplitBy = NonNullable<components['schemas']['ChartOptions']['split_by']> | null;

export interface TrendMetricConfig {
  id: TrendMetric;
  label: string;
  shortLabel: string;
  axisTitle: string;
  tickprefix?: string;
  ticksuffix?: string;
  tickformat?: string;
  formatValue: (value: number) => string;
  hoverFormat: string;
}

export const TREND_METRIC_OPTIONS: readonly TrendMetricConfig[] = [
  {
    id: 'conversion_pct',
    label: 'Conversion rate',
    shortLabel: 'Conversion',
    axisTitle: 'Conversion (%)',
    ticksuffix: '%',
    formatValue: (v) => `${v.toFixed(2)}%`,
    hoverFormat: '%{y:.2f}%',
  },
  {
    id: 'revenue',
    label: 'Revenue',
    shortLabel: 'Revenue',
    axisTitle: 'Revenue ($)',
    tickprefix: '$',
    tickformat: '~s',
    formatValue: (v) => `$${Math.round(v).toLocaleString()}`,
    hoverFormat: '$%{y:,.0f}',
  },
  {
    id: 'orders',
    label: 'Orders',
    shortLabel: 'Orders',
    axisTitle: 'Orders',
    tickformat: '~s',
    formatValue: (v) => Math.round(v).toLocaleString(),
    hoverFormat: '%{y:,.0f}',
  },
  {
    id: 'aov',
    label: 'Average order value',
    shortLabel: 'AOV',
    axisTitle: 'AOV ($)',
    tickprefix: '$',
    formatValue: (v) => `$${v.toFixed(2)}`,
    hoverFormat: '$%{y:,.2f}',
  },
  {
    id: 'sessions',
    label: 'Sessions',
    shortLabel: 'Sessions',
    axisTitle: 'Sessions',
    tickformat: '~s',
    formatValue: (v) => Math.round(v).toLocaleString(),
    hoverFormat: '%{y:,.0f}',
  },
  {
    id: 'net_margin',
    label: 'Net profit',
    shortLabel: 'Net profit',
    axisTitle: 'Net profit ($)',
    tickprefix: '$',
    tickformat: '~s',
    formatValue: (v) => `$${Math.round(v).toLocaleString()}`,
    hoverFormat: '$%{y:,.0f}',
  },
];

export function getTrendMetricConfig(metric: TrendMetric): TrendMetricConfig {
  return (
    TREND_METRIC_OPTIONS.find((item) => item.id === metric) ?? TREND_METRIC_OPTIONS[0]
  );
}

export function pointMetricValue(point: TrendPoint, metric: TrendMetric): number {
  switch (metric) {
    case 'conversion_pct':
      return point.conversion_pct;
    case 'revenue':
      return point.revenue ?? 0;
    case 'orders':
      return point.orders ?? 0;
    case 'aov':
      return point.aov ?? 0;
    case 'sessions':
      return point.sessions;
    case 'net_margin':
      return point.net_margin ?? 0;
  }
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

function formatShortDate(isoDate: string): string {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(isoDate);
  if (!match) return isoDate;
  const months = [
    'Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun',
    'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec',
  ];
  const monthIdx = Number.parseInt(match[2], 10) - 1;
  const day = Number.parseInt(match[3], 10);
  if (monthIdx < 0 || monthIdx > 11) return isoDate;
  return `${months[monthIdx]} ${day}`;
}

function formatChangepointLabel(cp: TrendChangepoint): string {
  const sign = cp.magnitude >= 0 ? '+' : '−';
  const absMag = Math.abs(cp.magnitude);
  const isMs = /_ms$/i.test(cp.metric);
  const isPct = /_pct$/i.test(cp.metric);
  const unitStr = isMs
    ? `${Math.round(absMag)} ms`
    : isPct
      ? `${absMag.toFixed(1)} pp`
      : absMag.toFixed(1);
  const metricName =
    cp.metric === 'checkout_latency_ms'
      ? 'checkout latency'
      : cp.metric.replace(/_(ms|pct)$/i, '').replace(/_/g, ' ');
  const device = cp.device ? `${cp.device} ` : '';
  const prefix = cp.kind === 'changepoint' ? 'Changepoint' : 'Related event';
  return `◆ ${prefix} · ${device}${metricName} ${sign}${unitStr} (${formatShortDate(cp.date)})`;
}

function isIsoDateLike(period: string): boolean {
  return /^\d{4}-\d{2}(-\d{2})?$/.test(period);
}

function resolveChangepointX(
  cpDate: string,
  periods: string[],
): { xVal: string; fracPos: number } | null {
  if (periods.length === 0) return null;
  if (periods.every(isIsoDateLike)) {
    const startMs = Date.parse(periods[0].length === 7 ? `${periods[0]}-01` : periods[0]);
    const endRaw = periods[periods.length - 1];
    const endMs = Date.parse(endRaw.length === 7 ? `${endRaw}-28` : endRaw);
    const cpMs = Date.parse(cpDate);
    const fracPos =
      Number.isFinite(startMs) &&
      Number.isFinite(endMs) &&
      Number.isFinite(cpMs) &&
      endMs > startMs
        ? (cpMs - startMs) / (endMs - startMs)
        : 0.5;
    return { xVal: cpDate, fracPos };
  }
  const ym = cpDate.slice(0, 7);
  const idx = periods.findIndex((p) => p === cpDate || p.startsWith(ym));
  if (idx === -1) return null;
  return {
    xVal: periods[idx],
    fracPos: periods.length > 1 ? idx / (periods.length - 1) : 0.5,
  };
}

function panelTitle(text: string, top: number): Partial<Annotation> {
  return {
    xref: 'paper',
    yref: 'paper',
    x: 0,
    y: top,
    xanchor: 'left',
    yanchor: 'bottom',
    showarrow: false,
    font: {
      family: theme.typography.fontSans,
      size: 11,
      color: theme.colors.textMuted,
    },
    text,
  };
}

/**
 * Convert a Plotly horizontal brush selection on a monthly trend chart into inclusive
 * ISO calendar bounds (`YYYY-MM-01` .. `YYYY-MM-<lastDay>`). Returns null if empty/invalid.
 */
export function extractBrushedDateRange(
  event: Readonly<PlotSelectionEvent>,
  periods: readonly string[],
): { dateFrom: string; dateTo: string } | null {
  const ymSet = new Set<string>();

  if (event.points && event.points.length > 0) {
    for (const pt of event.points) {
      const rawX = pt.x;
      if (typeof rawX === 'string') {
        const match = /^(\d{4}-\d{2})/.exec(rawX);
        if (match) ymSet.add(match[1]);
      } else if (typeof rawX === 'number' && Number.isFinite(rawX)) {
        const idx = Math.round(rawX);
        if (idx >= 0 && idx < periods.length && /^\d{4}-\d{2}$/.test(periods[idx])) {
          ymSet.add(periods[idx]);
        }
      }
    }
  }

  if (ymSet.size === 0 && event.range?.x && event.range.x.length >= 2) {
    const [rawStart, rawEnd] = event.range.x;
    const startMs = Date.parse(String(rawStart));
    const endMs = Date.parse(String(rawEnd));
    if (Number.isFinite(startMs) && Number.isFinite(endMs)) {
      const lo = Math.min(startMs, endMs);
      const hi = Math.max(startMs, endMs);
      for (const period of periods) {
        if (!/^\d{4}-\d{2}$/.test(period)) continue;
        const midMs = Date.parse(`${period}-15T00:00:00Z`);
        if (midMs >= lo && midMs <= hi) {
          ymSet.add(period);
        }
      }
    }
  }

  if (ymSet.size === 0) return null;
  const sorted = Array.from(ymSet).sort();
  const firstYm = sorted[0];
  const lastYm = sorted[sorted.length - 1];
  const [endYearStr, endMonthStr] = lastYm.split('-');
  const endYear = Number.parseInt(endYearStr, 10);
  const endMonth = Number.parseInt(endMonthStr, 10);
  if (!Number.isFinite(endYear) || !Number.isFinite(endMonth)) return null;
  const lastDay = new Date(Date.UTC(endYear, endMonth, 0)).getUTCDate();
  const dateFrom = `${firstYm}-01`;
  const dateTo = `${lastYm}-${String(lastDay).padStart(2, '0')}`;
  if (dateFrom > dateTo) return null;
  return { dateFrom, dateTo };
}

/**
 * Traditional BI trend chart supporting all 6 metrics + horizontal drag-brush selection.
 */
export function buildTraditionalTrendMetricChart(
  data: TrendChartData,
  metric: TrendMetric,
): { traces: Data[]; layout: Partial<Layout> } {
  const cfg = getTrendMetricConfig(metric);
  const points = data.points;
  const periods = points.map((p) => p.period);
  const values = points.map((p) => pointMetricValue(p, metric));
  const sessions = points.map((p) => p.sessions);
  const customdata = points.map((p) => [
    fmtOptInt(p.orders),
    fmtOptUsd(p.revenue),
    fmtOptUsd2(p.aov),
    p.sessions.toLocaleString(),
  ]);

  if (metric === 'conversion_pct') {
    const traces: Data[] = [
      {
        type: 'bar',
        name: 'Sessions',
        x: periods,
        y: sessions,
        yaxis: 'y',
        opacity: 0.7,
        marker: { color: theme.colors.borderStrong },
        hovertemplate: '<b>%{x}</b><br>Sessions: %{y:,}<extra></extra>',
      },
      {
        type: 'scatter',
        mode: 'lines+markers',
        name: 'Conversion Rate',
        x: periods,
        y: values,
        yaxis: 'y2',
        customdata,
        line: { color: theme.colors.chartPalette[0], width: 2.5 },
        marker: { color: theme.colors.chartPalette[0], size: 6 },
        hovertemplate:
          '<b>%{x}</b><br>Conversion: %{y:.2f}%<br>Orders: %{customdata[0]}<br>Revenue: %{customdata[1]}<extra></extra>',
      },
    ];

    const layout: Partial<Layout> = {
      dragmode: 'select',
      selectdirection: 'h',
      xaxis: monthTicks(periods),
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

  const traces: Data[] = [
    {
      type: 'scatter',
      mode: 'lines+markers',
      name: cfg.label,
      x: periods,
      y: values,
      customdata,
      fill: 'tozeroy',
      fillcolor: hexToRgba(theme.colors.chartPalette[0], 0.08),
      line: { color: theme.colors.chartPalette[0], width: 2.5 },
      marker: { color: theme.colors.chartPalette[0], size: 6 },
      hovertemplate: `<b>%{x}</b><br>${cfg.label}: ${cfg.hoverFormat}<br>Sessions: %{customdata[3]} · Orders: %{customdata[0]}<extra></extra>`,
    },
  ];

  const layout: Partial<Layout> = {
    dragmode: 'select',
    selectdirection: 'h',
    xaxis: monthTicks(periods),
    yaxis: {
      title: { text: cfg.axisTitle },
      tickprefix: cfg.tickprefix,
      ticksuffix: cfg.ticksuffix,
      tickformat: cfg.tickformat,
      showgrid: true,
      griddash: 'dot',
      rangemode: metric === 'net_margin' ? 'normal' : 'tozero',
    },
    margin: { l: 56, r: 18, t: 24, b: 36, pad: 4 },
    showlegend: false,
  };
  return { traces, layout };
}

const TREND_TOP_DOMAIN: [number, number] = [0.38, 1];
const TREND_BOTTOM_DOMAIN: [number, number] = [0, 0.28];

/**
 * Statistical Lens trend chart: selected metric with trailing expected-range band
 * (displaying window count k in hover tooltips), Wilson 95% CI ribbon on conversion,
 * related-event markers, stacked sessions context panel, and drag-brush date filtering.
 */
export function buildTrendLensMetricChart(
  data: TrendChartData,
  overlay: TrendLensOverlay | null,
  metric: TrendMetric,
): { traces: Data[]; layout: Partial<Layout> } {
  const cfg = getTrendMetricConfig(metric);
  const points = data.points;
  const periods = points.map((p) => p.period);
  const monthly = (/^\d{4}-\d{2}$/.test(periods[0] ?? '')
    ? { xperiod: 'M1', xperiodalignment: 'middle' }
    : {}) as object;
  const values = points.map((p) => pointMetricValue(p, metric));
  const sessions = points.map((p) => p.sessions);
  const showSessionsPanel = metric !== 'sessions';
  const mainYAxis = showSessionsPanel ? 'y2' : 'y';

  const traces: Data[] = [];
  if (showSessionsPanel) {
    traces.push({
      type: 'bar',
      name: 'Sessions',
      x: periods,
      ...monthly,
      y: sessions,
      yaxis: 'y',
      marker: { color: hexToRgba(theme.colors.raw, 0.55) },
      hovertemplate: '<b>%{x}</b><br>Sessions: %{y:,}<extra></extra>',
    });
  }

  // Expected-range band (trailing 3-6 prior months prediction interval).
  const expectedRows = (overlay?.expected_range ?? []).filter((pt) => pt.metric === metric);
  const expectedByPeriod = new Map(expectedRows.map((pt) => [pt.period, pt]));
  const windowCounts = overlay?.expected_range_meta?.window_counts ?? {};

  if (expectedRows.length >= 2) {
    const expPeriods = expectedRows.map((p) => p.period);
    traces.push(
      {
        type: 'scatter',
        mode: 'lines',
        name: 'Expected range upper',
        x: expPeriods,
        ...monthly,
        y: expectedRows.map((p) => p.high),
        yaxis: mainYAxis,
        line: { width: 1, dash: 'dash', color: hexToRgba(theme.colors.caution, 0.55) },
        hoverinfo: 'skip',
        showlegend: false,
      },
      {
        type: 'scatter',
        mode: 'lines',
        name: 'Expected range',
        x: expPeriods,
        ...monthly,
        y: expectedRows.map((p) => p.low),
        yaxis: mainYAxis,
        fill: 'tonexty',
        fillcolor: hexToRgba(theme.colors.caution, 0.11),
        line: { width: 1, dash: 'dash', color: hexToRgba(theme.colors.caution, 0.55) },
        hoverinfo: 'skip',
        showlegend: true,
      },
    );
  }

  // Conversion 95% Wilson CI ribbon (conversion_pct only).
  const ciRows = metric === 'conversion_pct' ? (overlay?.conversion_ci ?? []) : [];
  const ciByPeriod = new Map(ciRows.map((entry) => [entry.period, entry]));
  if (ciRows.length >= 2) {
    const ciPeriods = ciRows.map((c) => c.period);
    traces.push(
      {
        type: 'scatter',
        mode: 'lines',
        name: '95% CI upper',
        x: ciPeriods,
        ...monthly,
        y: ciRows.map((c) => c.ci_high),
        yaxis: mainYAxis,
        line: { width: 0, color: theme.colors.transparent },
        hoverinfo: 'skip',
        showlegend: false,
      },
      {
        type: 'scatter',
        mode: 'lines',
        name: '95% CI',
        x: ciPeriods,
        ...monthly,
        y: ciRows.map((c) => c.ci_low),
        yaxis: mainYAxis,
        fill: 'tonexty',
        fillcolor: theme.colors.ciRibbonFill,
        line: { width: 0, color: theme.colors.transparent },
        hoverinfo: 'skip',
        showlegend: true,
      },
    );
  }

  const customdata = points.map((p) => {
    const ci = ciByPeriod.get(p.period);
    const exp = expectedByPeriod.get(p.period);
    const k = windowCounts[p.period];
    const expText = exp
      ? `${cfg.formatValue(exp.low)}–${cfg.formatValue(exp.high)}${k ? ` (k = ${k} prior mo)` : ''}`
      : 'not enough prior months (< 3)';
    return [
      fmtOptInt(p.orders),
      fmtOptUsd(p.revenue),
      ci ? `${ci.ci_low.toFixed(2)}%–${ci.ci_high.toFixed(2)}%` : 'n/a',
      p.sessions.toLocaleString(),
      expText,
    ];
  });

  traces.push({
    type: 'scatter',
    mode: 'lines+markers',
    name: cfg.label,
    x: periods,
    ...monthly,
    y: values,
    yaxis: mainYAxis,
    customdata,
    line: { color: theme.colors.adjusted, width: 2.5 },
    marker: { color: theme.colors.adjusted, size: 6 },
    hovertemplate:
      metric === 'conversion_pct' && ciRows.length > 0
        ? '<b>%{x}</b><br>Conversion: %{y:.2f}% (95% CI: %{customdata[2]})<br>Expected range: %{customdata[4]}<br>Orders / Sessions: %{customdata[0]} / %{customdata[3]}<extra></extra>'
        : `<b>%{x}</b><br>${cfg.label}: ${cfg.hoverFormat}<br>Expected range: %{customdata[4]}<br>Orders / Sessions: %{customdata[0]} / %{customdata[3]}<extra></extra>`,
  });

  if (metric === 'conversion_pct' && points.length === 1) {
    const only = ciByPeriod.get(points[0].period);
    if (only) {
      Object.assign(traces[traces.length - 1], {
        error_y: {
          type: 'data',
          symmetric: false,
          array: [Math.max(0, only.ci_high - values[0])],
          arrayminus: [Math.max(0, values[0] - only.ci_low)],
          color: theme.colors.adjusted,
        },
      });
    }
  }

  const shapes: Partial<Shape>[] = [];
  const annotations: Partial<Annotation>[] = showSessionsPanel
    ? [
        panelTitle(cfg.axisTitle, TREND_TOP_DOMAIN[1]),
        panelTitle('Sessions', TREND_BOTTOM_DOMAIN[1]),
      ]
    : [panelTitle(cfg.axisTitle, 1)];

  for (const [idx, cp] of (overlay?.changepoints ?? []).entries()) {
    const resolved = resolveChangepointX(cp.date, periods);
    if (!resolved) continue;
    const alignRight = resolved.fracPos > 0.58;
    const related = cp.kind !== 'changepoint';
    const color = related ? theme.colors.neutral : theme.colors.caution;

    shapes.push({
      type: 'line',
      xref: 'x',
      yref: 'paper',
      x0: resolved.xVal,
      x1: resolved.xVal,
      y0: 0,
      y1: 1,
      line: { color, width: 1.5, dash: 'dot' },
    });

    annotations.push({
      xref: 'x',
      yref: 'paper',
      x: resolved.xVal,
      y: Math.max(0.5, 0.97 - idx * 0.14),
      yanchor: 'top',
      xanchor: alignRight ? 'right' : 'left',
      xshift: alignRight ? -6 : 6,
      showarrow: false,
      bgcolor: hexToRgba(theme.colors.surface, 0.94),
      bordercolor: color,
      borderwidth: 1,
      borderpad: 3,
      font: { family: theme.typography.fontSans, size: 10, color },
      text: formatChangepointLabel(cp),
    });
  }

  const yValues = [
    ...values,
    ...ciRows.flatMap((c) => [c.ci_low, c.ci_high]),
    ...expectedRows.flatMap((e) => [e.low, e.high]),
  ].filter(Number.isFinite);

  let mainRange: [number, number] | undefined;
  if (yValues.length > 0) {
    const minVal = arrayMin(yValues, 0);
    const maxVal = arrayMax(yValues, 20);
    const span = Math.max(metric === 'conversion_pct' ? 1.5 : maxVal * 0.1 || 1, maxVal - minVal);
    const floorMin = metric === 'net_margin' ? minVal - span * 0.1 : Math.max(0, minVal - span * 0.1);
    mainRange = [floorMin, maxVal + span * 0.22];
  }

  const mainAxisConfig = {
    side: 'left' as const,
    showgrid: true,
    griddash: 'dot' as const,
    tickprefix: cfg.tickprefix,
    ticksuffix: cfg.ticksuffix,
    tickformat: cfg.tickformat,
    rangemode: 'normal' as const,
    ...(mainRange ? { range: mainRange } : {}),
  };

  const layout: Partial<Layout> = showSessionsPanel
    ? {
        dragmode: 'select',
        selectdirection: 'h',
        xaxis: { ...monthTicks(periods), anchor: 'y' },
        yaxis: {
          domain: TREND_BOTTOM_DOMAIN,
          showgrid: false,
          rangemode: 'tozero',
          nticks: 3,
          tickformat: '~s',
        },
        yaxis2: {
          domain: TREND_TOP_DOMAIN,
          anchor: 'x',
          overlaying: undefined,
          ...mainAxisConfig,
        },
        margin: { l: 56, r: 16, t: 30, b: 36, pad: 4 },
        showlegend: true,
        shapes,
        annotations,
      }
    : {
        dragmode: 'select',
        selectdirection: 'h',
        xaxis: monthTicks(periods),
        yaxis: {
          ...mainAxisConfig,
        },
        margin: { l: 56, r: 16, t: 30, b: 36, pad: 4 },
        showlegend: true,
        shapes,
        annotations,
      };

  return { traces, layout };
}

/**
 * Compact chart spec for one small-multiple facet panel (device or region).
 */
export function buildSmallMultipleChart(
  group: string,
  points: TrendPoint[],
  metric: TrendMetric,
  isStatistical: boolean,
  sharedRange?: [number, number],
): { traces: Data[]; layout: Partial<Layout> } {
  const cfg = getTrendMetricConfig(metric);
  const periods = points.map((p) => p.period);
  const values = points.map((p) => pointMetricValue(p, metric));
  const color = isStatistical ? theme.colors.adjusted : theme.colors.chartPalette[0];

  const traces: Data[] = [
    {
      type: 'scatter',
      mode: 'lines+markers',
      name: group,
      x: periods,
      y: values,
      line: { color, width: 2 },
      marker: { color, size: 4 },
      fill: 'tozeroy',
      fillcolor: hexToRgba(color, 0.08),
      hovertemplate: `<b>${group} · %{x}</b><br>${cfg.shortLabel}: ${cfg.hoverFormat}<extra></extra>`,
    },
  ];

  const layout: Partial<Layout> = {
    xaxis: {
      nticks: 4,
      tickformat: '%b',
      showgrid: false,
    },
    yaxis: {
      tickprefix: cfg.tickprefix,
      ticksuffix: cfg.ticksuffix,
      tickformat: cfg.tickformat,
      nticks: 3,
      showgrid: true,
      griddash: 'dot',
      ...(sharedRange ? { range: sharedRange } : { rangemode: metric === 'net_margin' ? 'normal' : 'tozero' }),
    },
    margin: { l: 44, r: 10, t: 10, b: 26, pad: 2 },
    showlegend: false,
  };

  return { traces, layout };
}
