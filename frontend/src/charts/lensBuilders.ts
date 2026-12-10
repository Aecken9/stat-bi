import type { Annotation, Data, Layout, LayoutAxis, Shape } from 'plotly.js';
import type { components } from '../api/types';
import { theme } from '../theme';
import { hexToRgba } from './layout';
import { formatSigFigs } from '../components/StatLab/format';
import {
  arrayMax,
  arrayMin,
  computeSampleSkewness,
  formatPValue,
  formatSignedPct,
  formatSignedPp,
  formatSignedUsd,
  formatSig,
  quantileSorted,
  wilsonCiPct,
  type AovChartData,
  type AovLensOverlay,
  type CampaignLensRow,
  type CampaignRow,
  type CampaignsChartData,
  type CampaignsLensOverlay,
  type ChannelChartData,
  type ChannelLensOverlay,
  type ChannelLensRow,
  type ComputedDistribution,
  type TrendChangepoint,
  type TrendChartData,
  type TrendLensOverlay,
} from '../components/lens/types';

/** Funnel plot (default), adjusted conversion ranking, or revenue per session ranking. */
export type CampaignLensMode = 'shrinkage' | 'funnel' | 'revenue';
export type AovSegment = NonNullable<components['schemas']['ChartOptions']['segment']>;

function formatOptionalInt(val: number | null): string {
  return val !== null ? Math.round(val).toLocaleString() : 'n/a';
}

function formatOptionalUsd(val: number | null): string {
  return val !== null ? `$${Math.round(val).toLocaleString()}` : 'n/a';
}

function formatOptionalRoi(roi: number | null): string {
  return roi !== null
    ? `${roi >= 0 ? '+' : ''}${(roi * 100).toFixed(1)}%`
    : 'n/a';
}

/* -------------------------------------------------------------------------- */
/* 1. Trend Statistical Lens chart builder                                    */
/* -------------------------------------------------------------------------- */

function formatShortDate(isoDate: string): string {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(isoDate);
  if (!match) return isoDate;
  const months = [
    'Jan',
    'Feb',
    'Mar',
    'Apr',
    'May',
    'Jun',
    'Jul',
    'Aug',
    'Sep',
    'Oct',
    'Nov',
    'Dec',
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
  // A step in another metric is a related event: name the metric, claim nothing about this one.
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
    const startMs = Date.parse(
      periods[0].length === 7 ? `${periods[0]}-01` : periods[0],
    );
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

/** Few months leave room for weekly ticks, which a monthly series has no values for. */
export function monthTicks(periods: readonly string[]): Partial<LayoutAxis> {
  return periods.length <= 8 ? { dtick: 'M1', tickformat: '%b %Y' } : {};
}

/** Two stacked panels sharing the month axis: conversion on top, sessions below (D12). */
const TREND_CONVERSION_DOMAIN: [number, number] = [0.38, 1];
const TREND_SESSIONS_DOMAIN: [number, number] = [0, 0.28];

export function buildTrendLensChart(
  data: TrendChartData,
  overlay: TrendLensOverlay | null,
): {
  traces: Data[];
  layout: Partial<Layout>;
} {
  const points = data.points;
  const periods = points.map((p) => p.period);
  // Each monthly mark sits mid-month, so a dated event lands inside its own month's bar.
  const monthly = (/^\d{4}-\d{2}$/.test(periods[0] ?? '')
    ? { xperiod: 'M1', xperiodalignment: 'middle' }
    : {}) as object;
  const conversion = points.map((p) => p.conversion_pct);
  const sessions = points.map((p) => p.sessions);

  const ciByPeriod = new Map(
    (overlay?.conversion_ci ?? []).map((entry) => [entry.period, entry]),
  );

  // Bottom panel (y): session volume. Top panel (y2): conversion with its 95% CI ribbon.
  const traces: Data[] = [
    {
      type: 'bar',
      name: 'Sessions',
      x: periods,
      ...monthly,
      y: sessions,
      yaxis: 'y',
      marker: { color: hexToRgba(theme.colors.raw, 0.55) },
      hovertemplate: '<b>%{x}</b><br>Sessions: %{y:,}<extra></extra>',
    },
  ];

  const ciRows = overlay?.conversion_ci ?? [];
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
        yaxis: 'y2',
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
        yaxis: 'y2',
        fill: 'tonexty',
        fillcolor: theme.colors.ciRibbonFill,
        line: { width: 0, color: theme.colors.transparent },
        hoverinfo: 'skip',
        showlegend: true,
      },
    );
  }

  const hasCiForPoints = points.some((p) => ciByPeriod.has(p.period));
  const customdata = points.map((p) => {
    const ci = ciByPeriod.get(p.period);
    return [
      formatOptionalInt(p.orders),
      formatOptionalUsd(p.revenue),
      ci ? `${ci.ci_low.toFixed(2)}%–${ci.ci_high.toFixed(2)}%` : 'n/a',
      p.sessions.toLocaleString(),
    ];
  });

  traces.push({
    type: 'scatter',
    mode: 'lines+markers',
    name: 'Conversion rate',
    x: periods,
      ...monthly,
    y: conversion,
    yaxis: 'y2',
    customdata,
    line: { color: theme.colors.adjusted, width: 2.5 },
    marker: { color: theme.colors.adjusted, size: 6 },
    hovertemplate: hasCiForPoints
      ? '<b>%{x}</b><br>Conversion: %{y:.2f}% (95% CI: %{customdata[2]})<br>Orders / Sessions: %{customdata[0]} / %{customdata[3]}<br>Revenue: %{customdata[1]}<extra></extra>'
      : '<b>%{x}</b><br>Conversion: %{y:.2f}%<br>Orders: %{customdata[0]}<br>Revenue: %{customdata[1]}<extra></extra>',
  });

  // One period makes no ribbon: draw its interval on the point instead.
  const only = points.length === 1 ? ciByPeriod.get(points[0].period) : undefined;
  if (only) {
    Object.assign(traces[traces.length - 1], {
      error_y: {
        type: 'data',
        symmetric: false,
        array: [Math.max(0, only.ci_high - conversion[0])],
        arrayminus: [Math.max(0, conversion[0] - only.ci_low)],
        color: theme.colors.adjusted,
      },
    });
  }

  const shapes: Partial<Shape>[] = [];
  const annotations: Partial<Annotation>[] = [
    panelTitle('Conversion rate (%)', TREND_CONVERSION_DOMAIN[1]),
    panelTitle('Sessions', TREND_SESSIONS_DOMAIN[1]),
  ];

  for (const [idx, cp] of (overlay?.changepoints ?? []).entries()) {
    const resolved = resolveChangepointX(cp.date, periods);
    if (!resolved) continue;
    const alignRight = resolved.fracPos > 0.58;
    const related = cp.kind !== 'changepoint';
    const color = related ? theme.colors.neutral : theme.colors.caution;

    // Spans both panels: the event is dated on the shared axis, not tied to either metric.
    shapes.push({
      type: 'line',
      xref: 'x',
      yref: 'paper',
      x0: resolved.xVal,
      x1: resolved.xVal,
      y0: 0,
      y1: TREND_CONVERSION_DOMAIN[1],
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

  const y2Values = [
    ...conversion,
    ...ciRows.map((c) => c.ci_low),
    ...ciRows.map((c) => c.ci_high),
  ].filter(Number.isFinite);

  let y2Range: [number, number] | undefined;
  if (y2Values.length > 0) {
    const minVal = arrayMin(y2Values, 0);
    const maxVal = arrayMax(y2Values, 20);
    const span = Math.max(1.5, maxVal - minVal);
    y2Range = [
      Math.max(0, Number((minVal - span * 0.1).toFixed(2))),
      Number((maxVal + span * 0.35).toFixed(2)),
    ];
  }

  const layout: Partial<Layout> = {
    xaxis: { ...monthTicks(periods), anchor: 'y' },
    yaxis: {
      domain: TREND_SESSIONS_DOMAIN,
      showgrid: false,
      rangemode: 'tozero',
      nticks: 3,
      tickformat: '~s',
    },
    yaxis2: {
      domain: TREND_CONVERSION_DOMAIN,
      anchor: 'x',
      // Stacked, not overlaid: undo the shared layout's dual-axis default.
      overlaying: undefined,
      side: 'left',
      showgrid: true,
      griddash: 'dot',
      ticksuffix: '%',
      rangemode: 'normal',
      ...(y2Range ? { range: y2Range } : {}),
    },
    margin: { l: 50, r: 16, t: 30, b: 36, pad: 4 },
    showlegend: true,
    shapes,
    annotations,
  };

  return { traces, layout };
}

/** A small left-aligned title above a stacked panel (paper coordinates). */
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
      size: 10,
      color: theme.colors.textMuted,
    },
    text,
  };
}

/* -------------------------------------------------------------------------- */
/* 2. Channel Statistical Lens chart builder                                  */
/* -------------------------------------------------------------------------- */

export interface ChannelLensChart {
  traces: Data[];
  layout: Partial<Layout>;
  overallNote: string | null;
  periodLabel: string;
  /** True when the chart is the rate vs mix waterfall over the per-channel change plot. */
  isBreakdown: boolean;
}

/**
 * The Simpson card (stats-audit D9): a rate vs mix waterfall with bootstrap CIs on top and
 * each channel's change with its CI against a zero line below. Falls back to per-quarter
 * rates while the API sends no intervals for the breakdown.
 */
export function buildChannelLensChart(
  data: ChannelChartData,
  overlay: ChannelLensOverlay | null,
): ChannelLensChart {
  const breakdown = overlay ? buildChannelBreakdownChart(data, overlay) : null;
  if (breakdown) return breakdown;
  return { ...buildChannelRatesChart(data, overlay), isBreakdown: false };
}

const WATERFALL_DOMAIN: [number, number] = [0.6, 1];
const CHANGES_DOMAIN: [number, number] = [0, 0.44];

function directionColor(value: number): string {
  return value >= 0 ? theme.colors.up : theme.colors.down;
}

