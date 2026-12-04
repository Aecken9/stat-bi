import type { Annotation, Data, Layout, Shape } from 'plotly.js';
import { theme } from '../theme';
import { hexToRgba } from './layout';
import {
  computeDistributionStats,
  formatPValue,
  formatSignedPct,
  formatSignedPp,
  formatSignedUsd,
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

export type CampaignLensMode = 'shrinkage' | 'funnel';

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
      ? 'latency'
      : cp.metric.replace(/_(ms|pct)$/i, '').replace(/_/g, ' ');
  const devicePrefix = cp.device
    ? `${cp.device.charAt(0).toUpperCase()}${cp.device.slice(1)} `
    : '';
  return `▲ ${devicePrefix}${metricName} ${sign}${unitStr} (${formatShortDate(cp.date)})`;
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

export function buildTrendLensChart(
  data: TrendChartData,
  overlay: TrendLensOverlay | null,
): {
  traces: Data[];
  layout: Partial<Layout>;
} {
  const points = data.points;
  const periods = points.map((p) => p.period);
  const conversion = points.map((p) => p.conversion_pct);
  const sessions = points.map((p) => p.sessions);

  const ciByPeriod = new Map(
    (overlay?.conversion_ci ?? []).map((entry) => [entry.period, entry]),
  );

  const traces: Data[] = [
    {
      type: 'bar',
      name: 'Sessions',
      x: periods,
      y: sessions,
      yaxis: 'y',
      opacity: 0.28,
      marker: { color: theme.colors.borderStrong },
      hovertemplate: '<b>%{x}</b><br>Sessions: %{y:,}<extra></extra>',
    },
  ];

  // Add 95% Wilson CI ribbon behind the conversion line on y2.
  const ciRows = overlay?.conversion_ci ?? [];
  if (ciRows.length >= 2) {
    const ciPeriods = ciRows.map((c) => c.period);
    const ciHigh = ciRows.map((c) => c.ci_high);
    const ciLow = ciRows.map((c) => c.ci_low);

    traces.push(
      {
        type: 'scatter',
        mode: 'lines',
        name: '95% CI upper',
        x: ciPeriods,
        y: ciHigh,
        yaxis: 'y2',
        line: { width: 0, color: theme.colors.transparent },
        hoverinfo: 'skip',
        showlegend: false,
      },
      {
        type: 'scatter',
        mode: 'lines',
        name: '95% Wilson CI',
        x: ciPeriods,
        y: ciLow,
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
      p.orders,
      p.revenue,
      p.aov,
      ci ? ci.ci_low : p.conversion_pct,
      ci ? ci.ci_high : p.conversion_pct,
      p.sessions,
    ];
  });

  traces.push({
    type: 'scatter',
    mode: 'lines+markers',
    name: 'Conversion Rate',
    x: periods,
    y: conversion,
    yaxis: 'y2',
    customdata,
    line: { color: theme.colors.chartPalette[0], width: 2.5 },
    marker: { color: theme.colors.chartPalette[0], size: 6 },
    hovertemplate: hasCiForPoints
      ? '<b>%{x}</b><br>Conversion: %{y:.2f}%<br>95% Wilson CI: [%{customdata[3]:.2f}%, %{customdata[4]:.2f}%]<br>Orders / Sessions: %{customdata[0]:,} / %{customdata[5]:,}<br>Revenue: $%{customdata[1]:,.0f}<extra></extra>'
      : '<b>%{x}</b><br>Conversion: %{y:.2f}%<br>Orders: %{customdata[0]:,}<br>Revenue: $%{customdata[1]:,.0f}<extra></extra>',
  });

  const shapes: Partial<Shape>[] = [];
  const annotations: Partial<Annotation>[] = [];

  for (const [idx, cp] of (overlay?.changepoints ?? []).entries()) {
    const resolved = resolveChangepointX(cp.date, periods);
    if (!resolved) continue;
    const alignRight = resolved.fracPos > 0.58;

    shapes.push({
      type: 'line',
      xref: 'x',
      yref: 'paper',
      x0: resolved.xVal,
      x1: resolved.xVal,
      y0: 0,
      y1: 1,
      line: {
        color: theme.colors.critical,
        width: 1.75,
        dash: 'dash',
      },
    });

    annotations.push({
      xref: 'x',
      yref: 'paper',
      x: resolved.xVal,
      y: Math.max(0.25, 0.97 - idx * 0.16),
      yanchor: 'top',
      xanchor: alignRight ? 'right' : 'left',
      xshift: alignRight ? -6 : 6,
      showarrow: false,
      bgcolor: theme.colors.criticalSubtle,
      bordercolor: theme.colors.critical,
      borderwidth: 1,
      borderpad: 4,
      font: {
        family: theme.typography.fontSans,
        size: 10,
        color: theme.colors.critical,
      },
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
    const minVal = Math.min(...y2Values);
    const maxVal = Math.max(...y2Values);
    const span = Math.max(1.5, maxVal - minVal);
    y2Range = [
      Math.max(0, Number((minVal - span * 0.15).toFixed(2))),
      Number((maxVal + span * 0.34).toFixed(2)),
    ];
  }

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
      ...(y2Range ? { range: y2Range } : {}),
    },
    margin: { l: 50, r: 50, t: 30, b: 36, pad: 4 },
    showlegend: true,
    shapes,
    annotations,
  };

  return { traces, layout };
}

/* -------------------------------------------------------------------------- */
/* 2. Channel Statistical Lens chart builder                                  */
/* -------------------------------------------------------------------------- */

export function buildChannelLensChart(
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
      : 'Period comparison';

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
  const firstMeta: (number | string)[][] = [];
  const secondMeta: (number | string)[][] = [];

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
      row.q2.orders,
      row.q2.sessions,
      q2Ci ? `${q2Ci[0].toFixed(2)}%–${q2Ci[1].toFixed(2)}%` : 'n/a',
      lensRow ? `${lensRow.q2_share_pct.toFixed(1)}%` : 'n/a',
      lensRow ? formatSignedPp(lensRow.rate_effect_pp) : 'n/a',
      lensRow ? formatSignedPp(lensRow.mix_effect_pp) : 'n/a',
    ]);
    secondMeta.push([
      row.q3.orders,
      row.q3.sessions,
      q3Ci ? `${q3Ci[0].toFixed(2)}%–${q3Ci[1].toFixed(2)}%` : 'n/a',
      lensRow ? `${lensRow.q3_share_pct.toFixed(1)}%` : 'n/a',
      lensRow ? formatSignedPp(lensRow.rate_effect_pp) : 'n/a',
      lensRow ? formatSignedPp(lensRow.mix_effect_pp) : 'n/a',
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
      oq2.orders,
      oq2.sessions,
      oq2Ci ? `${oq2Ci[0].toFixed(2)}%–${oq2Ci[1].toFixed(2)}%` : 'n/a',
      '100.0%',
      k ? formatSignedPp(k.rate_effect_pp) : 'n/a',
      k ? formatSignedPp(k.mix_effect_pp) : 'n/a',
    ]);
    secondMeta.push([
      oq3.orders,
      oq3.sessions,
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
      hovertemplate: `<b>%{x} (${firstPeriod})</b><br>Conversion: %{y:.2f}% (95% CI: %{customdata[2]})<br>Traffic Share: %{customdata[3]}<br>Orders / Sessions: %{customdata[0]:,} / %{customdata[1]:,}<br>Kitagawa Rate: %{customdata[4]} · Mix: %{customdata[5]}<extra></extra>`,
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
      hovertemplate: `<b>%{x} (${secondPeriod})</b><br>Conversion: %{y:.2f}% (95% CI: %{customdata[2]})<br>Traffic Share: %{customdata[3]}<br>Orders / Sessions: %{customdata[0]:,} / %{customdata[1]:,}<br>Kitagawa Rate: %{customdata[4]} · Mix: %{customdata[5]}<extra></extra>`,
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
    ...firstRates.map((r, i) => r + (firstErrPlus[i] ?? 0)),
    ...secondRates.map((r, i) => r + (secondErrPlus[i] ?? 0)),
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
  row: CampaignRow;
  lens: CampaignLensRow | null;
}

export function mergeCampaigns(
  data: CampaignsChartData,
  overlay: CampaignsLensOverlay | null,
): MergedCampaign[] {
  const byId = new Map<number, CampaignLensRow>(
    (overlay?.rows ?? []).map((r) => [r.campaign_id, r]),
  );
  return [...data.rows]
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
    row.orders,
    row.sessions,
    lens ? `${lens.ci_low.toFixed(2)}%–${lens.ci_high.toFixed(2)}%` : 'n/a',
    lens ? `${lens.shrunk_pct.toFixed(2)}%` : 'n/a',
    lens ? `#${lens.raw_rank} → #${lens.shrunk_rank}` : 'n/a',
    lens ? formatPValue(lens.q_value).replace(/^p/, 'q') : 'n/a',
    lens ? (lens.significant ? 'Significant (FDR)' : 'Not significant') : 'n/a',
    row.roi !== null
      ? `${row.roi >= 0 ? '+' : ''}${(row.roi * 100).toFixed(1)}%`
      : 'n/a',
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
        '<b>%{y}</b> (%{customdata[0]})<br>Raw: %{x:.2f}% (95% CI: %{customdata[3]})<br>EB Shrunk: %{customdata[4]} · Rank: %{customdata[5]}<br>Orders / Sessions: %{customdata[1]:,} / %{customdata[2]:,} · ROI: %{customdata[8]}<br>BH %{customdata[6]} · %{customdata[7]}<extra></extra>',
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
      name: 'EB Shrunk',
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
        '<b>%{y}</b><br>EB Shrunk: %{x:.2f}% (Raw: %{customdata[0]:.2f}%)<br>Rank: #%{customdata[1]} → #%{customdata[2]} · n = %{customdata[3]:,}<br>BH q = %{customdata[4]:.3f} · %{customdata[5]}<extra></extra>',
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
    annotations.push({
      xref: 'x',
      yref: 'paper',
      x: pooled,
      y: 0.03,
      yanchor: 'bottom',
      xanchor: 'left',
      xshift: 6,
      showarrow: false,
      bgcolor: hexToRgba(theme.colors.surface, 0.92),
      bordercolor: theme.colors.accent,
      borderwidth: 1,
      borderpad: 2,
      font: {
        family: theme.typography.fontSans,
        size: 10,
        color: theme.colors.accentText,
      },
      text: `Pooled ${pooled.toFixed(1)}%`,
    });
  }

  const maxUpper = Math.max(
    ...rawRates.map((r, i) => r + (errPlus[i] ?? 0)),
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
        m.row.orders,
        m.lens ? `${m.lens.shrunk_pct.toFixed(2)}%` : 'n/a',
        m.lens ? `#${m.lens.raw_rank} → #${m.lens.shrunk_rank}` : 'n/a',
        m.lens ? m.lens.q_value.toFixed(3) : 'n/a',
      ]),
      marker: {
        symbol: 'circle',
        size: 8,
        color: theme.colors.chartPalette[1],
        line: { color: theme.colors.surface, width: 1.2 },
      },
      hovertemplate:
        '<b>%{text}</b> (%{customdata[0]})<br>Sessions (n): %{x:,} · Orders: %{customdata[1]:,}<br>Raw: %{y:.2f}% · EB Shrunk: %{customdata[2]}<br>Rank: %{customdata[3]} · BH q = %{customdata[4]}<extra></extra>',
    });
  }

  if (mirage && !mirage.lens?.significant) {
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
          mirage.row.orders,
          mirage.lens ? `${mirage.lens.shrunk_pct.toFixed(2)}%` : 'n/a',
          mirage.lens
            ? `#${mirage.lens.raw_rank} → #${mirage.lens.shrunk_rank}`
            : 'n/a',
          mirage.lens ? mirage.lens.q_value.toFixed(3) : 'n/a',
        ],
      ],
      marker: {
        symbol: 'circle',
        size: 10,
        color: theme.colors.warning,
        line: { color: theme.colors.surface, width: 1.5 },
      },
      showlegend: false,
      hovertemplate:
        '<b>%{text}</b> (%{customdata[0]})<br>Sessions (n): %{x:,} · Orders: %{customdata[1]:,}<br>Raw: %{y:.2f}% · EB Shrunk: %{customdata[2]}<br>Rank: %{customdata[3]} · BH q = %{customdata[4]}<extra></extra>',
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
        m.row.orders,
        m.lens ? `${m.lens.shrunk_pct.toFixed(2)}%` : 'n/a',
        m.lens ? `#${m.lens.raw_rank} → #${m.lens.shrunk_rank}` : 'n/a',
        m.lens ? m.lens.q_value.toFixed(3) : 'n/a',
      ]),
      marker: {
        symbol: 'star',
        size: 11,
        color: theme.colors.signal,
        line: { color: theme.colors.surface, width: 1.2 },
      },
      hovertemplate:
        '<b>%{text}</b> (%{customdata[0]})<br>Sessions (n): %{x:,} · Orders: %{customdata[1]:,}<br>Raw: %{y:.2f}% · EB Shrunk: %{customdata[2]}<br>Rank: %{customdata[3]} · BH q = %{customdata[4]} (Significant)<extra></extra>',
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
    annotations.push({
      xref: 'paper',
      yref: 'y',
      x: 0.99,
      y: pooled,
      xanchor: 'right',
      yanchor: 'bottom',
      yshift: 3,
      showarrow: false,
      font: {
        family: theme.typography.fontSans,
        size: 10,
        color: theme.colors.accentText,
      },
      text: `Pooled ${pooled.toFixed(1)}%`,
    });
  }

  if (mirage) {
    annotations.push({
      xref: 'x',
      yref: 'y',
      x: mirage.row.sessions,
      y: mirage.row.conversion_pct,
      ax: 76,
      ay: -14,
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
    ...(funnel?.hi998_pct ?? []),
    ...merged.map((m) => m.row.conversion_pct),
    35,
  );
  const maxX = Math.max(
    ...(funnel?.n ?? []),
    ...merged.map((m) => m.row.sessions),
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
} {
  const merged = mergeCampaigns(data, overlay);
  const hasFunnel = Boolean(overlay?.funnel);
  const effectiveMode: CampaignLensMode =
    mode === 'funnel' && hasFunnel ? 'funnel' : 'shrinkage';

  const result =
    effectiveMode === 'funnel'
      ? buildFunnelChart(merged, overlay)
      : buildShrinkageChart(merged, overlay, showAll);

  return {
    ...result,
    totalCount: merged.length,
    hasFunnel,
  };
}

/* -------------------------------------------------------------------------- */
/* 4. AOV & Promo Statistical Lens chart builder                              */
/* -------------------------------------------------------------------------- */

export interface QuarterComputedSummary {
  period: string;
  skew: number | null;
  full: ComputedDistribution;
  active: ComputedDistribution;
  wholesale: number[];
  wholesaleActive: number[];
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
    const targetPeriod =
      matchedPeriod ?? distributions[distributions.length - 1].period;
    byPeriod.get(targetPeriod)?.push(wv);
  }
  return byPeriod;
}

export function computeAovQuarterSummaries(
  overlay: AovLensOverlay | null,
  excludeTop1Pct: boolean,
): QuarterComputedSummary[] {
  if (!overlay || overlay.distributions.length === 0) return [];
  const wholesaleMap = matchWholesaleByQuarter(
    overlay.distributions,
    overlay.wholesale_values,
  );

  return overlay.distributions.map((dist) => {
    const full = computeDistributionStats(dist.values, false);
    const active = computeDistributionStats(dist.values, excludeTop1Pct);
    const wholesale = [...(wholesaleMap.get(dist.period) ?? [])].sort(
      (a, b) => a - b,
    );
    const wholesaleActive = excludeTop1Pct
      ? wholesale.filter((v) => v <= full.p99)
      : wholesale;
    return {
      period: dist.period,
      skew: dist.skew,
      full,
      active,
      wholesale,
      wholesaleActive,
    };
  });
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
  if (!promoRow || !baseRow) return null;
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

export function buildAovLensChart(
  data: AovChartData,
  overlay: AovLensOverlay | null,
  view: 'quarters' | 'promo',
  excludeTop1Pct: boolean,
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
        subtitle: 'Mean customer lifetime value by promo segment',
        hasDistributionOverlay: false,
        hasPromoOverlay: false,
      };
    }

    const categories = [
      'Unadjusted (Naive BI)',
      'Adjusted OLS (Tier + Tenure)',
    ];
    const estimates = [naive.diff, adjusted.estimate];
    const errPlus = [0, Math.max(0, adjusted.ci_high - adjusted.estimate)];
    const errMinus = [0, Math.max(0, adjusted.estimate - adjusted.ci_low)];

    const traces: Data[] = [
      {
        type: 'bar',
        orientation: 'h',
        name: 'Effect on Net Margin ($/order)',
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
            `${naive.promoGroup} $${naive.promoMargin.toFixed(2)} vs ${naive.baseGroup} $${naive.baseMargin.toFixed(2)}`,
            'No controls (confounded by VIP mix)',
          ],
          [
            `95% CI [${formatSignedUsd(adjusted.ci_low)}, ${formatSignedUsd(adjusted.ci_high)}]`,
            `${formatPValue(adjusted.p_value)} · controls for tier & tenure`,
          ],
        ],
        hovertemplate:
          '<b>%{y}</b><br>Effect on Net Margin: $%{x:+.2f} / order<br>%{customdata[0]}<br>%{customdata[1]}<extra></extra>',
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
        text: 'Zero effect ($0)',
      },
    ];

    return {
      traces,
      layout: {
        xaxis: {
          title: { text: 'Promo Effect on Net Margin ($ / order)' },
          tickprefix: '$',
          range: [Math.floor(minX - 18), Math.ceil(maxX + 10)],
          showgrid: true,
          griddash: 'dot',
          zeroline: false,
        },
        yaxis: {
          autorange: 'reversed',
          showgrid: false,
        },
        margin: { l: 175, r: 22, t: 30, b: 38, pad: 4 },
        showlegend: false,
        shapes,
        annotations,
      },
      summaryNote: `Naive ${formatSignedUsd(naive.diff)} → Adjusted ${formatSignedUsd(adjusted.estimate)}`,
      subtitle: 'Promo net-margin effect: naive BI vs. tier- & tenure-adjusted OLS',
      hasDistributionOverlay: false,
      hasPromoOverlay: true,
    };
  }

  const summaries = computeAovQuarterSummaries(overlay, excludeTop1Pct);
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
  const hasVisibleWholesale = summaries.some((s) => s.wholesaleActive.length > 0);
  const useLogScale = !excludeTop1Pct && hasVisibleWholesale;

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

  traces.push({
    type: 'scatter',
    mode: 'markers',
    name: excludeTop1Pct ? 'Mean (excl. top 1%)' : 'Mean (all orders)',
    x: summaries.map((s) => s.period),
    y: summaries.map((s) => s.active.mean),
    customdata: summaries.map((s) => [
      s.active.median,
      s.full.mean,
      s.active.count,
      s.skew !== null ? s.skew.toFixed(2) : 'n/a',
    ]),
    marker: {
      symbol: 'diamond',
      size: 9,
      color: theme.colors.accent,
      line: { color: theme.colors.surface, width: 1.4 },
    },
    hovertemplate:
      '<b>%{x}</b><br>Mean: $%{y:,.2f} (All-orders mean: $%{customdata[1]:,.2f})<br>Median: $%{customdata[0]:,.2f}<br>n = %{customdata[2]:,} · Skew γ₁ = %{customdata[3]}<extra></extra>',
  });

  const wholesaleX: string[] = [];
  const wholesaleY: number[] = [];
  for (const summary of summaries) {
    for (const val of summary.wholesaleActive) {
      wholesaleX.push(summary.period);
      wholesaleY.push(val);
    }
  }

  if (wholesaleY.length > 0) {
    traces.push({
      type: 'scatter',
      mode: 'markers',
      name: `Wholesale orders (${wholesaleY.length})`,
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
      summaryNote = excludeTop1Pct
        ? `Excl. top 1%: Mean ${formatSignedPct(meanDelta)} · Median ${formatSignedPct(medianDelta)}`
        : `Mean ${formatSignedPct(meanDelta)} · Median ${formatSignedPct(medianDelta)}`;
    }
  }

  const annotations: Partial<Annotation>[] = summaries.map((s, idx) => {
    const placeLeft = summaries.length >= 2 && idx === summaries.length - 1;
    return {
      xref: 'x',
      yref: 'y',
      x: s.period,
      y: useLogScale ? Math.log10(s.active.mean) : s.active.mean,
      xanchor: placeLeft ? 'right' : 'left',
      xshift: placeLeft ? -22 : 22,
      showarrow: false,
      bgcolor: hexToRgba(theme.colors.surface, 0.9),
      bordercolor: hexToRgba(theme.colors.accent, 0.35),
      borderwidth: 1,
      borderpad: 2,
      font: {
        family: theme.typography.fontSans,
        size: 10,
        color: theme.colors.accentText,
      },
      text: `Mean $${s.active.mean.toFixed(2)}`,
    };
  });

  if (useLogScale && wholesaleY.length > 0) {
    const maxW = Math.max(...wholesaleY);
    const minW = Math.min(...wholesaleY);
    annotations.push({
      xref: 'x',
      yref: 'y',
      x: wholesaleX[wholesaleX.length - 1],
      y: Math.log10(maxW),
      ax: -96,
      ay: 8,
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
      text: `${wholesaleY.length} wholesale ($${(minW / 1000).toFixed(1)}k–$${(maxW / 1000).toFixed(1)}k)`,
    });
  }

  const maxRetail = Math.max(
    ...summaries.flatMap((s) => s.active.values),
    150,
  );

  const layout: Partial<Layout> = {
    yaxis: useLogScale
      ? {
          title: { text: 'Order Value ($, log scale)' },
          type: 'log',
          tickprefix: '$',
          showgrid: true,
          griddash: 'dot',
        }
      : {
          title: { text: 'Order Value ($)' },
          type: 'linear',
          tickprefix: '$',
          range: [0, Math.ceil(maxRetail * 1.1)],
          showgrid: true,
          griddash: 'dot',
        },
    xaxis: {
      showgrid: false,
    },
    violinmode: 'overlay',
    margin: { l: 58, r: 24, t: 30, b: 36, pad: 4 },
    showlegend: true,
    annotations,
  };

  return {
    traces,
    layout,
    summaryNote,
    subtitle: excludeTop1Pct
      ? 'Order value distributions (top 1% outliers excluded client-side)'
      : 'Order value violin & box distributions with wholesale outliers marked',
    hasDistributionOverlay: true,
    hasPromoOverlay: false,
  };
}