function buildChannelBreakdownChart(
  data: ChannelChartData,
  overlay: ChannelLensOverlay,
): ChannelLensChart | null {
  const k = overlay.kitagawa;
  const changes = overlay.channels.filter(
    (c): c is ChannelLensRow & { change_pp: number; change_ci_pp: [number, number] } =>
      c.change_pp !== null && c.change_ci_pp !== null,
  );
  if (
    !k ||
    k.q2_rate_pct === null ||
    k.q3_rate_pct === null ||
    !k.rate_effect_ci_pp ||
    !k.mix_effect_ci_pp ||
    !k.total_change_ci_pp ||
    changes.length === 0
  ) {
    return null;
  }
  const [first, second] = [data.periods[0] ?? 'Earlier', data.periods[1] ?? 'Later'];
  const rateLabel = "Channels' own rates";
  const mixLabel = 'Traffic mix';
  const categories = [first, rateLabel, mixLabel, second];
  const afterRate = k.q2_rate_pct + k.rate_effect_pp;
  const steps = [
    { x: rateLabel, base: k.q2_rate_pct, value: k.rate_effect_pp, ci: k.rate_effect_ci_pp },
    { x: mixLabel, base: afterRate, value: k.mix_effect_pp, ci: k.mix_effect_ci_pp },
  ];
  const ciText = (ci: [number, number]) => `${formatSig(ci[0])} to ${formatSig(ci[1])} pp`;

  const traces: Data[] = [
    {
      type: 'bar',
      name: 'Rate vs mix',
      x: steps.map((st) => st.x),
      y: steps.map((st) => st.value),
      base: steps.map((st) => st.base),
      width: 0.46,
      marker: { color: steps.map((st) => directionColor(st.value)) },
      customdata: steps.map((st) => [formatSig(st.value, 'pp'), ciText(st.ci)]),
      hovertemplate:
        '<b>%{x}</b><br>%{customdata[0]} (95% bootstrap CI %{customdata[1]})<extra></extra>',
      showlegend: false,
      xaxis: 'x',
      yaxis: 'y',
    },
    {
      // Interval whiskers at the end of each step, where the running total lands.
      type: 'scatter',
      mode: 'markers',
      name: '95% CI',
      x: steps.map((st) => st.x),
      y: steps.map((st) => st.base + st.value),
      marker: { size: 1, color: theme.colors.textPrimary },
      error_y: {
        type: 'data',
        symmetric: false,
        array: steps.map((st) => Math.max(0, st.ci[1] - st.value)),
        arrayminus: steps.map((st) => Math.max(0, st.value - st.ci[0])),
        color: theme.colors.textPrimary,
        thickness: 1.4,
        width: 5,
      },
      hoverinfo: 'skip',
      showlegend: false,
      xaxis: 'x',
      yaxis: 'y',
    },
    {
      type: 'scatter',
      mode: 'text+markers',
      name: 'Blended rate',
      x: [first, second],
      y: [k.q2_rate_pct, k.q3_rate_pct],
      text: [`\u2003${k.q2_rate_pct.toFixed(2)}%`, `\u2003${k.q3_rate_pct.toFixed(2)}%`],
      textposition: 'middle right',
      textfont: { size: 10, color: theme.colors.textSecondary },
      marker: {
        symbol: 'line-ew',
        size: 30,
        line: { width: 3, color: theme.colors.raw },
        color: theme.colors.raw,
      },
      error_y: {
        type: 'data',
        symmetric: false,
        array: [0, Math.max(0, k.total_change_ci_pp[1] - k.total_change_pp)],
        arrayminus: [0, Math.max(0, k.total_change_pp - k.total_change_ci_pp[0])],
        color: theme.colors.raw,
        thickness: 1.4,
        width: 5,
      },
      customdata: [
        ['', ''],
        [formatSig(k.total_change_pp, 'pp'), ciText(k.total_change_ci_pp)],
      ],
      hovertemplate:
        '<b>%{x}</b><br>Blended conversion %{y:.2f}%<br>Change %{customdata[0]} (95% CI %{customdata[1]})<extra></extra>',
      showlegend: false,
      xaxis: 'x',
      yaxis: 'y',
    },
  ];

  const levels = [
    k.q2_rate_pct,
    k.q3_rate_pct,
    ...steps.flatMap((st) => [st.base + st.ci[0], st.base + st.ci[1], st.base]),
    k.q2_rate_pct + k.total_change_ci_pp[0],
    k.q2_rate_pct + k.total_change_ci_pp[1],
  ];
  const lo = arrayMin(levels, 0);
  const hi = arrayMax(levels, 1);
  const pad = Math.max(0.15, (hi - lo) * 0.12);

  const shapes: Partial<Shape>[] = [
    // Dotted connectors carry the running total from one step to the next.
    ...[
      [0, k.q2_rate_pct],
      [1, afterRate],
      [2, k.q3_rate_pct],
    ].map(
      ([i, y]): Partial<Shape> => ({
        type: 'line',
        xref: 'x',
        yref: 'y',
        x0: i + 0.24,
        x1: i + 0.76,
        y0: y,
        y1: y,
        line: { color: theme.colors.borderStrong, width: 1, dash: 'dot' },
      }),
    ),
  ];

  // Per-channel change dot plot: certainty by fill, direction by colour (LANGUAGE.md §5).
  const sorted = [...changes].sort((a, b) => a.change_pp - b.change_pp);
  const excludesZero = (c: { change_ci_pp: [number, number] }) =>
    c.change_ci_pp[0] > 0 || c.change_ci_pp[1] < 0;
  traces.push({
    type: 'scatter',
    mode: 'markers',
    name: `${second} − ${first} (95% CI)`,
    x: sorted.map((c) => c.change_pp),
    y: sorted.map((c) => c.channel),
    marker: {
      size: 9,
      symbol: sorted.map((c) => (excludesZero(c) ? 'circle' : 'circle-open')),
      color: sorted.map((c) => directionColor(c.change_pp)),
      line: { width: 2, color: sorted.map((c) => directionColor(c.change_pp)) },
    },
    error_x: {
      type: 'data',
      symmetric: false,
      array: sorted.map((c) => Math.max(0, c.change_ci_pp[1] - c.change_pp)),
      arrayminus: sorted.map((c) => Math.max(0, c.change_pp - c.change_ci_pp[0])),
      color: theme.colors.textMuted,
      thickness: 1.3,
      width: 3,
    },
    customdata: sorted.map((c) => [
      formatSig(c.change_pp, 'pp'),
      ciText(c.change_ci_pp),
      excludesZero(c) ? 'clear on its own' : 'not clear on its own (CI spans 0)',
    ]),
    hovertemplate:
      '<b>%{y}</b><br>Change %{customdata[0]} (95% CI %{customdata[1]})<br>%{customdata[2]}<extra></extra>',
    showlegend: false,
    xaxis: 'x2',
    yaxis: 'y2',
  });
  const xs = sorted.flatMap((c) => c.change_ci_pp);
  const span = Math.max(Math.abs(arrayMin(xs, -1)), Math.abs(arrayMax(xs, 1)), 0.6) * 1.08;
  shapes.push(
    {
      type: 'line',
      xref: 'x2',
      yref: 'y2 domain' as Shape['yref'],
      x0: 0,
      x1: 0,
      y0: 0,
      y1: 1,
      line: { color: theme.colors.textSecondary, width: 1.2 },
    },
  );

  const titleFont = {
    family: theme.typography.fontSans,
    size: 10,
    color: theme.colors.textMuted,
  };
  const tickfont = { family: theme.typography.fontSans, size: 11, color: theme.colors.textMuted };
  const annotations: Partial<Annotation>[] = [
    {
      xref: 'paper',
      yref: 'paper',
      x: 0,
      y: WATERFALL_DOMAIN[1],
      xanchor: 'left',
      yanchor: 'bottom',
      showarrow: false,
      font: titleFont,
      text: 'Rate vs mix breakdown of the blended rate (95% bootstrap CI)',
    },
    {
      xref: 'paper',
      yref: 'paper',
      x: 0,
      y: CHANGES_DOMAIN[1] + 0.02,
      xanchor: 'left',
      yanchor: 'bottom',
      showarrow: false,
      font: titleFont,
      text: `Change by channel, ${second} − ${first} (pp, 95% CI; hollow = spans 0)`,
    },
  ];

  const layout: Partial<Layout> = {
    xaxis: {
      domain: [0, 1],
      anchor: 'y',
      type: 'category',
      categoryorder: 'array',
      categoryarray: categories,
      // Room right of the last bar for its rate label.
      range: [-0.5, categories.length - 0.5 + 0.35],
      tickfont,
    },
    yaxis: {
      domain: WATERFALL_DOMAIN,
      anchor: 'x',
      ticksuffix: '%',
      range: [Number((lo - pad).toFixed(2)), Number((hi + pad).toFixed(2))],
      nticks: 4,
    },
    xaxis2: {
      domain: [0, 1],
      anchor: 'y2',
      range: [-span, span],
      ticksuffix: ' pp',
      zeroline: false,
      showgrid: true,
      gridcolor: theme.colors.gridLine,
      griddash: 'dot',
      tickfont,
      automargin: true,
    },
    yaxis2: {
      domain: CHANGES_DOMAIN,
      anchor: 'x2',
      overlaying: undefined,
      side: 'left',
      showgrid: false,
      automargin: true,
    },
    margin: { l: 100, r: 16, t: 26, b: 30, pad: 4 },
    showlegend: false,
    bargap: 0.4,
    shapes,
    annotations,
  };

  return {
    traces,
    layout,
    overallNote: null,
    periodLabel: `${first} vs ${second}`,
    isBreakdown: true,
  };
}

function buildChannelRatesChart(
  data: ChannelChartData,
  overlay: ChannelLensOverlay | null,
): {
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

  const overlayByChannel = new Map<string, ChannelLensRow>(
    (overlay?.channels ?? []).map((entry) => [entry.channel, entry]),
  );

  const categories: string[] = [];
  const firstRates: number[] = [];
  const secondRates: number[] = [];
  const firstErrPlus: number[] = [];
  const firstErrMinus: number[] = [];
  const secondErrPlus: number[] = [];
  const secondErrMinus: number[] = [];
  const firstMeta: string[][] = [];
  const secondMeta: string[][] = [];

  for (const row of rows) {
    categories.push(row.channel);
    firstRates.push(row.q2.conversion_pct);
    secondRates.push(row.q3.conversion_pct);

    const lensRow = overlayByChannel.get(row.channel);
    const q2Ci =
      lensRow?.q2_ci_pct ?? wilsonCiPct(row.q2.orders, row.q2.sessions);
    const q3Ci =
      lensRow?.q3_ci_pct ?? wilsonCiPct(row.q3.orders, row.q3.sessions);

    firstErrPlus.push(q2Ci ? Math.max(0, q2Ci[1] - row.q2.conversion_pct) : 0);
    firstErrMinus.push(q2Ci ? Math.max(0, row.q2.conversion_pct - q2Ci[0]) : 0);
    secondErrPlus.push(q3Ci ? Math.max(0, q3Ci[1] - row.q3.conversion_pct) : 0);
    secondErrMinus.push(q3Ci ? Math.max(0, row.q3.conversion_pct - q3Ci[0]) : 0);

    firstMeta.push([
      formatOptionalInt(row.q2.orders),
      formatOptionalInt(row.q2.sessions),
      q2Ci ? `${q2Ci[0].toFixed(2)}%–${q2Ci[1].toFixed(2)}%` : 'n/a',
      lensRow && lensRow.q2_share_pct !== null
        ? `${lensRow.q2_share_pct.toFixed(1)}%`
        : 'n/a',
      lensRow && lensRow.rate_effect_pp !== null
        ? formatSignedPp(lensRow.rate_effect_pp)
        : 'n/a',
      lensRow && lensRow.mix_effect_pp !== null
        ? formatSignedPp(lensRow.mix_effect_pp)
        : 'n/a',
    ]);
    secondMeta.push([
      formatOptionalInt(row.q3.orders),
      formatOptionalInt(row.q3.sessions),
      q3Ci ? `${q3Ci[0].toFixed(2)}%–${q3Ci[1].toFixed(2)}%` : 'n/a',
      lensRow && lensRow.q3_share_pct !== null
        ? `${lensRow.q3_share_pct.toFixed(1)}%`
        : 'n/a',
      lensRow && lensRow.rate_effect_pp !== null
        ? formatSignedPp(lensRow.rate_effect_pp)
        : 'n/a',
      lensRow && lensRow.mix_effect_pp !== null
        ? formatSignedPp(lensRow.mix_effect_pp)
        : 'n/a',
    ]);
  }

  let overallNote: string | null = null;
  if (data.overall) {
    categories.push('Overall');
    const oq2 = data.overall.q2;
    const oq3 = data.overall.q3;
    firstRates.push(oq2.conversion_pct);
    secondRates.push(oq3.conversion_pct);

    const oq2Ci = wilsonCiPct(oq2.orders, oq2.sessions);
    const oq3Ci = wilsonCiPct(oq3.orders, oq3.sessions);

    firstErrPlus.push(oq2Ci ? Math.max(0, oq2Ci[1] - oq2.conversion_pct) : 0);
    firstErrMinus.push(oq2Ci ? Math.max(0, oq2.conversion_pct - oq2Ci[0]) : 0);
    secondErrPlus.push(oq3Ci ? Math.max(0, oq3Ci[1] - oq3.conversion_pct) : 0);
    secondErrMinus.push(oq3Ci ? Math.max(0, oq3.conversion_pct - oq3Ci[0]) : 0);

    const k = overlay?.kitagawa;
    firstMeta.push([
      formatOptionalInt(oq2.orders),
      formatOptionalInt(oq2.sessions),
      oq2Ci ? `${oq2Ci[0].toFixed(2)}%–${oq2Ci[1].toFixed(2)}%` : 'n/a',
      '100.0%',
      k ? formatSignedPp(k.rate_effect_pp) : 'n/a',
      k ? formatSignedPp(k.mix_effect_pp) : 'n/a',
    ]);
    secondMeta.push([
      formatOptionalInt(oq3.orders),
      formatOptionalInt(oq3.sessions),
      oq3Ci ? `${oq3Ci[0].toFixed(2)}%–${oq3Ci[1].toFixed(2)}%` : 'n/a',
      '100.0%',
      k ? formatSignedPp(k.rate_effect_pp) : 'n/a',
      k ? formatSignedPp(k.mix_effect_pp) : 'n/a',
    ]);

    const diffPp = oq3.conversion_pct - oq2.conversion_pct;
    overallNote = `Overall ${oq2.conversion_pct.toFixed(2)}% → ${oq3.conversion_pct.toFixed(2)}% (${formatSignedPp(diffPp)})`;
  }

  const hasAnyErrorBars =
    firstErrPlus.some((v) => v > 0) || secondErrPlus.some((v) => v > 0);

  const traces: Data[] = [
    {
      type: 'bar',
      name: `${firstPeriod} (95% CI)`,
      x: categories,
      y: firstRates,
      customdata: firstMeta,
      marker: { color: theme.colors.chartPalette[4] },
      ...(hasAnyErrorBars
        ? {
            error_y: {
              type: 'data',
              symmetric: false,
              array: firstErrPlus,
              arrayminus: firstErrMinus,
              visible: true,
              color: theme.colors.textSecondary,
              thickness: 1.5,
              width: 3,
            },
          }
        : {}),
      hovertemplate: `<b>%{x} (${firstPeriod})</b><br>Conversion: %{y:.2f}% (95% CI: %{customdata[2]})<br>Traffic Share: %{customdata[3]}<br>Orders / Sessions: %{customdata[0]} / %{customdata[1]}<br>Rate effect: %{customdata[4]} · Mix effect: %{customdata[5]}<extra></extra>`,
    },
    {
      type: 'bar',
      name: `${secondPeriod} (95% CI)`,
      x: categories,
      y: secondRates,
      customdata: secondMeta,
      marker: { color: theme.colors.chartPalette[0] },
      ...(hasAnyErrorBars
        ? {
            error_y: {
              type: 'data',
              symmetric: false,
              array: secondErrPlus,
              arrayminus: secondErrMinus,
              visible: true,
              color: theme.colors.textPrimary,
              thickness: 1.5,
              width: 3,
            },
          }
        : {}),
      hovertemplate: `<b>%{x} (${secondPeriod})</b><br>Conversion: %{y:.2f}% (95% CI: %{customdata[2]})<br>Traffic Share: %{customdata[3]}<br>Orders / Sessions: %{customdata[0]} / %{customdata[1]}<br>Rate effect: %{customdata[4]} · Mix effect: %{customdata[5]}<extra></extra>`,
    },
  ];

  const shapes: Partial<Shape>[] =
    data.overall && rows.length > 0
      ? [
          {
            type: 'line',
            xref: 'x',
            yref: 'paper',
            x0: rows.length - 0.5,
            x1: rows.length - 0.5,
            y0: 0,
            y1: 1,
            line: {
              color: theme.colors.borderStrong,
              width: 1.25,
              dash: 'dot',
            },
          },
        ]
      : [];

  const maxUpper = Math.max(
    arrayMax(
      firstRates.map((r, i) => r + (firstErrPlus[i] ?? 0)),
      0,
    ),
    arrayMax(
      secondRates.map((r, i) => r + (secondErrPlus[i] ?? 0)),
      0,
    ),
    10,
  );

  const layout: Partial<Layout> = {
    barmode: 'group',
    yaxis: {
      title: { text: 'Conversion (%)' },
      ticksuffix: '%',
      range: [0, Number((maxUpper * 1.14).toFixed(1))],
    },
    xaxis: {
      tickangle: -18,
    },
    margin: { l: 50, r: 16, t: 30, b: 56, pad: 4 },
    showlegend: true,
    shapes,
  };

  return { traces, layout, overallNote, periodLabel };
}

/* -------------------------------------------------------------------------- */
/* 3. Campaigns Statistical Lens chart builder                                */
/* -------------------------------------------------------------------------- */

export interface MergedCampaign {
  row: CampaignRow & { conversion_pct: number };
  lens: CampaignLensRow | null;
}

export function mergeCampaigns(
  data: CampaignsChartData,
  overlay: CampaignsLensOverlay | null,
): MergedCampaign[] {
  const byId = new Map<number, CampaignLensRow>(
    (overlay?.rows ?? []).map((r) => [r.campaign_id, r]),
  );
  // A campaign without sessions has no rate: it stays out of every statistical view.
  return data.rows
    .filter((r): r is MergedCampaign['row'] => r.conversion_pct !== null)
    .sort((a, b) => b.conversion_pct - a.conversion_pct)
    .map((row) => ({
      row,
      lens: byId.get(row.campaign_id) ?? null,
    }));
}

function formatRankTag(lens: CampaignLensRow | null): string {
  if (!lens) return '';
  if (lens.raw_rank === lens.shrunk_rank) {
    return ` (#${lens.raw_rank})`;
  }
  return ` (#${lens.raw_rank}→#${lens.shrunk_rank})`;
}

function buildShrinkageChart(
  merged: MergedCampaign[],
  overlay: CampaignsLensOverlay | null,
  showAll: boolean,
): { traces: Data[]; layout: Partial<Layout> } {
  const visible = showAll ? merged : merged.slice(0, 10);

  const labels = visible.map(
    ({ row, lens }) => `${row.campaign_name}${formatRankTag(lens)}`,
  );
  const rawRates = visible.map(({ row }) => row.conversion_pct);
  const errPlus = visible.map(({ row, lens }) =>
    lens ? Math.max(0, lens.ci_high - row.conversion_pct) : 0,
  );
  const errMinus = visible.map(({ row, lens }) =>
    lens ? Math.max(0, row.conversion_pct - lens.ci_low) : 0,
  );

  const rawCustomdata = visible.map(({ row, lens }) => [
    row.channel,
    formatOptionalInt(row.orders),
    row.sessions.toLocaleString(),
    lens ? `${lens.ci_low.toFixed(2)}%–${lens.ci_high.toFixed(2)}%` : 'n/a',
    lens ? `${lens.shrunk_pct.toFixed(2)}%` : 'n/a',
    lens ? `#${lens.raw_rank} → #${lens.shrunk_rank}` : 'n/a',
    lens ? formatPValue(lens.q_value).replace(/^p/, 'q') : 'n/a',
    lens ? (lens.significant ? 'Significant (FDR)' : 'Not significant') : 'n/a',
    formatOptionalRoi(row.roi),
  ]);

  const hasErrorBars = visible.some(({ lens }) => lens !== null);

  const traces: Data[] = [
    {
      type: 'bar',
      orientation: 'h',
      name: 'Raw Rate (95% CI)',
      y: labels,
      x: rawRates,
      customdata: rawCustomdata,
      marker: {
        color: hexToRgba(theme.colors.chartPalette[1], 0.32),
        line: { color: theme.colors.chartPalette[1], width: 1 },
      },
      ...(hasErrorBars
        ? {
            error_x: {
              type: 'data',
              symmetric: false,
              array: errPlus,
              arrayminus: errMinus,
              visible: true,
              color: theme.colors.textMuted,
              thickness: 1.4,
              width: 3,
            },
          }
        : {}),
      hovertemplate:
        '<b>%{y}</b> (%{customdata[0]})<br>Raw: %{x:.2f}% (95% CI: %{customdata[3]})<br>Small-sample adjusted: %{customdata[4]} · Rank: %{customdata[5]}<br>Orders / Sessions: %{customdata[1]} / %{customdata[2]} · ROI: %{customdata[8]}<br>BH %{customdata[6]} · %{customdata[7]}<extra></extra>',
    },
  ];

  const shrunkItems = visible
    .map((item, idx) => ({ ...item, label: labels[idx] }))
    .filter(
      (
        item,
      ): item is MergedCampaign & { lens: CampaignLensRow; label: string } =>
        item.lens !== null,
    );

  if (shrunkItems.length > 0) {
    const connX: (number | null)[] = [];
    const connY: (string | null)[] = [];
    for (const item of shrunkItems) {
      connX.push(item.row.conversion_pct, item.lens.shrunk_pct, null);
      connY.push(item.label, item.label, null);
    }

    traces.push({
      type: 'scatter',
      mode: 'lines',
      name: 'Shrinkage shift',
      x: connX,
      y: connY,
      line: { color: theme.colors.accent, width: 2 },
      hoverinfo: 'skip',
      showlegend: false,
    });

    traces.push({
      type: 'scatter',
      mode: 'markers',
      name: 'Small-sample adjusted',
      x: shrunkItems.map((i) => i.lens.shrunk_pct),
      y: shrunkItems.map((i) => i.label),
      customdata: shrunkItems.map((i) => [
        i.row.conversion_pct,
        i.lens.raw_rank,
        i.lens.shrunk_rank,
        i.row.sessions,
        i.lens.q_value,
        i.lens.significant ? 'Significant (FDR)' : 'Not significant',
      ]),
      marker: {
        symbol: shrunkItems.map((i) => (i.lens.significant ? 'star' : 'diamond')),
        size: shrunkItems.map((i) => (i.lens.significant ? 10 : 8)),
        color: shrunkItems.map((i) =>
          i.lens.significant ? theme.colors.signal : theme.colors.accent,
        ),
        line: { color: theme.colors.surface, width: 1.2 },
      },
      hovertemplate:
        '<b>%{y}</b><br>Small-sample adjusted: %{x:.2f}% (Raw: %{customdata[0]:.2f}%)<br>Rank: #%{customdata[1]} → #%{customdata[2]} · n = %{customdata[3]:,}<br>BH q = %{customdata[4]:.3f} · %{customdata[5]}<extra></extra>',
    });
  }

  const pooled = overlay?.pooled_rate_pct ?? null;
  const shapes: Partial<Shape>[] = [];
  const annotations: Partial<Annotation>[] = [];

  if (pooled !== null) {
    shapes.push({
      type: 'line',
      xref: 'x',
      yref: 'paper',
      x0: pooled,
      x1: pooled,
      y0: 0,
      y1: 1,
      line: {
        color: theme.colors.accent,
        width: 1.4,
        dash: 'dash',
      },
    });
    // Place pooled reference label in the open bottom-right corner clear of all bars & error bars.
    annotations.push({
      xref: 'paper',
      yref: 'paper',
      x: 0.99,
      y: 0.03,
      yanchor: 'bottom',
      xanchor: 'right',
      showarrow: false,
      bgcolor: hexToRgba(theme.colors.surface, 0.94),
      bordercolor: hexToRgba(theme.colors.accent, 0.4),
      borderwidth: 1,
      borderpad: 3,
      font: {
        family: theme.typography.fontSans,
        size: 10,
        color: theme.colors.accentText,
      },
      text: `┆ Pooled ${pooled.toFixed(2)}%`,
    });
  }

  const maxUpper = Math.max(
    arrayMax(
      rawRates.map((r, i) => r + (errPlus[i] ?? 0)),
      0,
    ),
    pooled ?? 0,
    25,
  );

  const layout: Partial<Layout> = {
    xaxis: {
      title: { text: 'Conversion (%)' },
      ticksuffix: '%',
      range: [0, Math.ceil(maxUpper * 1.08)],
      showgrid: true,
      griddash: 'dot',
    },
    yaxis: {
      autorange: 'reversed',
      showgrid: false,
    },
    margin: { l: 172, r: 18, t: 30, b: 38, pad: 4 },
    showlegend: true,
    shapes,
    annotations,
  };

  return { traces, layout };
}

function buildFunnelChart(
  merged: MergedCampaign[],
  overlay: CampaignsLensOverlay | null,
): { traces: Data[]; layout: Partial<Layout> } {
  const funnel = overlay?.funnel ?? null;
  const pooled = overlay?.pooled_rate_pct ?? null;
  const traces: Data[] = [];

  if (funnel) {
    traces.push(
      {
        type: 'scatter',
        mode: 'lines',
        name: '99.8% upper',
        x: funnel.n,
        y: funnel.hi998_pct,
        line: { color: theme.colors.borderStrong, width: 1.2, dash: 'dot' },
        hoverinfo: 'skip',
        showlegend: false,
      },
      {
        type: 'scatter',
        mode: 'lines',
        name: '99.8% bound',
        x: funnel.n,
        y: funnel.lo998_pct,
        fill: 'tonexty',
        fillcolor: hexToRgba(theme.colors.borderStrong, 0.16),
        line: { color: theme.colors.borderStrong, width: 1.2, dash: 'dot' },
        hoverinfo: 'skip',
        showlegend: true,
      },
      {
        type: 'scatter',
        mode: 'lines',
        name: '95% upper',
        x: funnel.n,
        y: funnel.hi95_pct,
        line: {
          color: hexToRgba(theme.colors.accent, 0.55),
          width: 1.4,
          dash: 'dash',
        },
        hoverinfo: 'skip',
        showlegend: false,
      },
      {
        type: 'scatter',
        mode: 'lines',
        name: '95% bound',
        x: funnel.n,
        y: funnel.lo95_pct,
        fill: 'tonexty',
        fillcolor: theme.colors.ciRibbonFill,
        line: {
          color: hexToRgba(theme.colors.accent, 0.55),
          width: 1.4,
          dash: 'dash',
        },
        hoverinfo: 'skip',
        showlegend: true,
      },
    );
  }

  const mirage = [...merged]
    .filter((m) => m.lens && m.lens.shrunk_rank - m.lens.raw_rank >= 3)
    .sort(
      (a, b) =>
        b.lens!.shrunk_rank -
        b.lens!.raw_rank -
        (a.lens!.shrunk_rank - a.lens!.raw_rank),
    )[0];
  const highlightMirage = Boolean(mirage && !mirage.lens?.significant);

  const nonSig = merged.filter((m) => !m.lens?.significant);
  const sig = merged.filter((m) => m.lens?.significant === true);

  if (nonSig.length > 0) {
    traces.push({
      type: 'scatter',
      mode: 'markers',
      name: 'Not significant (FDR)',
      x: nonSig.map((m) => m.row.sessions),
      y: nonSig.map((m) => m.row.conversion_pct),
      text: nonSig.map((m) => m.row.campaign_name),
      customdata: nonSig.map((m) => [
        m.row.channel,
        formatOptionalInt(m.row.orders),
        m.lens ? `${m.lens.shrunk_pct.toFixed(2)}%` : 'n/a',
        m.lens ? `#${m.lens.raw_rank} → #${m.lens.shrunk_rank}` : 'n/a',
        m.lens ? m.lens.q_value.toFixed(3) : 'n/a',
        formatOptionalRoi(m.row.roi),
      ]),
      marker: {
        symbol: 'circle',
        size: 8,
        color: theme.colors.chartPalette[1],
        line: { color: theme.colors.surface, width: 1.2 },
      },
      hovertemplate:
        '<b>%{text}</b> (%{customdata[0]})<br>Sessions (n): %{x:,} · Orders: %{customdata[1]} · ROI: %{customdata[5]}<br>Raw: %{y:.2f}% · Small-sample adjusted: %{customdata[2]}<br>Rank: %{customdata[3]} · BH q = %{customdata[4]}<extra></extra>',
    });
  }

  if (highlightMirage && mirage) {
    traces.push({
      type: 'scatter',
      mode: 'markers',
      name: 'Small-sample mirage',
      x: [mirage.row.sessions],
      y: [mirage.row.conversion_pct],
      text: [mirage.row.campaign_name],
      customdata: [
        [
          mirage.row.channel,
          formatOptionalInt(mirage.row.orders),
          mirage.lens ? `${mirage.lens.shrunk_pct.toFixed(2)}%` : 'n/a',
          mirage.lens
            ? `#${mirage.lens.raw_rank} → #${mirage.lens.shrunk_rank}`
            : 'n/a',
          mirage.lens ? mirage.lens.q_value.toFixed(3) : 'n/a',
          formatOptionalRoi(mirage.row.roi),
        ],
      ],
      marker: {
        symbol: 'circle',
        size: 10,
        color: theme.colors.warning,
        line: { color: theme.colors.surface, width: 1.5 },
      },
      showlegend: true,
      hovertemplate:
        '<b>%{text}</b> (%{customdata[0]})<br>Sessions (n): %{x:,} · Orders: %{customdata[1]} · ROI: %{customdata[5]}<br>Raw: %{y:.2f}% · Small-sample adjusted: %{customdata[2]}<br>Rank: %{customdata[3]} · BH q = %{customdata[4]}<extra></extra>',
    });
  }

  if (sig.length > 0) {
    traces.push({
      type: 'scatter',
      mode: 'markers',
      name: 'FDR Significant',
      x: sig.map((m) => m.row.sessions),
      y: sig.map((m) => m.row.conversion_pct),
      text: sig.map((m) => m.row.campaign_name),
      customdata: sig.map((m) => [
        m.row.channel,
        formatOptionalInt(m.row.orders),
        m.lens ? `${m.lens.shrunk_pct.toFixed(2)}%` : 'n/a',
        m.lens ? `#${m.lens.raw_rank} → #${m.lens.shrunk_rank}` : 'n/a',
        m.lens ? m.lens.q_value.toFixed(3) : 'n/a',
        formatOptionalRoi(m.row.roi),
      ]),
      marker: {
        symbol: 'star',
        size: 11,
        color: theme.colors.signal,
        line: { color: theme.colors.surface, width: 1.2 },
      },
      hovertemplate:
        '<b>%{text}</b> (%{customdata[0]})<br>Sessions (n): %{x:,} · Orders: %{customdata[1]} · ROI: %{customdata[5]}<br>Raw: %{y:.2f}% · Small-sample adjusted: %{customdata[2]}<br>Rank: %{customdata[3]} · BH q = %{customdata[4]} (Significant)<extra></extra>',
    });
  }

  const shapes: Partial<Shape>[] = [];
  const annotations: Partial<Annotation>[] = [];

  if (pooled !== null) {
    shapes.push({
      type: 'line',
      xref: 'paper',
      yref: 'y',
      x0: 0,
      x1: 1,
      y0: pooled,
      y1: pooled,
      line: { color: theme.colors.accent, width: 1.5, dash: 'solid' },
    });
    // Place pooled reference label in the open top-right corner clear of all dots and funnel curves.
    annotations.push({
      xref: 'paper',
      yref: 'paper',
      x: 0.99,
      y: 0.98,
      xanchor: 'right',
      yanchor: 'top',
      showarrow: false,
      bgcolor: hexToRgba(theme.colors.surface, 0.94),
      bordercolor: hexToRgba(theme.colors.accent, 0.4),
      borderwidth: 1,
      borderpad: 3,
      font: {
        family: theme.typography.fontSans,
        size: 10,
        color: theme.colors.accentText,
      },
      text: `— Pooled ${pooled.toFixed(2)}%`,
    });
  }

  // Only draw the mirage callout when the highlight trace is drawn.
  if (highlightMirage && mirage) {
    annotations.push({
      xref: 'x',
      yref: 'y',
      x: mirage.row.sessions,
      y: mirage.row.conversion_pct,
      // Up and to the right, above the control limits the point is read against.
      ax: 96,
      ay: -66,
      arrowcolor: theme.colors.warning,
      arrowhead: 2,
      arrowsize: 0.85,
      bgcolor: theme.colors.warningSubtle,
      bordercolor: theme.colors.warning,
      borderwidth: 1,
      borderpad: 3,
      font: {
        family: theme.typography.fontSans,
        size: 10,
        color: theme.colors.warning,
      },
      text: `${mirage.row.campaign_name} (n=${mirage.row.sessions}, ${mirage.row.conversion_pct.toFixed(1)}%)`,
    });
  }

  const maxY = Math.max(
    arrayMax(funnel?.hi998_pct ?? [], 0),
    arrayMax(
      merged.map((m) => m.row.conversion_pct),
      0,
    ),
    35,
  );
  const maxX = Math.max(
    arrayMax(funnel?.n ?? [], 0),
    arrayMax(
      merged.map((m) => m.row.sessions),
      0,
    ),
    100,
  );

  const layout: Partial<Layout> = {
    xaxis: {
      title: { text: 'Campaign Sessions (n)' },
      range: [0, Math.ceil(maxX * 1.06)],
      showgrid: true,
      griddash: 'dot',
    },
    yaxis: {
      title: { text: 'Conversion (%)' },
      ticksuffix: '%',
      range: [0, Math.ceil(maxY * 1.08)],
      showgrid: true,
      griddash: 'dot',
    },
    margin: { l: 50, r: 18, t: 32, b: 38, pad: 4 },
    showlegend: true,
    shapes,
    annotations,
  };

  return { traces, layout };
}

export function buildCampaignsLensChart(
  data: CampaignsChartData,
  overlay: CampaignsLensOverlay | null,
  mode: CampaignLensMode,
  showAll: boolean,
): {
  traces: Data[];
  layout: Partial<Layout>;
  totalCount: number;
  hasFunnel: boolean;
  hasAdjusted: boolean;
  hasAdjustedRevenue: boolean;
} {
  const merged = mergeCampaigns(data, overlay);
  const hasFunnel = Boolean(overlay?.funnel);
  const hasAdjusted = hasAdjustedRates(merged);
  const hasRevenue = hasAdjustedRevenue(merged);
  const effectiveMode = effectiveCampaignMode(mode, hasFunnel, hasAdjusted, hasRevenue);

  const result =
    effectiveMode === 'funnel'
      ? buildFunnelChart(merged, overlay)
      : effectiveMode === 'revenue'
        ? buildRevenueChart(merged, showAll)
        : hasAdjusted
          ? buildAdjustedChart(merged, overlay, showAll)
          : buildShrinkageChart(merged, overlay, showAll);

  return {
    ...result,
    totalCount: merged.length,
    hasFunnel,
    hasAdjusted,
    hasAdjustedRevenue: hasRevenue,
  };
}

/** The mode a request can actually draw: funnel needs limits, revenue the per-session figures. */
export function effectiveCampaignMode(
  mode: CampaignLensMode,
  hasFunnel: boolean,
  hasAdjusted: boolean,
  hasRevenue: boolean = hasAdjusted,
): CampaignLensMode {
  if (mode === 'funnel') return hasFunnel ? 'funnel' : 'shrinkage';
  if (mode === 'revenue') return hasRevenue ? 'revenue' : 'shrinkage';
  return 'shrinkage';
}

type AdjustedCampaign = MergedCampaign & {
  lens: CampaignLensRow & {
    adjusted_pct: number;
    cred_low_pct: number;
    cred_high_pct: number;
    adjusted_rank: number;
    rank_low: number;
    rank_high: number;
  };
};

function isAdjusted(m: MergedCampaign): m is AdjustedCampaign {
  const l = m.lens;
  return Boolean(
    l &&
      l.adjusted_pct !== null &&
      l.cred_low_pct !== null &&
      l.cred_high_pct !== null &&
      l.adjusted_rank !== null &&
      l.rank_low !== null &&
      l.rank_high !== null,
  );
}

export function hasAdjustedRates(merged: MergedCampaign[]): boolean {
  return merged.length > 0 && merged.every(isAdjusted);
}

/** True when the API sent the small-sample adjusted revenue per session (it needs 2+ orders). */
export function hasAdjustedRevenue(merged: MergedCampaign[]): boolean {
  return merged.some((m) => m.lens?.revenue_per_session_adjusted != null);
}

/** "rank 1–6", or "rank 3" when the interval is a single rank. */
export function formatRankInterval(low: number, high: number): string {
  return low === high ? `rank ${low}` : `rank ${low}–${high}`;
}

/**
 * Campaigns sorted by the within-channel adjusted rate, each with its credible interval and
 * rank interval, beside the raw rate (stats-audit D10).
 */
function buildAdjustedChart(
  merged: MergedCampaign[],
  overlay: CampaignsLensOverlay | null,
  showAll: boolean,
): { traces: Data[]; layout: Partial<Layout> } {
  const ranked = merged
    .filter(isAdjusted)
    .sort((a, b) => a.lens.adjusted_rank - b.lens.adjusted_rank);
  const visible = showAll ? ranked : ranked.slice(0, 10);
  const labels = visible.map(
    ({ row, lens }) =>
      `${row.campaign_name} (${formatRankInterval(lens.rank_low, lens.rank_high)})`,
  );
  const customdata = visible.map(({ row, lens }) => [
    row.channel,
    `${lens.cred_low_pct.toFixed(1)}%–${lens.cred_high_pct.toFixed(1)}%`,
    formatRankInterval(lens.rank_low, lens.rank_high),
    row.sessions.toLocaleString(),
    `${row.conversion_pct.toFixed(1)}%`,
    `${lens.ci_low.toFixed(1)}%–${lens.ci_high.toFixed(1)}%`,
    lens.revenue_per_session !== null ? `$${lens.revenue_per_session.toFixed(2)}` : 'n/a',
  ]);

  const traces: Data[] = [
    {
      type: 'scatter',
      mode: 'markers',
      name: 'Raw rate',
      y: labels,
      x: visible.map(({ row }) => row.conversion_pct),
      customdata,
      marker: {
        symbol: 'circle-open',
        size: 8,
        color: theme.colors.raw,
        line: { width: 1.6, color: theme.colors.raw },
      },
      hovertemplate:
        '<b>%{y}</b> (%{customdata[0]})<br>Raw %{customdata[4]} (95% CI %{customdata[5]}) on %{customdata[3]} sessions<extra></extra>',
    },
    {
      type: 'scatter',
      mode: 'markers',
      name: 'Small-sample adjusted (95% credible interval)',
      y: labels,
      x: visible.map(({ lens }) => lens.adjusted_pct),
      customdata,
      marker: { symbol: 'diamond', size: 9, color: theme.colors.adjusted },
      error_x: {
        type: 'data',
        symmetric: false,
        array: visible.map(({ lens }) => Math.max(0, lens.cred_high_pct - lens.adjusted_pct)),
        arrayminus: visible.map(({ lens }) => Math.max(0, lens.adjusted_pct - lens.cred_low_pct)),
        color: theme.colors.adjusted,
        thickness: 1.5,
        width: 3,
      },
      hovertemplate:
        '<b>%{y}</b> (%{customdata[0]})<br>Small-sample adjusted %{x:.1f}% (95% credible interval %{customdata[1]})<br>%{customdata[2]} of ' +
        `${ranked.length}` +
        ' · revenue per session %{customdata[6]}<extra></extra>',
    },
  ];

  const shapes: Partial<Shape>[] = [];
  const pooled = overlay?.pooled_rate_pct ?? null;
  if (pooled !== null) {
    shapes.push({
      type: 'line',
      xref: 'x',
      yref: 'paper',
      x0: pooled,
      x1: pooled,
      y0: 0,
      y1: 1,
      line: { color: theme.colors.borderStrong, width: 1.2, dash: 'dot' },
    });
  }
  const xs = visible.flatMap(({ row, lens }) => [
    row.conversion_pct,
    lens.cred_low_pct,
    lens.cred_high_pct,
  ]);
  const layout: Partial<Layout> = {
    xaxis: {
      title: { text: 'Conversion (%)' },
      ticksuffix: '%',
      range: [
        Math.max(0, Math.floor(arrayMin(xs, 0) - 1)),
        Math.ceil(arrayMax(xs, 20) + 1),
      ],
      showgrid: true,
      griddash: 'dot',
    },
    yaxis: { autorange: 'reversed', showgrid: false, automargin: true },
    margin: { l: 190, r: 18, t: 30, b: 38, pad: 4 },
    showlegend: true,
    shapes,
  };
  return { traces, layout };
}

/** Campaigns ranked by revenue per session, a second view of "best" (stats-audit D10). */
function buildRevenueChart(
  merged: MergedCampaign[],
  showAll: boolean,
): { traces: Data[]; layout: Partial<Layout> } {
  // Ranked by the small-sample adjusted figure; campaigns too small to rank sink to the end,
  // greyed, so the default view can never put a handful of sessions on top.
  const withRevenue = merged.filter((m) => m.lens?.revenue_per_session != null);
  const isRanked = (m: MergedCampaign) => m.lens?.revenue_per_session_rank != null;
  const adjustedOf = (m: MergedCampaign) =>
    m.lens?.revenue_per_session_adjusted ?? m.lens?.revenue_per_session ?? 0;
  const ordered = [...withRevenue].sort((a, b) => {
    if (isRanked(a) !== isRanked(b)) return isRanked(a) ? -1 : 1;
    if (isRanked(a)) return a.lens!.revenue_per_session_rank! - b.lens!.revenue_per_session_rank!;
    return adjustedOf(b) - adjustedOf(a);
  });
  const visible = showAll ? ordered : ordered.slice(0, 10);
  const labels = visible.map((m) => {
    const lens = m.lens!;
    if (!isRanked(m)) return `${m.row.campaign_name} (too few sessions to rank)`;
    return lens.revenue_rank_low != null && lens.revenue_rank_high != null
      ? `${m.row.campaign_name} (${formatRankInterval(lens.revenue_rank_low, lens.revenue_rank_high)})`
      : `${m.row.campaign_name} (#${lens.revenue_per_session_rank})`;
  });
  const usd = (v: number | null | undefined) => (v == null ? 'n/a' : `$${v.toFixed(2)}`);
  const customdata = visible.map(({ row, lens }) => [
    row.channel,
    row.sessions.toLocaleString(),
    usd(lens!.revenue_per_session),
    `${usd(lens!.revenue_per_session_cred_low)}–${usd(lens!.revenue_per_session_cred_high)}`,
    lens!.revenue_per_session_rank == null
      ? 'too few sessions to rank'
      : 'ranked by the adjusted figure',
  ]);
  const hasInterval = (m: MergedCampaign) =>
    m.lens?.revenue_per_session_adjusted != null &&
    m.lens.revenue_per_session_cred_low != null &&
    m.lens.revenue_per_session_cred_high != null;
  const spread = (m: MergedCampaign, side: 'high' | 'low') => {
    if (!hasInterval(m)) return 0;
    const lens = m.lens!;
    return side === 'high'
      ? Math.max(0, lens.revenue_per_session_cred_high! - lens.revenue_per_session_adjusted!)
      : Math.max(0, lens.revenue_per_session_adjusted! - lens.revenue_per_session_cred_low!);
  };

  const traces: Data[] = [
    {
      type: 'scatter',
      mode: 'markers',
      name: 'Raw revenue per session',
      y: labels,
      x: visible.map(({ lens }) => lens!.revenue_per_session!),
      customdata,
      marker: {
        symbol: 'circle-open',
        size: 8,
        color: theme.colors.raw,
        line: { width: 1.6, color: theme.colors.raw },
      },
      hovertemplate:
        '<b>%{y}</b> (%{customdata[0]})<br>Raw %{customdata[2]} per session on %{customdata[1]} sessions<extra></extra>',
    },
  ];
  // Ranked campaigns in the adjusted colour; the ones too small to rank in grey, whisker too.
  for (const ranked of [true, false]) {
    const pick = (m: MergedCampaign) => isRanked(m) === ranked && hasInterval(m);
    if (!visible.some(pick)) continue;
    const color = ranked ? theme.colors.adjusted : theme.colors.neutral;
    traces.push({
      type: 'scatter',
      mode: 'markers',
      name: ranked
        ? 'Small-sample adjusted (95% credible interval)'
        : 'Too few sessions to rank (adjusted, 95% credible interval)',
      y: labels,
      x: visible.map((m) => (pick(m) ? m.lens!.revenue_per_session_adjusted : null)),
      customdata,
      marker: { symbol: 'diamond', size: 9, color },
      error_x: {
        type: 'data',
        symmetric: false,
        array: visible.map((m) => (pick(m) ? spread(m, 'high') : 0)),
        arrayminus: visible.map((m) => (pick(m) ? spread(m, 'low') : 0)),
        color,
        thickness: 1.5,
        width: 3,
      },
      hovertemplate:
        '<b>%{y}</b> (%{customdata[0]})<br>Small-sample adjusted $%{x:.2f} per session (95% credible interval %{customdata[3]})<br>%{customdata[4]}<extra></extra>',
    });
  }
  const layout: Partial<Layout> = {
    xaxis: {
      title: { text: 'Revenue per session (USD)' },
      tickprefix: '$',
      rangemode: 'tozero',
      showgrid: true,
      griddash: 'dot',
    },
    yaxis: { autorange: 'reversed', showgrid: false, automargin: true },
    margin: { l: 236, r: 18, t: 30, b: 38, pad: 4 },
    showlegend: true,
  };
  return { traces, layout };
}

/* -------------------------------------------------------------------------- */
/* 4. AOV & Promo Statistical Lens chart builder                              */
/* -------------------------------------------------------------------------- */

export interface QuarterComputedSummary {
  period: string;
  fullSkew: number | null;
  activeSkew: number | null;
  tailDominated: boolean;
  full: ComputedDistribution;
  active: ComputedDistribution;
  wholesale: number[];
  wholesaleActive: number[];
}

function isTailDominated(sorted: number[], skew: number | null): boolean {
  const n = sorted.length;
  if (n < 30 || skew === null || Math.abs(skew) <= 2) return false;
  const drop = Math.max(1, Math.ceil(0.005 * n - 1e-9));
  if (n - drop < 3) return false;
  const body = skew >= 0 ? sorted.slice(0, n - drop) : sorted.slice(drop);
  const bodySkew = computeSampleSkewness(body);
  return bodySkew !== null && Math.abs(bodySkew) < 0.5 * Math.abs(skew);
}

interface AovOverlayExtras {
  serverSegment: AovSegment | null;
  tailDominatedByPeriod: Map<string, boolean>;
  wholesaleByPeriod: Map<string, number[]> | null;
}

function extractAovOverlayExtras(rawOverlay: unknown): AovOverlayExtras {
  const tailDominatedByPeriod = new Map<string, boolean>();
  if (!rawOverlay || typeof rawOverlay !== 'object') {
    return { serverSegment: null, tailDominatedByPeriod, wholesaleByPeriod: null };
  }
  const raw = rawOverlay as Record<string, unknown>;
  const serverSegment: AovSegment | null =
    raw.segment === 'all' || raw.segment === 'retail' || raw.segment === 'wholesale'
      ? raw.segment
      : null;

  if (Array.isArray(raw.distributions)) {
    for (const item of raw.distributions) {
      if (
        item &&
        typeof item === 'object' &&
        typeof (item as Record<string, unknown>).period === 'string' &&
        typeof (item as Record<string, unknown>).tail_dominated === 'boolean'
      ) {
        tailDominatedByPeriod.set(
          (item as Record<string, unknown>).period as string,
          (item as Record<string, unknown>).tail_dominated as boolean,
        );
      }
    }
  }

  let wholesaleByPeriod: Map<string, number[]> | null = null;
  if (raw.wholesale_by_period && typeof raw.wholesale_by_period === 'object') {
    const map = new Map<string, number[]>();
    for (const [period, vals] of Object.entries(
      raw.wholesale_by_period as Record<string, unknown>,
    )) {
      if (Array.isArray(vals)) {
        map.set(
          period,
          vals.filter((v): v is number => typeof v === 'number' && Number.isFinite(v)),
        );
      }
    }
    if (map.size > 0) {
      wholesaleByPeriod = map;
    }
  }

  return { serverSegment, tailDominatedByPeriod, wholesaleByPeriod };
}

function matchWholesaleByQuarter(
  distributions: AovLensOverlay['distributions'],
  wholesaleValues: number[],
): Map<string, number[]> {
  const byPeriod = new Map<string, number[]>();
  for (const dist of distributions) {
    byPeriod.set(dist.period, []);
  }
  if (distributions.length === 0 || wholesaleValues.length === 0) {
    return byPeriod;
  }

  for (const wv of wholesaleValues) {
    let matchedPeriod: string | null = null;
    for (const dist of distributions) {
      if (dist.values.some((v) => Math.abs(v - wv) <= 0.02)) {
        matchedPeriod = dist.period;
        break;
      }
    }
    if (matchedPeriod !== null) {
      byPeriod.get(matchedPeriod)?.push(wv);
    }
  }
  return byPeriod;
}

function subtractMatchedValues(sorted: number[], toRemove: number[]): number[] {
  if (toRemove.length === 0) return sorted;
  const remaining = [...sorted];
  for (const target of toRemove) {
    const idx = remaining.findIndex((v) => Math.abs(v - target) <= 0.02);
    if (idx !== -1) {
      remaining.splice(idx, 1);
    }
  }
  return remaining;
}

function summarizeSortedValues(
  sorted: number[],
  totalCount: number,
  p99: number,
): ComputedDistribution {
  if (sorted.length === 0) {
    return {
      values: [],
      mean: 0,
      median: 0,
      skew: null,
      count: 0,
      excludedCount: totalCount,
      p99,
    };
  }
  let sum = 0;
  for (let i = 0; i < sorted.length; i += 1) sum += sorted[i];
  return {
    values: sorted,
    mean: sum / sorted.length,
    median: quantileSorted(sorted, 0.5),
    skew: computeSampleSkewness(sorted),
    count: sorted.length,
    excludedCount: totalCount - sorted.length,
    p99,
  };
}

export function computeAovQuarterSummaries(
  overlay: AovLensOverlay | null,
  segment: AovSegment,
  rawOverlay?: unknown,
): QuarterComputedSummary[] {
  if (!overlay || overlay.distributions.length === 0) return [];
  const extras = extractAovOverlayExtras(rawOverlay);
  const wholesaleMap =
    extras.wholesaleByPeriod ??
    matchWholesaleByQuarter(overlay.distributions, overlay.wholesale_values);
  const alreadyFilteredByServer = extras.serverSegment === segment;

  const out: QuarterComputedSummary[] = [];
  for (const dist of overlay.distributions) {
    const sorted = [...dist.values].sort((a, b) => a - b);
    const p99 = quantileSorted(sorted, 0.99);
    const full = summarizeSortedValues(sorted, sorted.length, p99);
    const wholesale = [...(wholesaleMap.get(dist.period) ?? [])].sort(
      (a, b) => a - b,
    );

    let active: ComputedDistribution;
    let wholesaleActive: number[];
    let activeSkew: number | null;
    let tailDominated: boolean;

    if (alreadyFilteredByServer || segment === 'all') {
      active = full;
      wholesaleActive = segment === 'retail' ? [] : wholesale;
      activeSkew = dist.skew ?? full.skew;
      const serverTail = extras.tailDominatedByPeriod.get(dist.period);
      tailDominated =
        serverTail !== undefined
          ? serverTail
          : isTailDominated(active.values, activeSkew);
    } else if (segment === 'retail') {
      const retailValues = subtractMatchedValues(sorted, wholesale);
      active = summarizeSortedValues(retailValues, sorted.length, p99);
      wholesaleActive = [];
      activeSkew = active.skew;
      tailDominated = isTailDominated(active.values, activeSkew);
    } else {
      // Client-side wholesale filter (used in mock mode when server isn't queried)
      if (wholesale.length === 0) continue;
      active = summarizeSortedValues(wholesale, sorted.length, p99);
      wholesaleActive = wholesale;
      activeSkew = active.skew;
      tailDominated = isTailDominated(active.values, activeSkew);
    }

    const fullSkew = dist.skew ?? full.skew;

    out.push({
      period: dist.period,
      fullSkew,
      activeSkew,
      tailDominated,
      full,
      active,
      wholesale,
      wholesaleActive,
    });
  }
  return out;
}

export function computeNaivePromoMarginDiff(data: AovChartData): {
  diff: number;
  promoGroup: string;
  baseGroup: string;
  promoMargin: number;
  baseMargin: number;
  promoLtv: number;
  baseLtv: number;
} | null {
  if (data.promo.length < 2) return null;
  const promoRow =
    data.promo.find((r) => !/no\s*promo|none|control/i.test(r.group)) ??
    data.promo[0];
  const baseRow =
    data.promo.find((r) => r !== promoRow) ?? data.promo[data.promo.length - 1];
  if (
    !promoRow ||
    !baseRow ||
    promoRow.mean_net_margin === null ||
    baseRow.mean_net_margin === null
  ) {
    return null;
  }
  return {
    diff: promoRow.mean_net_margin - baseRow.mean_net_margin,
    promoGroup: promoRow.group,
    baseGroup: baseRow.group,
    promoMargin: promoRow.mean_net_margin,
    baseMargin: baseRow.mean_net_margin,
    promoLtv: promoRow.mean_ltv,
    baseLtv: baseRow.mean_ltv,
  };
}

const LOG_USD_TICKS: readonly { val: number; label: string }[] = [
  { val: 10, label: '$10' },
  { val: 20, label: '$20' },
  { val: 50, label: '$50' },
  { val: 100, label: '$100' },
  { val: 200, label: '$200' },
  { val: 500, label: '$500' },
  { val: 1000, label: '$1k' },
  { val: 2000, label: '$2k' },
  { val: 5000, label: '$5k' },
  { val: 10000, label: '$10k' },
  { val: 20000, label: '$20k' },
  { val: 50000, label: '$50k' },
];

function buildLogUsdTicks(minVal: number, maxVal: number): {
  tickvals: number[];
  ticktext: string[];
} {
  const lo = Math.max(1, minVal * 0.8);
  const hi = Math.max(lo * 10, maxVal * 1.2);
  const matching = LOG_USD_TICKS.filter((t) => t.val >= lo && t.val <= hi);
  const chosen = matching.length >= 3 ? matching : LOG_USD_TICKS.slice(1, 10);
  return {
    tickvals: chosen.map((t) => t.val),
    ticktext: chosen.map((t) => t.label),
  };
}

export function buildAovLensChart(
  data: AovChartData,
  overlay: AovLensOverlay | null,
  view: 'quarters' | 'promo',
  segment: AovSegment,
  precomputedSummaries?: QuarterComputedSummary[],
): {
  traces: Data[];
  layout: Partial<Layout>;
  summaryNote: string | null;
  subtitle: string;
  hasDistributionOverlay: boolean;
  hasPromoOverlay: boolean;
} {
  if (view === 'promo') {
    const adjusted = overlay?.promo_adjusted ?? null;
    const naive = computeNaivePromoMarginDiff(data);

    if (!adjusted || !naive) {
      return {
        traces: [],
        layout: {},
        summaryNote: null,
        subtitle: 'Bars: lifetime revenue per customer (LTV), by promo segment',
        hasDistributionOverlay: false,
        hasPromoOverlay: false,
      };
    }

    const categories = ['Naive (group mean difference)', 'Adjusted (OLS)'];
    const estimates = [naive.diff, adjusted.estimate];
    const errPlus = [0, Math.max(0, adjusted.ci_high - adjusted.estimate)];
    const errMinus = [0, Math.max(0, adjusted.estimate - adjusted.ci_low)];

    const traces: Data[] = [
      {
        type: 'bar',
        orientation: 'h',
        name: 'Association with Net Margin ($/order)',
        y: categories,
        x: estimates,
        width: 0.44,
        marker: {
          color: [
            hexToRgba(theme.colors.warning, 0.78),
            hexToRgba(theme.colors.critical, 0.85),
          ],
          line: {
            color: [theme.colors.warning, theme.colors.critical],
            width: 1.25,
          },
        },
        error_x: {
          type: 'data',
          symmetric: false,
          array: errPlus,
          arrayminus: errMinus,
          visible: true,
          color: theme.colors.textPrimary,
          thickness: 1.75,
          width: 4,
        },
        customdata: [
          [
            formatSignedUsd(naive.diff),
            `${naive.promoGroup} $${naive.promoMargin.toFixed(2)} vs ${naive.baseGroup} $${naive.baseMargin.toFixed(2)}`,
            'Unadjusted group mean difference',
          ],
          [
            formatSignedUsd(adjusted.estimate),
            `95% CI [${formatSignedUsd(adjusted.ci_low)}, ${formatSignedUsd(adjusted.ci_high)}]`,
            `${formatPValue(adjusted.p_value)} · adjusted OLS association`,
          ],
        ],
        hovertemplate:
          '<b>%{y}</b><br>Net Margin difference: %{customdata[0]} / order<br>%{customdata[1]}<br>%{customdata[2]}<extra></extra>',
      },
    ];

    const minX = Math.min(0, naive.diff, adjusted.ci_low) - 6;
    const maxX = Math.max(0, naive.diff, adjusted.ci_high) + 8;

    const shapes: Partial<Shape>[] = [
      {
        type: 'line',
        xref: 'x',
        yref: 'paper',
        x0: 0,
        x1: 0,
        y0: 0,
        y1: 1,
        line: {
          color: theme.colors.textPrimary,
          width: 1.5,
          dash: 'dash',
        },
      },
    ];

    const annotations: Partial<Annotation>[] = [
      {
        xref: 'x',
        yref: 'y',
        x: naive.diff,
        y: categories[0],
        xanchor: naive.diff >= 0 ? 'left' : 'right',
        xshift: naive.diff >= 0 ? 8 : -8,
        showarrow: false,
        font: {
          family: theme.typography.fontSans,
          size: 11,
          color: theme.colors.warning,
        },
        text: `<b>${formatSignedUsd(naive.diff)}</b>`,
      },
      {
        xref: 'x',
        yref: 'y',
        x: adjusted.ci_low,
        y: categories[1],
        xanchor: 'right',
        xshift: -8,
        showarrow: false,
        font: {
          family: theme.typography.fontSans,
          size: 11,
          color: theme.colors.critical,
        },
        text: `<b>${formatSignedUsd(adjusted.estimate)}</b>`,
      },
      {
        xref: 'x',
        yref: 'paper',
        x: 0,
        y: 1.03,
        yanchor: 'bottom',
        xanchor: 'center',
        showarrow: false,
        font: {
          family: theme.typography.fontSans,
          size: 10,
          color: theme.colors.textMuted,
        },
        text: 'No difference ($0)',
      },
    ];

    return {
      traces,
      layout: {
        xaxis: {
          title: { text: 'Promo Association with Net Margin ($ / order)' },
          tickformat: '$,.0f',
          range: [Math.floor(minX - 18), Math.ceil(maxX + 10)],
          showgrid: true,
          griddash: 'dot',
          zeroline: false,
        },
        yaxis: {
          autorange: 'reversed',
          showgrid: false,
        },
        margin: { l: 192, r: 22, t: 30, b: 38, pad: 4 },
        showlegend: false,
        shapes,
        annotations,
      },
      summaryNote: `Naive ${formatSignedUsd(naive.diff)} → Adjusted ${formatSignedUsd(adjusted.estimate)}`,
      subtitle: 'Promo association with net margin per order: raw difference vs. adjusted (OLS)',
      hasDistributionOverlay: false,
      hasPromoOverlay: true,
    };
  }

  const summaries =
    precomputedSummaries ?? computeAovQuarterSummaries(overlay, segment);
  if (summaries.length === 0) {
    return {
      traces: [],
      layout: {},
      summaryNote: null,
      subtitle: 'Quarterly order value distribution',
      hasDistributionOverlay: false,
      hasPromoOverlay: false,
    };
  }

  const traces: Data[] = [];
  const hasVisibleWholesale =
    segment !== 'retail' &&
    summaries.some((s) => s.wholesaleActive.length > 0);
  const useLogScale = segment === 'all' && hasVisibleWholesale;

  if (segment === 'wholesale') {
    for (const [idx, summary] of summaries.entries()) {
      const color =
        idx === 0 ? theme.colors.chartPalette[0] : theme.colors.chartPalette[1];
      traces.push({
        type: 'box',
        name: `${summary.period} wholesale`,
        x: summary.active.values.map(() => summary.period),
        y: summary.active.values,
        boxpoints: 'all',
        jitter: 0.25,
        pointpos: 0,
        marker: {
          symbol: 'diamond',
          size: 9,
          color: theme.colors.critical,
          line: { color: theme.colors.surface, width: 1.2 },
        },
        line: { color, width: 1.5 },
        fillcolor: hexToRgba(color, 0.14),
        hovertemplate: '<b>Wholesale order (%{x})</b><br>Order value: $%{y:,.2f}<extra></extra>',
        showlegend: false,
      });
    }
  } else {
    for (const [idx, summary] of summaries.entries()) {
      const color =
        idx === 0 ? theme.colors.chartPalette[4] : theme.colors.chartPalette[0];

      const violinValues = useLogScale
        ? summary.active.values.filter((v) => v <= summary.full.p99 * 2.5)
        : summary.active.values;

      traces.push({
        type: 'violin',
        name: summary.period,
        x: violinValues.map(() => summary.period),
        y: violinValues,
        spanmode: 'hard',
        points: false,
        box: {
          visible: true,
          fillcolor: theme.colors.surface,
          line: { color: theme.colors.textPrimary, width: 1.25 },
        },
        meanline: {
          visible: !useLogScale,
          color: theme.colors.accent,
          width: 2,
        },
        line: { color, width: 1.5 },
        fillcolor: hexToRgba(color, 0.24),
        hoveron: 'violins+kde',
        showlegend: false,
      });
    }
  }

  const meanTraceName =
    segment === 'retail'
      ? 'Mean (retail orders)'
      : segment === 'wholesale'
        ? 'Mean (wholesale orders)'
        : 'Mean (all orders)';

  traces.push({
    type: 'scatter',
    mode: 'markers',
    name: meanTraceName,
    x: summaries.map((s) => s.period),
    y: summaries.map((s) => s.active.mean),
    customdata: summaries.map((s) => [
      s.active.median,
      s.active.count,
      formatSigFigs(s.activeSkew, 3),
    ]),
    marker: {
      symbol: 'diamond',
      size: 9,
      color: theme.colors.accent,
      line: { color: theme.colors.surface, width: 1.4 },
    },
    hovertemplate:
      '<b>%{x}</b><br>Mean: $%{y:,.2f}<br>Median: $%{customdata[0]:,.2f}<br>n = %{customdata[1]:,} · Skew γ₁ = %{customdata[2]}<extra></extra>',
  });

  const wholesaleX: string[] = [];
  const wholesaleY: number[] = [];
  if (segment === 'all') {
    for (const summary of summaries) {
      for (const val of summary.wholesaleActive) {
        wholesaleX.push(summary.period);
        wholesaleY.push(val);
      }
    }
  }

  if (wholesaleY.length > 0) {
    traces.push({
      type: 'scatter',
      mode: 'markers',
      name: `Wholesale segment (${wholesaleY.length})`,
      x: wholesaleX,
      y: wholesaleY,
      marker: {
        symbol: 'diamond-open-dot',
        size: 8,
        color: theme.colors.critical,
        line: { color: theme.colors.critical, width: 1.75 },
      },
      hovertemplate:
        '<b>Wholesale order (%{x})</b><br>Order value: $%{y:,.2f}<extra></extra>',
    });
  }

  let summaryNote: string | null = null;
  if (summaries.length >= 2) {
    const first = summaries[0];
    const last = summaries[summaries.length - 1];
    if (first.active.mean > 0 && first.active.median > 0) {
      const meanDelta =
        ((last.active.mean - first.active.mean) / first.active.mean) * 100;
      const medianDelta =
        ((last.active.median - first.active.median) / first.active.median) * 100;
      const prefix =
        segment === 'retail'
          ? 'Retail: '
          : segment === 'wholesale'
            ? 'Wholesale: '
            : '';
      summaryNote = `${prefix}Mean ${formatSignedPct(meanDelta)} · Median ${formatSignedPct(medianDelta)}`;
    }
  } else if (summaries.length === 1) {
    const only = summaries[0];
    summaryNote = `${segment === 'wholesale' ? 'Wholesale' : 'Retail'} (${only.period}): ${only.active.count.toLocaleString()} orders · Mean $${Math.round(only.active.mean).toLocaleString()}`;
  }

  const annotations: Partial<Annotation>[] = [];

  if (useLogScale && wholesaleY.length > 0) {
    const maxW = arrayMax(wholesaleY, 0);
    const minW = arrayMin(wholesaleY, maxW);
    const midLogY = (Math.log10(minW) + Math.log10(maxW)) / 2;
    annotations.push({
      xref: 'x',
      yref: 'y',
      x: wholesaleX[wholesaleX.length - 1],
      y: midLogY,
      ax: -124,
      ay: 0,
      arrowcolor: theme.colors.critical,
      arrowhead: 2,
      arrowsize: 0.85,
      bgcolor: theme.colors.criticalSubtle,
      bordercolor: theme.colors.critical,
      borderwidth: 1,
      borderpad: 3,
      font: {
        family: theme.typography.fontSans,
        size: 10,
        color: theme.colors.critical,
      },
      text:
        wholesaleY.length === 1
          ? `1 wholesale order ($${(maxW / 1000).toFixed(1)}k)`
          : `${wholesaleY.length} wholesale ($${(minW / 1000).toFixed(1)}k–$${(maxW / 1000).toFixed(1)}k)`,
    });
  }

  let maxVisible = 150;
  let minPositive = Infinity;
  for (const s of summaries) {
    const sMax = arrayMax(s.active.values, 0);
    if (sMax > maxVisible) maxVisible = sMax;
    const sMin = arrayMin(s.active.values, Infinity);
    if (sMin > 0 && sMin < minPositive) minPositive = sMin;
  }
  const maxAll = Math.max(maxVisible, arrayMax(wholesaleY, 0));
  const logTicks = buildLogUsdTicks(
    Number.isFinite(minPositive) ? minPositive : 20,
    maxAll,
  );

  const layout: Partial<Layout> = {
    datarevision: segment,
    yaxis: useLogScale
      ? {
          title: { text: 'Order Value ($, log scale)', standoff: 12 },
          type: 'log',
          tickmode: 'array',
          tickvals: logTicks.tickvals,
          ticktext: logTicks.ticktext,
          showgrid: true,
          griddash: 'dot',
        }
      : {
          title: { text: 'Order Value ($)' },
          type: 'linear',
          tickprefix: '$',
          range: [0, Math.ceil(maxVisible * 1.12)],
          showgrid: true,
          griddash: 'dot',
        },
    xaxis: {
      showgrid: false,
      tickmode: 'array',
      tickvals: summaries.map((q) => q.period),
      ticktext: summaries.map(
        (q) =>
          `${q.period}<br><b>Mean $${q.active.mean.toLocaleString('en-US', {
            minimumFractionDigits: 2,
            maximumFractionDigits: 2,
          })}</b>`,
      ),
    },
    violinmode: 'overlay',
    margin: { l: 64, r: 24, t: 30, b: 52, pad: 4 },
    showlegend: true,
    annotations,
  };

  const subtitle =
    segment === 'retail'
      ? 'Retail order value distributions (wholesale segment separated)'
      : segment === 'wholesale'
        ? 'Wholesale segment order values (separated from retail)'
        : 'Order value distributions with the wholesale segment marked separately';

  return {
    traces,
    layout,
    summaryNote,
    subtitle,
    hasDistributionOverlay: true,
    hasPromoOverlay: false,
  };
}
