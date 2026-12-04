import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import type { Data, Layout, Shape } from 'plotly.js';
import { post } from '../../api/client';
import { theme } from '../../theme';
import { ChartFrame } from './ChartFrame';
import {
  formatInt,
  formatInterval,
  formatMetricValue,
  formatNum,
  formatPValue,
  formatPercent,
  formatPower,
  formatPp,
  isAbortError,
  isFiniteNumber,
  toModuleError,
} from './format';
import { InterpretationCard } from './InterpretationCard';
import { ModuleErrorBanner } from './ModuleErrorBanner';
import {
  ALPHA_OPTIONS,
  formatGroupByLabel,
  getDefaultGroupPair,
  getGroupChoices,
  getMetricUnit,
  narrowHypothesisResult,
  type BinaryHypothesisResult,
  type ContinuousHypothesisResult,
  type DatasetOverviewResponse,
  type FilterOptionsResponse,
  type Filters,
  type HistogramPayload,
  type HypothesisChartsPayload,
  type HypothesisRequest,
  type HypothesisResponse,
  type ModuleErrorState,
  type MultiGroupHypothesisResult,
  type SqlTraceEntry,
  type StatLabOptionsResponse,
  type StatLabPreset,
} from './types';

export interface HypothesisModuleProps {
  filters: Filters;
  filterOptions: FilterOptionsResponse | null;
  options: StatLabOptionsResponse | null;
  loadingOptions?: boolean;
  overviewData?: DatasetOverviewResponse | null;
  preset: StatLabPreset | null;
  onInspectSql: (title: string, traces: SqlTraceEntry[]) => void;
}

type CompareMode = 'two' | 'all';

function testDisplayName(test: string): string {
  switch (test) {
    case 'two_proportion_z':
      return 'Two-Proportion z-Test';
    case 'welch_t':
      return "Welch's t-Test";
    case 'mann_whitney_u':
      return 'Mann-Whitney U Rank Test';
    case 'bh_fdr_vs_pooled':
      return 'Multi-Group BH-FDR vs. Pooled Rate';
    default:
      return test;
  }
}

function buildBootstrapHistogram(
  hist: HistogramPayload | undefined,
  observedDiff: number | null,
  ciLow: number | null,
  ciHigh: number | null,
  xAxisTitle: string,
): { data: Data[]; layout: Partial<Layout> } | null {
  if (!hist || !Array.isArray(hist.bin_edges) || !Array.isArray(hist.counts)) {
    return null;
  }
  const countLen = Math.min(hist.counts.length, hist.bin_edges.length - 1);
  if (countLen <= 0) return null;

  const centers: number[] = [];
  const widths: number[] = [];
  const counts: number[] = [];
  for (let i = 0; i < countLen; i += 1) {
    const left = hist.bin_edges[i];
    const right = hist.bin_edges[i + 1];
    centers.push((left + right) / 2);
    widths.push(Math.max(right - left, 1e-6));
    counts.push(hist.counts[i]);
  }

  const barTrace: Data = {
    type: 'bar',
    name: 'Bootstrap draws',
    x: centers,
    y: counts,
    width: widths,
    marker: {
      color: theme.colors.ciRibbonFill,
      line: { color: theme.colors.accent, width: 1 },
    },
    hovertemplate: `Diff: %{x:.3f}<br>Draws: %{y}<extra></extra>`,
  };

  const shapes: Partial<Shape>[] = [
    {
      type: 'line',
      x0: 0,
      x1: 0,
      y0: 0,
      y1: 1,
      yref: 'paper',
      line: { color: theme.colors.textMuted, width: 1.5, dash: 'dash' },
    },
  ];

  const annotations: NonNullable<Layout['annotations']> = [
    {
      x: 0,
      y: 1.07,
      yref: 'paper',
      text: 'Null (0)',
      showarrow: false,
      font: { size: 10, color: theme.colors.textMuted },
    },
  ];

  if (isFiniteNumber(ciLow) && isFiniteNumber(ciHigh)) {
    shapes.push({
      type: 'rect',
      x0: ciLow,
      x1: ciHigh,
      y0: 0,
      y1: 1,
      yref: 'paper',
      fillcolor: theme.colors.ciRibbonFill,
      opacity: 0.45,
      line: { width: 0 },
      layer: 'below',
    });
    shapes.push(
      {
        type: 'line',
        x0: ciLow,
        x1: ciLow,
        y0: 0,
        y1: 1,
        yref: 'paper',
        line: { color: theme.colors.accent, width: 1.25, dash: 'dot' },
      },
      {
        type: 'line',
        x0: ciHigh,
        x1: ciHigh,
        y0: 0,
        y1: 1,
        yref: 'paper',
        line: { color: theme.colors.accent, width: 1.25, dash: 'dot' },
      },
    );
  }

  if (isFiniteNumber(observedDiff)) {
    shapes.push({
      type: 'line',
      x0: observedDiff,
      x1: observedDiff,
      y0: 0,
      y1: 1,
      yref: 'paper',
      line: { color: theme.colors.accentHover, width: 2.25 },
    });
    annotations.push({
      x: observedDiff,
      y: 0.94,
      yref: 'paper',
      text: `Observed (${observedDiff >= 0 ? '+' : ''}${observedDiff.toFixed(2)})`,
      showarrow: false,
      xanchor: observedDiff < 0 ? 'right' : 'left',
      xshift: observedDiff < 0 ? -6 : 6,
      font: { size: 10, color: theme.colors.accentText },
      bgcolor: theme.colors.surface,
    });
  }

  return {
    data: [barTrace],
    layout: {
      bargap: 0.04,
      showlegend: false,
      margin: { l: 48, r: 16, t: 32, b: 44 },
      xaxis: { title: { text: xAxisTitle } },
      yaxis: { title: { text: 'Bootstrap count' }, rangemode: 'tozero' },
      shapes,
      annotations,
    },
  };
}

function BinaryResultView({
  result,
  charts,
}: {
  result: BinaryHypothesisResult;
  charts: HypothesisChartsPayload;
}) {
  const groups = useMemo(
    () => result.groups ?? charts.group_rates ?? [],
    [result.groups, charts.group_rates],
  );
  const ciLevel = `${Math.round((1 - result.alpha) * 100)}%`;

  const groupPlot = useMemo(() => {
    const names = groups.map((g) => g.name);
    const rates = groups.map((g) => g.rate_pct);
    const errPlus = groups.map((g) =>
      isFiniteNumber(g.ci_high) ? Math.max(0, g.ci_high - g.rate_pct) : 0,
    );
    const errMinus = groups.map((g) =>
      isFiniteNumber(g.ci_low) ? Math.max(0, g.rate_pct - g.ci_low) : 0,
    );
    const data: Data[] = [
      {
        type: 'bar',
        x: names,
        y: rates,
        marker: {
          color: [theme.colors.chartPalette[1], theme.colors.accent],
        },
        error_y: {
          type: 'data',
          symmetric: false,
          array: errPlus,
          arrayminus: errMinus,
          color: theme.colors.textPrimary,
          thickness: 1.75,
          width: 6,
        },
        hovertemplate:
          '<b>%{x}</b><br>Rate: %{y:.2f}%<br>n = %{customdata[0]:,}<br>Successes = %{customdata[1]:,}<extra></extra>',
        customdata: groups.map((g) => [g.n, g.successes]),
      },
    ];
    const layout: Partial<Layout> = {
      showlegend: false,
      margin: { l: 48, r: 16, t: 18, b: 40 },
      xaxis: { title: { text: 'Group' }, type: 'category' },
      yaxis: { title: { text: 'Conversion Rate (%)' }, rangemode: 'tozero' },
    };
    return { data, layout };
  }, [groups]);

  const bootstrapPlot = useMemo(
    () =>
      buildBootstrapHistogram(
        charts.bootstrap_diff_pp,
        result.diff_pp,
        result.ci_low,
        result.ci_high,
        'Bootstrap difference (percentage points)',
      ),
    [charts.bootstrap_diff_pp, result.diff_pp, result.ci_low, result.ci_high],
  );

  return (
    <div className="space-y-4">
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <div className="rounded-lg border border-border bg-surface p-4 shadow-card">
          <div className="text-[11px] font-medium text-ink-muted">
            Difference (B − A)
          </div>
          <div className="mt-1 tabular-nums text-xl font-semibold text-ink">
            {formatPp(result.diff_pp)}
          </div>
          <div className="mt-1 tabular-nums text-xs text-ink-secondary">
            {ciLevel} CI:{' '}
            {formatInterval(result.ci_low, result.ci_high, (v) => `${v >= 0 ? '+' : ''}${v.toFixed(2)} pp`)}
          </div>
          <div className="mt-0.5 tabular-nums text-[11px] text-ink-muted">
            Relative lift: {formatPercent(result.relative_lift_pct, 1, true)}
          </div>
        </div>

        <div className="rounded-lg border border-border bg-surface p-4 shadow-card">
          <div className="text-[11px] font-medium text-ink-muted">
            Test Statistic &amp; p-Value
          </div>
          <div className="mt-1 tabular-nums text-xl font-semibold text-ink">
            p = {formatPValue(result.p_value)}
          </div>
          <div className="mt-1 tabular-nums text-xs text-ink-secondary">
            z = {formatNum(result.z, 3)}
          </div>
          <div className="mt-0.5 tabular-nums text-[11px] text-ink-muted">
            Threshold α = {result.alpha}
          </div>
        </div>

        <div className="rounded-lg border border-border bg-surface p-4 shadow-card">
          <div className="text-[11px] font-medium text-ink-muted">
            Effect Size
          </div>
          <div className="mt-1 tabular-nums text-xl font-semibold text-ink">
            {formatNum(result.cohens_h, 3)}
          </div>
          <div className="mt-1 text-xs text-ink-secondary">Cohen&apos;s h</div>
          <div className="mt-0.5 text-[11px] text-ink-muted">
            |h| &lt; 0.2 small · ≥ 0.5 medium
          </div>
        </div>

        <div className="rounded-lg border border-border bg-surface p-4 shadow-card">
          <div className="text-[11px] font-medium text-ink-muted">
            Power &amp; MDE (80% Power)
          </div>
          <div className="mt-1 tabular-nums text-xl font-semibold text-ink">
            {formatPower(result.power)}
          </div>
          <div className="mt-1 tabular-nums text-xs text-ink-secondary">
            MDE: {formatPp(result.mde_pp, 2, false)}
          </div>
          <div className="mt-0.5 text-[11px] text-ink-muted">
            Achieved power at observed lift
          </div>
        </div>
      </div>

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <div className="min-w-0 overflow-hidden rounded-lg border border-border bg-surface p-4 shadow-card">
          <h4 className="text-xs font-semibold uppercase tracking-wider text-ink-muted">
            Group Rates with {ciLevel} Wilson CIs
          </h4>
          <div className="mt-2">
            <ChartFrame
              data={groupPlot.data}
              layout={groupPlot.layout}
              heightPx={250}
            />
          </div>
        </div>

        <div className="min-w-0 overflow-hidden rounded-lg border border-border bg-surface p-4 shadow-card">
          <h4 className="text-xs font-semibold uppercase tracking-wider text-ink-muted">
            Bootstrap Difference Distribution
          </h4>
          <div className="mt-2">
            {bootstrapPlot ? (
              <ChartFrame
                data={bootstrapPlot.data}
                layout={bootstrapPlot.layout}
                heightPx={250}
              />
            ) : (
              <div className="flex h-[250px] items-center justify-center text-xs text-ink-muted">
                Bootstrap histogram unavailable for this response.
              </div>
            )}
          </div>
        </div>
      </div>

      <div className="overflow-x-auto rounded-lg border border-border bg-surface shadow-card">
        <table className="w-full text-left text-xs">
          <thead className="border-b border-border bg-surface-subtle text-[11px] font-semibold uppercase tracking-wider text-ink-muted">
            <tr>
              <th className="px-4 py-2.5">Group</th>
              <th className="px-4 py-2.5 text-right">Sessions (n)</th>
              <th className="px-4 py-2.5 text-right">Successes</th>
              <th className="px-4 py-2.5 text-right">Rate</th>
              <th className="px-4 py-2.5 text-right">{ciLevel} Wilson CI</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-border">
            {groups.map((g) => (
              <tr key={g.name} className="hover:bg-surface-subtle/60">
                <td className="px-4 py-2.5 font-medium text-ink">{g.name}</td>
                <td className="px-4 py-2.5 text-right tabular-nums text-ink-secondary">
                  {formatInt(g.n)}
                </td>
                <td className="px-4 py-2.5 text-right tabular-nums text-ink-secondary">
                  {formatInt(g.successes)}
                </td>
                <td className="px-4 py-2.5 text-right tabular-nums font-semibold text-ink">
                  {formatPercent(g.rate_pct, 2)}
                </td>
                <td className="px-4 py-2.5 text-right tabular-nums text-ink-secondary">
                  {formatInterval(g.ci_low, g.ci_high, (v) => `${v.toFixed(2)}%`)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function ContinuousResultView({
  result,
  charts,
  metric,
}: {
  result: ContinuousHypothesisResult;
  charts: HypothesisChartsPayload;
  metric: string;
}) {
  const unit = getMetricUnit(metric);
  const groups = useMemo(
    () => result.groups ?? charts.group_summaries ?? [],
    [result.groups, charts.group_summaries],
  );
  const ciLevel = `${Math.round((1 - result.alpha) * 100)}%`;
  const isRankTest = result.test === 'mann_whitney_u';
  const estimandLabel =
    result.estimand === 'median_difference' || isRankTest
      ? 'Median diff (B − A)'
      : 'Mean diff (B − A)';
  const statLabel = isRankTest ? 'U' : 't';
  const statValue = isRankTest ? result.u : result.t;
  const effectLabel = isRankTest ? 'Rank-biserial r' : "Cohen's d";
  const effectValue = isRankTest ? result.rank_biserial : result.cohens_d;

  const formatMde = () => {
    if (!isFiniteNumber(result.mde)) return 'n/a';
    if (result.mde_units === 'rank_biserial') {
      return `${result.mde.toFixed(3)} (r)`;
    }
    return formatMetricValue(result.mde, unit);
  };

  const unitLabel =
    unit === 'usd' ? 'USD' : unit === 'number' ? 'units' : unit;

  const groupPlot = useMemo(() => {
    const plottable = groups
      .map((g) => ({
        group: g,
        point: isRankTest ? g.median : g.mean,
      }))
      .filter((entry): entry is { group: (typeof groups)[number]; point: number } =>
        isFiniteNumber(entry.point),
      );

    if (plottable.length === 0) return null;

    const names = plottable.map((entry) => entry.group.name);
    const values = plottable.map((entry) => entry.point);
    const hasCi = plottable.some(
      (entry) =>
        isFiniteNumber(entry.group.ci_low) &&
        isFiniteNumber(entry.group.ci_high),
    );
    const errPlus = plottable.map((entry) =>
      isFiniteNumber(entry.group.ci_high)
        ? Math.max(0, entry.group.ci_high - entry.point)
        : 0,
    );
    const errMinus = plottable.map((entry) =>
      isFiniteNumber(entry.group.ci_low)
        ? Math.max(0, entry.point - entry.group.ci_low)
        : 0,
    );

    const data: Data[] = [
      {
        type: 'bar',
        x: names,
        y: values,
        marker: {
          color: plottable.map((_, idx) =>
            idx === 0 ? theme.colors.chartPalette[1] : theme.colors.accent,
          ),
        },
        ...(hasCi
          ? {
              error_y: {
                type: 'data',
                symmetric: false,
                array: errPlus,
                arrayminus: errMinus,
                color: theme.colors.textPrimary,
                thickness: 1.75,
                width: 6,
              },
            }
          : {}),
        hovertemplate: `<b>%{x}</b><br>${isRankTest ? 'Median' : 'Mean'}: %{y:.2f}<extra></extra>`,
      },
    ];
    const layout: Partial<Layout> = {
      showlegend: false,
      margin: { l: 54, r: 16, t: 18, b: 40 },
      xaxis: { title: { text: 'Group' }, type: 'category' },
      yaxis: {
        title: { text: `${isRankTest ? 'Median' : 'Mean'} (${unitLabel})` },
      },
    };
    return { data, layout };
  }, [groups, isRankTest, unitLabel]);

  const bootstrapPlot = useMemo(
    () =>
      buildBootstrapHistogram(
        charts.bootstrap_diff,
        result.diff,
        result.ci_low,
        result.ci_high,
        `Bootstrap ${isRankTest ? 'median' : 'mean'} difference (${unitLabel})`,
      ),
    [charts.bootstrap_diff, result.diff, result.ci_low, result.ci_high, isRankTest, unitLabel],
  );

  return (
    <div className="space-y-4">
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <div className="rounded-lg border border-border bg-surface p-4 shadow-card">
          <div className="text-[11px] font-medium text-ink-muted">
            {estimandLabel}
          </div>
          <div className="mt-1 tabular-nums text-xl font-semibold text-ink">
            {formatMetricValue(result.diff, unit, true)}
          </div>
          <div className="mt-1 tabular-nums text-xs text-ink-secondary">
            {ciLevel} CI:{' '}
            {formatInterval(result.ci_low, result.ci_high, (v) =>
              formatMetricValue(v, unit, true),
            )}
          </div>
          <div className="mt-0.5 tabular-nums text-[11px] text-ink-muted">
            Relative lift: {formatPercent(result.relative_lift_pct, 1, true)}
          </div>
        </div>

        <div className="rounded-lg border border-border bg-surface p-4 shadow-card">
          <div className="text-[11px] font-medium text-ink-muted">
            Test Statistic &amp; p-Value
          </div>
          <div className="mt-1 tabular-nums text-xl font-semibold text-ink">
            p = {formatPValue(result.p_value)}
          </div>
          <div className="mt-1 tabular-nums text-xs text-ink-secondary">
            {statLabel} = {formatNum(statValue, 3)}
            {isFiniteNumber(result.df) ? ` · df = ${result.df.toFixed(1)}` : ''}
          </div>
          <div className="mt-0.5 tabular-nums text-[11px] text-ink-muted">
            Threshold α = {result.alpha}
          </div>
        </div>

        <div className="rounded-lg border border-border bg-surface p-4 shadow-card">
          <div className="text-[11px] font-medium text-ink-muted">
            Effect Size
          </div>
          <div className="mt-1 tabular-nums text-xl font-semibold text-ink">
            {formatNum(effectValue, 3)}
          </div>
          <div className="mt-1 text-xs text-ink-secondary">{effectLabel}</div>
          <div className="mt-0.5 text-[11px] text-ink-muted">
            {isRankTest ? 'Range −1 to +1' : '|d| < 0.2 small · ≥ 0.5 medium'}
          </div>
        </div>

        <div className="rounded-lg border border-border bg-surface p-4 shadow-card">
          <div className="text-[11px] font-medium text-ink-muted">
            Power &amp; MDE (80% Power)
          </div>
          <div className="mt-1 tabular-nums text-xl font-semibold text-ink">
            {formatPower(result.power)}
          </div>
          <div className="mt-1 tabular-nums text-xs text-ink-secondary">
            MDE: {formatMde()}
          </div>
          <div className="mt-0.5 text-[11px] text-ink-muted">
            {isFiniteNumber(result.power)
              ? 'Achieved power at observed effect'
              : 'Power not defined for this test'}
          </div>
        </div>
      </div>

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <div className="min-w-0 overflow-hidden rounded-lg border border-border bg-surface p-4 shadow-card">
          <h4 className="text-xs font-semibold uppercase tracking-wider text-ink-muted">
            Group {isRankTest ? 'Medians' : 'Means'} &amp; {ciLevel} CIs
          </h4>
          <div className="mt-2">
            {groupPlot ? (
              <ChartFrame
                data={groupPlot.data}
                layout={groupPlot.layout}
                heightPx={250}
              />
            ) : (
              <div className="flex h-[250px] items-center justify-center text-xs text-ink-muted">
                Group estimates unavailable (n/a).
              </div>
            )}
          </div>
        </div>

        <div className="min-w-0 overflow-hidden rounded-lg border border-border bg-surface p-4 shadow-card">
          <h4 className="text-xs font-semibold uppercase tracking-wider text-ink-muted">
            Bootstrap Difference Distribution
          </h4>
          <div className="mt-2">
            {bootstrapPlot ? (
              <ChartFrame
                data={bootstrapPlot.data}
                layout={bootstrapPlot.layout}
                heightPx={250}
              />
            ) : (
              <div className="flex h-[250px] items-center justify-center text-xs text-ink-muted">
                Bootstrap histogram unavailable for this response.
              </div>
            )}
          </div>
        </div>
      </div>

      <div className="overflow-x-auto rounded-lg border border-border bg-surface shadow-card">
        <table className="w-full text-left text-xs">
          <thead className="border-b border-border bg-surface-subtle text-[11px] font-semibold uppercase tracking-wider text-ink-muted">
            <tr>
              <th className="px-4 py-2.5">Group</th>
              <th className="px-4 py-2.5 text-right">n</th>
              <th className="px-4 py-2.5 text-right">Mean</th>
              <th className="px-4 py-2.5 text-right">Median</th>
              <th className="px-4 py-2.5 text-right">SD</th>
              <th className="px-4 py-2.5 text-right">{ciLevel} CI</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-border">
            {groups.map((g) => (
              <tr key={g.name} className="hover:bg-surface-subtle/60">
                <td className="px-4 py-2.5 font-medium text-ink">{g.name}</td>
                <td className="px-4 py-2.5 text-right tabular-nums text-ink-secondary">
                  {formatInt(g.n)}
                </td>
                <td className="px-4 py-2.5 text-right tabular-nums text-ink">
                  {formatMetricValue(g.mean, unit)}
                </td>
                <td className="px-4 py-2.5 text-right tabular-nums font-semibold text-ink">
                  {formatMetricValue(g.median, unit)}
                </td>
                <td className="px-4 py-2.5 text-right tabular-nums text-ink-secondary">
                  {formatMetricValue(g.sd, unit)}
                </td>
                <td className="px-4 py-2.5 text-right tabular-nums text-ink-secondary">
                  {formatInterval(g.ci_low, g.ci_high, (v) =>
                    formatMetricValue(v, unit),
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function MultiGroupResultView({
  result,
  charts,
}: {
  result: MultiGroupHypothesisResult;
  charts: HypothesisChartsPayload;
}) {
  const [showShrunkOnFunnel, setShowShrunkOnFunnel] = useState(true);
  const groups = useMemo(() => result.groups ?? [], [result.groups]);
  const ciLevel = `${Math.round((1 - result.alpha) * 100)}%`;
  const minQ = useMemo(() => {
    const qs = groups.map((g) => g.q_value).filter(isFiniteNumber);
    return qs.length > 0 ? Math.min(...qs) : null;
  }, [groups]);

  const funnelPlot = useMemo(() => {
    const traces: Data[] = [];
    const funnel = charts.funnel;
    const maxN = Math.max(
      ...groups.map((g) => g.n),
      ...(funnel?.n ?? [100]),
      10,
    );

    if (funnel && funnel.n.length > 0) {
      traces.push(
        {
          type: 'scatter',
          mode: 'lines',
          name: '99.8% Funnel',
          x: funnel.n,
          y: funnel.hi998_pct,
          line: { color: theme.colors.borderStrong, width: 1.2, dash: 'dot' },
          hoverinfo: 'skip',
        },
        {
          type: 'scatter',
          mode: 'lines',
          name: '99.8% Funnel (low)',
          x: funnel.n,
          y: funnel.lo998_pct,
          line: { color: theme.colors.borderStrong, width: 1.2, dash: 'dot' },
          showlegend: false,
          hoverinfo: 'skip',
        },
        {
          type: 'scatter',
          mode: 'lines',
          name: '95% Funnel',
          x: funnel.n,
          y: funnel.hi95_pct,
          line: { color: theme.colors.accent, width: 1.5, dash: 'dash' },
          hoverinfo: 'skip',
        },
        {
          type: 'scatter',
          mode: 'lines',
          name: '95% Funnel (low)',
          x: funnel.n,
          y: funnel.lo95_pct,
          line: { color: theme.colors.accent, width: 1.5, dash: 'dash' },
          showlegend: false,
          hoverinfo: 'skip',
        },
      );
    }

    traces.push({
      type: 'scatter',
      mode: 'lines',
      name: `Pooled (${result.pooled_rate_pct.toFixed(2)}%)`,
      x: [0, maxN * 1.05],
      y: [result.pooled_rate_pct, result.pooled_rate_pct],
      line: { color: theme.colors.textSecondary, width: 1.5 },
      hoverinfo: 'skip',
    });

    const sigGroups = groups.filter((g) => g.significant);
    const nonSigGroups = groups.filter((g) => !g.significant);

    if (nonSigGroups.length > 0) {
      traces.push({
        type: 'scatter',
        mode: 'markers',
        name: 'Not significant (BH)',
        x: nonSigGroups.map((g) => g.n),
        y: nonSigGroups.map((g) => g.rate_pct),
        text: nonSigGroups.map((g) => g.name),
        customdata: nonSigGroups.map((g) => [
          formatPercent(g.shrunk_pct, 2),
          formatPValue(g.p_value),
          formatPValue(g.q_value),
        ]),
        marker: {
          size: 8,
          color: theme.colors.noise,
          line: { color: theme.colors.surface, width: 1 },
        },
        hovertemplate:
          '<b>%{text}</b><br>n = %{x:,}<br>Raw rate: %{y:.2f}%<br>EB shrunk: %{customdata[0]}<br>p = %{customdata[1]} · q = %{customdata[2]}<extra></extra>',
      });
    }

    if (sigGroups.length > 0) {
      traces.push({
        type: 'scatter',
        mode: 'markers',
        name: 'Significant (BH)',
        x: sigGroups.map((g) => g.n),
        y: sigGroups.map((g) => g.rate_pct),
        text: sigGroups.map((g) => g.name),
        customdata: sigGroups.map((g) => [
          formatPercent(g.shrunk_pct, 2),
          formatPValue(g.p_value),
          formatPValue(g.q_value),
        ]),
        marker: {
          size: 9,
          color: theme.colors.signal,
          symbol: 'diamond',
          line: { color: theme.colors.surface, width: 1 },
        },
        hovertemplate:
          '<b>%{text}</b><br>n = %{x:,}<br>Raw rate: %{y:.2f}%<br>EB shrunk: %{customdata[0]}<br>p = %{customdata[1]} · q = %{customdata[2]}<extra></extra>',
      });
    }

    if (showShrunkOnFunnel) {
      const withShrunk = groups.filter((g) => isFiniteNumber(g.shrunk_pct));
      if (withShrunk.length > 0) {
        traces.push({
          type: 'scatter',
          mode: 'markers',
          name: 'EB Shrunk',
          x: withShrunk.map((g) => g.n),
          y: withShrunk.map((g) => g.shrunk_pct as number),
          text: withShrunk.map((g) => g.name),
          marker: {
            size: 6,
            color: theme.colors.accent,
            symbol: 'x',
          },
          hovertemplate:
            '<b>%{text}</b> (EB shrunk)<br>n = %{x:,}<br>Shrunk rate: %{y:.2f}%<extra></extra>',
        });
      }
    }

    const layout: Partial<Layout> = {
      margin: { l: 52, r: 18, t: 28, b: 44 },
      xaxis: { title: { text: 'Sample size (n)' }, rangemode: 'tozero' },
      yaxis: { title: { text: 'Rate (%)' }, rangemode: 'tozero' },
    };
    return { data: traces, layout };
  }, [charts.funnel, groups, result.pooled_rate_pct, showShrunkOnFunnel]);

  return (
    <div className="space-y-4">
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <div className="rounded-lg border border-border bg-surface p-4 shadow-card">
          <div className="text-[11px] font-medium text-ink-muted">Pooled Rate</div>
          <div className="mt-1 tabular-nums text-xl font-semibold text-ink">
            {formatPercent(result.pooled_rate_pct, 2)}
          </div>
          <div className="mt-1 text-xs text-ink-secondary">
            Across all {groups.length} groups
          </div>
        </div>

        <div className="rounded-lg border border-border bg-surface p-4 shadow-card">
          <div className="text-[11px] font-medium text-ink-muted">
            Surviving BH-FDR
          </div>
          <div className="mt-1 tabular-nums text-xl font-semibold text-ink">
            {result.n_significant} / {groups.length}
          </div>
          <div className="mt-1 text-xs text-ink-secondary">
            Controlled at q ≤ {result.alpha}
          </div>
        </div>

        <div className="rounded-lg border border-border bg-surface p-4 shadow-card">
          <div className="text-[11px] font-medium text-ink-muted">
            Minimum q-Value
          </div>
          <div className="mt-1 tabular-nums text-xl font-semibold text-ink">
            {formatPValue(minQ)}
          </div>
          <div className="mt-1 text-xs text-ink-secondary">
            Smallest BH-adjusted p-value
          </div>
        </div>

        <div className="rounded-lg border border-border bg-surface p-4 shadow-card">
          <div className="text-[11px] font-medium text-ink-muted">
            Shrinkage Method
          </div>
          <div className="mt-1 text-sm font-semibold text-ink">
            Beta-Binomial EB
          </div>
          <div className="mt-1 text-xs text-ink-secondary">
            Pulls noisy small-n groups toward prior
          </div>
        </div>
      </div>

      <div className="min-w-0 overflow-hidden rounded-lg border border-border bg-surface p-4 shadow-card">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h4 className="text-xs font-semibold uppercase tracking-wider text-ink-muted">
            Funnel Plot (Rate vs. Sample Size)
          </h4>
          <label className="inline-flex cursor-pointer items-center gap-1.5 text-xs text-ink-secondary">
            <input
              type="checkbox"
              checked={showShrunkOnFunnel}
              onChange={(e) => setShowShrunkOnFunnel(e.target.checked)}
              className="rounded border-border-strong text-accent focus:ring-accent"
            />
            Show EB shrunk markers
          </label>
        </div>
        <div className="mt-2">
          <ChartFrame
            data={funnelPlot.data}
            layout={funnelPlot.layout}
            heightPx={300}
          />
        </div>
      </div>

      <div className="overflow-x-auto rounded-lg border border-border bg-surface shadow-card">
        <table className="w-full text-left text-xs">
          <thead className="border-b border-border bg-surface-subtle text-[11px] font-semibold uppercase tracking-wider text-ink-muted">
            <tr>
              <th className="px-4 py-2.5">Group</th>
              <th className="px-4 py-2.5 text-right">n</th>
              <th className="px-4 py-2.5 text-right">Successes</th>
              <th className="px-4 py-2.5 text-right">Raw Rate</th>
              <th className="px-4 py-2.5 text-right">{ciLevel} CI</th>
              <th className="px-4 py-2.5 text-right">EB Shrunk</th>
              <th className="px-4 py-2.5 text-right">p-Value</th>
              <th className="px-4 py-2.5 text-right">BH q-Value</th>
              <th className="px-4 py-2.5 text-right">Status</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-border">
            {groups.map((g) => (
              <tr key={g.name} className="hover:bg-surface-subtle/60">
                <td className="px-4 py-2 font-medium text-ink">{g.name}</td>
                <td className="px-4 py-2 text-right tabular-nums text-ink-secondary">
                  {formatInt(g.n)}
                </td>
                <td className="px-4 py-2 text-right tabular-nums text-ink-secondary">
                  {formatInt(g.successes)}
                </td>
                <td className="px-4 py-2 text-right tabular-nums font-semibold text-ink">
                  {formatPercent(g.rate_pct, 2)}
                </td>
                <td className="px-4 py-2 text-right tabular-nums text-ink-secondary">
                  {formatInterval(g.ci_low, g.ci_high, (v) => `${v.toFixed(1)}%`)}
                </td>
                <td className="px-4 py-2 text-right tabular-nums font-medium text-accent-ink">
                  {formatPercent(g.shrunk_pct, 2)}
                </td>
                <td className="px-4 py-2 text-right tabular-nums text-ink-secondary">
                  {formatPValue(g.p_value)}
                </td>
                <td className="px-4 py-2 text-right tabular-nums font-medium text-ink">
                  {formatPValue(g.q_value)}
                </td>
                <td className="px-4 py-2 text-right">
                  <span
                    className={`inline-flex items-center gap-1 rounded-sm border px-1.5 py-0.5 text-[11px] font-medium ${
                      g.significant
                        ? 'border-signal/25 bg-signal-subtle text-signal'
                        : 'border-border-strong bg-noise-subtle text-noise'
                    }`}
                  >
                    <span aria-hidden="true">{g.significant ? '●' : '○'}</span>
                    {g.significant ? 'Signal' : 'Noise'}
                  </span>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

export function HypothesisModule({
  filters,
  filterOptions,
  options,
  loadingOptions = false,
  overviewData = null,
  preset,
  onInspectSql,
}: HypothesisModuleProps) {
  const [metric, setMetric] = useState<string>('converted');
  const [groupBy, setGroupBy] = useState<string>('month');
  const [compareMode, setCompareMode] = useState<CompareMode>('two');
  const [groupA, setGroupA] = useState<string>('2026-10');
  const [groupB, setGroupB] = useState<string>('2026-11');
  const [alpha, setAlpha] = useState<number>(0.05);

  const [response, setResponse] = useState<HypothesisResponse | null>(null);
  const [runMetric, setRunMetric] = useState<string>('converted');
  const [loading, setLoading] = useState<boolean>(false);
  const [error, setError] = useState<ModuleErrorState | null>(null);

  const abortRef = useRef<AbortController | null>(null);
  const filterOptionsRef = useRef<FilterOptionsResponse | null>(filterOptions);
  filterOptionsRef.current = filterOptions;
  const overviewRef = useRef<DatasetOverviewResponse | null>(overviewData);
  overviewRef.current = overviewData;
  const lastDatasetRef = useRef<string>(filters.dataset);
  const appliedPresetRef = useRef<StatLabPreset | null>(null);

  const metricOptions = useMemo(
    () => options?.hypothesis.metrics ?? [],
    [options],
  );
  const groupByOptions = useMemo(
    () => options?.hypothesis.group_by ?? [],
    [options],
  );

  const activeMetricMeta = useMemo(
    () => metricOptions.find((m) => m.name === metric) ?? metricOptions[0] ?? null,
    [metricOptions, metric],
  );
  const binaryMetric = activeMetricMeta?.kind === 'binary';
  const activeGrain = activeMetricMeta?.grain ?? 'row';

  const baseChoices = useMemo(
    () => getGroupChoices(groupBy, filterOptions, overviewData, filters.dataset),
    [groupBy, filterOptions, overviewData, filters.dataset],
  );
  const groupChoices = useMemo(() => {
    const merged = [...baseChoices];
    if (groupA && !merged.includes(groupA)) merged.unshift(groupA);
    if (groupB && !merged.includes(groupB)) merged.push(groupB);
    return merged;
  }, [baseChoices, groupA, groupB]);

  const alphaOptions = useMemo(() => {
    const exists = ALPHA_OPTIONS.some((opt) => Math.abs(opt.value - alpha) < 1e-9);
    if (exists) return [...ALPHA_OPTIONS];
    return [...ALPHA_OPTIONS, { value: alpha, label: `${alpha} (preset)` }];
  }, [alpha]);

  const executeRun = useCallback((payload: HypothesisRequest) => {
    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;

    setLoading(true);
    setError(null);

    post<HypothesisResponse, HypothesisRequest>(
      '/api/statlab/hypothesis',
      payload,
      { signal: controller.signal },
    )
      .then((res) => {
        if (controller.signal.aborted) return;
        setResponse(res);
        setRunMetric(payload.metric);
        setLoading(false);
      })
      .catch((err: unknown) => {
        if (isAbortError(err) || controller.signal.aborted) return;
        setResponse(null);
        setError(toModuleError(err));
        setLoading(false);
      });

    return controller;
  }, []);

  // Clean up any in-flight request on unmount.
  useEffect(() => {
    return () => abortRef.current?.abort();
  }, []);

  // Reset form selections when dataset changes or options arrive for a new dataset.
  useEffect(() => {
    const datasetChanged = lastDatasetRef.current !== filters.dataset;
    if (datasetChanged) {
      lastDatasetRef.current = filters.dataset;
      abortRef.current?.abort();
      setResponse(null);
      setError(null);
      setLoading(false);
      appliedPresetRef.current = null;
    }

    if (preset && preset.module === 'hypothesis') return;
    if (!options || options.dataset !== filters.dataset) return;

    const validMetrics = options.hypothesis.metrics;
    const validGroups = options.hypothesis.group_by;

    const metricStillValid = validMetrics.some((m) => m.name === metric);
    const nextMetricObj = metricStillValid
      ? validMetrics.find((m) => m.name === metric)!
      : (validMetrics[0] ?? null);

    const nextMetric = nextMetricObj?.name ?? '';
    const nextGrain = nextMetricObj?.grain ?? 'row';
    const compatibleGroups = validGroups.filter((g) =>
      g.grains.includes(nextGrain),
    );
    const groupStillValid = compatibleGroups.some((g) => g.name === groupBy);
    const nextGroupBy = groupStillValid
      ? groupBy
      : (compatibleGroups[0]?.name ?? validGroups[0]?.name ?? '');

    if (!metricStillValid || datasetChanged) {
      setMetric(nextMetric);
      if (nextMetricObj?.kind !== 'binary') {
        setCompareMode('two');
      }
    }
    if (!groupStillValid || datasetChanged) {
      setGroupBy(nextGroupBy);
    }

    const matchingOverview =
      overviewData && overviewData.dataset_id === filters.dataset
        ? overviewData
        : null;
    if (
      nextGroupBy &&
      (!groupStillValid ||
        datasetChanged ||
        !groupA ||
        !groupB ||
        (filters.dataset !== 'novacart' && matchingOverview && groupA === groupB))
    ) {
      const [a, b] = getDefaultGroupPair(
        nextGroupBy,
        filterOptionsRef.current,
        matchingOverview,
        filters.dataset,
      );
      setGroupA(a);
      setGroupB(b);
    }
  }, [
    filters.dataset,
    options,
    overviewData,
    preset,
    metric,
    groupBy,
    groupA,
    groupB,
  ]);

  // Apply blindspot or overview check preset once per preset object and run immediately.
  useEffect(() => {
    if (!preset || preset.module !== 'hypothesis') {
      appliedPresetRef.current = null;
      return;
    }
    if (appliedPresetRef.current === preset) return;

    const p = preset.params;
    const targetDataset = preset.filters.dataset || 'novacart';
    const nextMetric =
      typeof p.metric === 'string' && p.metric.length > 0 ? p.metric : 'converted';
    const nextGroupBy =
      typeof p.group_by === 'string' && p.group_by.length > 0 ? p.group_by : 'month';
    const nextAlpha =
      typeof p.alpha === 'number' && p.alpha > 0 && p.alpha < 1 ? p.alpha : 0.05;

    const rawGroups = Array.isArray(p.groups)
      ? p.groups.filter((g): g is string => typeof g === 'string' && g.length > 0)
      : [];

    const matchedMetricOpt =
      options && options.dataset === targetDataset
        ? options.hypothesis.metrics.find((m) => m.name === nextMetric)
        : undefined;
    const isBinary = matchedMetricOpt
      ? matchedMetricOpt.kind === 'binary'
      : nextMetric === 'converted';

    const hasTwoGroups = rawGroups.length === 2;
    const nextMode: CompareMode = !hasTwoGroups && isBinary ? 'all' : 'two';

    // For uploaded datasets with a continuous preset that omits `groups`,
    // wait until `overviewData` (or options) loads so we have valid group choices.
    if (
      nextMode === 'two' &&
      !hasTwoGroups &&
      targetDataset !== 'novacart' &&
      (!overviewData || overviewData.dataset_id !== targetDataset)
    ) {
      setMetric(nextMetric);
      setGroupBy(nextGroupBy);
      setCompareMode(nextMode);
      setAlpha(nextAlpha);
      return;
    }

    const matchingOverview =
      overviewData && overviewData.dataset_id === targetDataset
        ? overviewData
        : overviewRef.current;
    const fallbackPair = getDefaultGroupPair(
      nextGroupBy,
      filterOptionsRef.current,
      matchingOverview,
      targetDataset,
    );
    const nextGroupA = hasTwoGroups ? rawGroups[0] : fallbackPair[0];
    const nextGroupB = hasTwoGroups ? rawGroups[1] : fallbackPair[1];

    setMetric(nextMetric);
    setGroupBy(nextGroupBy);
    setCompareMode(nextMode);
    setGroupA(nextGroupA);
    setGroupB(nextGroupB);
    setAlpha(nextAlpha);

    appliedPresetRef.current = preset;

    const req: HypothesisRequest = {
      filters: preset.filters,
      metric: nextMetric,
      group_by: nextGroupBy,
      alpha: nextAlpha,
      ...(nextMode === 'two' ? { groups: [nextGroupA, nextGroupB] } : {}),
    };
    const controller = executeRun(req);
    return () => {
      controller.abort();
      if (abortRef.current === controller) {
        abortRef.current = null;
        setLoading(false);
      }
      if (appliedPresetRef.current === preset) {
        appliedPresetRef.current = null;
      }
    };
  }, [preset, options, overviewData, executeRun]);

  const handleMetricChange = (nextMetric: string) => {
    setMetric(nextMetric);
    const nextMetricOpt = metricOptions.find((m) => m.name === nextMetric);
    const nextIsBinary = nextMetricOpt?.kind === 'binary';
    const nextGrain = nextMetricOpt?.grain ?? 'row';

    if (!nextIsBinary && compareMode === 'all') {
      setCompareMode('two');
    }

    const currentGroupOpt = groupByOptions.find((g) => g.name === groupBy);
    if (currentGroupOpt && !currentGroupOpt.grains.includes(nextGrain)) {
      const firstValid = groupByOptions.find((g) =>
        g.grains.includes(nextGrain),
      );
      const nextGroupBy = firstValid?.name ?? groupByOptions[0]?.name ?? '';
      setGroupBy(nextGroupBy);
      const [a, b] = getDefaultGroupPair(
        nextGroupBy,
        filterOptions,
        overviewData,
        filters.dataset,
      );
      setGroupA(a);
      setGroupB(b);
    }
  };

  const handleGroupByChange = (nextGroupBy: string) => {
    setGroupBy(nextGroupBy);
    const [a, b] = getDefaultGroupPair(
      nextGroupBy,
      filterOptions,
      overviewData,
      filters.dataset,
    );
    setGroupA(a);
    setGroupB(b);
  };

  const hasValidVocabulary =
    metricOptions.length > 0 && groupByOptions.length > 0;
  const sameGroupSelected =
    compareMode === 'two' && (groupA === groupB || !groupA || !groupB);

  const handleSubmit = () => {
    if (!hasValidVocabulary) {
      setError({
        code: 'insufficient_data',
        message:
          'Hypothesis testing requires at least one numeric metric and one categorical or date grouping column.',
      });
      return;
    }
    if (sameGroupSelected) {
      setError({
        code: 'bad_filter',
        message: 'Choose two different groups for Group A and Group B.',
      });
      return;
    }
    const req: HypothesisRequest = {
      filters,
      metric,
      group_by: groupBy,
      alpha,
      ...(compareMode === 'two' ? { groups: [groupA, groupB] } : {}),
    };
    executeRun(req);
  };

  const activeMetricHint = activeMetricMeta
    ? `${activeMetricMeta.kind === 'binary' ? 'Binary' : 'Continuous'} · per ${activeMetricMeta.grain}`
    : undefined;
  const narrowed = response ? narrowHypothesisResult(response.result) : null;
  const charts = (response?.charts ?? {}) as HypothesisChartsPayload;

  return (
    <div className="min-w-0 space-y-5">
      {/* Configuration Form */}
      <form
        onSubmit={(e) => {
          e.preventDefault();
          handleSubmit();
        }}
        className="rounded-lg border border-border bg-surface p-5 shadow-card"
      >
        {!loadingOptions && options && !hasValidVocabulary ? (
          <div className="rounded-md border border-dashed border-border-strong bg-surface-subtle p-4 text-xs text-ink-muted">
            Hypothesis testing requires at least one numeric metric and one grouping
            column (categorical with 2–50 values or a date column).
          </div>
        ) : (
          <div className="flex flex-wrap items-end gap-4">
            <div className="min-w-[210px] flex-1">
              <div className="flex items-center justify-between gap-2">
                <label
                  htmlFor="hypothesis-metric"
                  className="text-[11px] font-semibold uppercase tracking-wider text-ink-muted"
                >
                  Metric
                </label>
                {activeMetricHint && (
                  <span className="text-[10px] text-ink-muted">
                    {activeMetricHint}
                  </span>
                )}
              </div>
              <select
                id="hypothesis-metric"
                data-testid="hypothesis-metric"
                value={metric}
                disabled={loadingOptions || metricOptions.length === 0}
                onChange={(e) => handleMetricChange(e.target.value)}
                className="mt-1.5 w-full rounded-md border border-border bg-surface-subtle px-3 py-2 text-xs font-medium text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:opacity-60"
              >
                {metricOptions.map((opt) => (
                  <option key={opt.name} value={opt.name}>
                    {opt.label || opt.name}
                  </option>
                ))}
              </select>
            </div>

            <div className="min-w-[165px] flex-1">
              <label
                htmlFor="hypothesis-group-by"
                className="block text-[11px] font-semibold uppercase tracking-wider text-ink-muted"
              >
                Group By
              </label>
              <select
                id="hypothesis-group-by"
                data-testid="hypothesis-group-by"
                value={groupBy}
                disabled={loadingOptions || groupByOptions.length === 0}
                onChange={(e) => handleGroupByChange(e.target.value)}
                className="mt-1.5 w-full rounded-md border border-border bg-surface-subtle px-3 py-2 text-xs font-medium text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:opacity-60"
              >
                {groupByOptions.map((opt) => {
                  const disabled = !opt.grains.includes(activeGrain);
                  const label = formatGroupByLabel(opt.name);
                  return (
                    <option key={opt.name} value={opt.name} disabled={disabled}>
                      {disabled
                        ? `${label} (${opt.grains.join('/')} only)`
                        : label}
                    </option>
                  );
                })}
              </select>
            </div>

            <div>
              <span className="block text-[11px] font-semibold uppercase tracking-wider text-ink-muted">
                Comparison Scope
              </span>
              <div className="mt-1.5 inline-flex rounded-md border border-border bg-surface-subtle p-0.5">
                <button
                  type="button"
                  aria-pressed={compareMode === 'two'}
                  data-testid="hypothesis-mode-two"
                  onClick={() => setCompareMode('two')}
                  className={`rounded-sm px-2.5 py-1.5 text-xs font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent ${
                    compareMode === 'two'
                      ? 'bg-accent text-surface shadow-card'
                      : 'text-ink-secondary hover:text-ink'
                  }`}
                >
                  Two groups
                </button>
                <button
                  type="button"
                  aria-pressed={compareMode === 'all'}
                  data-testid="hypothesis-mode-all"
                  disabled={!binaryMetric}
                  title={
                    binaryMetric
                      ? 'Compare every group against the pooled rate with BH-FDR'
                      : 'All-groups BH-FDR requires a binary (0/1) metric'
                  }
                  onClick={() => setCompareMode('all')}
                  className={`rounded-sm px-2.5 py-1.5 text-xs font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:cursor-not-allowed disabled:opacity-45 ${
                    compareMode === 'all'
                      ? 'bg-accent text-surface shadow-card'
                      : 'text-ink-secondary hover:text-ink'
                  }`}
                >
                  All groups (BH-FDR)
                </button>
              </div>
            </div>

            {compareMode === 'two' && (
              <>
                <div className="min-w-[140px]">
                  <label
                    htmlFor="hypothesis-group-a"
                    className="block text-[11px] font-semibold uppercase tracking-wider text-ink-muted"
                  >
                    Group A (Baseline)
                  </label>
                  <select
                    id="hypothesis-group-a"
                    data-testid="hypothesis-group-a"
                    value={groupA}
                    disabled={groupChoices.length === 0}
                    onChange={(e) => setGroupA(e.target.value)}
                    className={`mt-1.5 w-full rounded-md border bg-surface-subtle px-3 py-2 text-xs font-medium text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent ${
                      sameGroupSelected ? 'border-critical' : 'border-border'
                    }`}
                  >
                    {groupChoices.map((choice) => (
                      <option key={choice} value={choice}>
                        {choice}
                      </option>
                    ))}
                  </select>
                </div>

                <div className="min-w-[140px]">
                  <label
                    htmlFor="hypothesis-group-b"
                    className="block text-[11px] font-semibold uppercase tracking-wider text-ink-muted"
                  >
                    Group B (Variant)
                  </label>
                  <select
                    id="hypothesis-group-b"
                    data-testid="hypothesis-group-b"
                    value={groupB}
                    disabled={groupChoices.length === 0}
                    onChange={(e) => setGroupB(e.target.value)}
                    className={`mt-1.5 w-full rounded-md border bg-surface-subtle px-3 py-2 text-xs font-medium text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent ${
                      sameGroupSelected ? 'border-critical' : 'border-border'
                    }`}
                  >
                    {groupChoices.map((choice) => (
                      <option key={choice} value={choice}>
                        {choice}
                      </option>
                    ))}
                  </select>
                </div>
              </>
            )}

            <div className="w-[125px]">
              <label
                htmlFor="hypothesis-alpha"
                className="block text-[11px] font-semibold uppercase tracking-wider text-ink-muted"
              >
                Alpha <span className="normal-case">(α)</span>
              </label>
              <select
                id="hypothesis-alpha"
                data-testid="hypothesis-alpha"
                value={String(alpha)}
                onChange={(e) => setAlpha(Number(e.target.value))}
                className="mt-1.5 w-full rounded-md border border-border bg-surface-subtle px-3 py-2 text-xs font-medium text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
              >
                {alphaOptions.map((opt) => (
                  <option key={opt.value} value={String(opt.value)}>
                    {opt.label}
                  </option>
                ))}
              </select>
            </div>

            <button
              type="submit"
              data-testid="hypothesis-run"
              disabled={loading || loadingOptions || !hasValidVocabulary || sameGroupSelected}
              className="inline-flex items-center gap-2 rounded-md bg-accent px-4 py-2 text-xs font-semibold text-surface shadow-card transition-colors hover:bg-accent-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:cursor-not-allowed disabled:opacity-60"
            >
              {loading ? 'Running…' : 'Run Test'}
            </button>
          </div>
        )}

        {hasValidVocabulary && sameGroupSelected && groupChoices.length > 0 && (
          <p
            role="alert"
            data-testid="hypothesis-same-group-warning"
            className="mt-2.5 text-xs font-medium text-critical"
          >
            Group A and Group B must be different to run a two-group comparison.
          </p>
        )}

        {hasValidVocabulary && !binaryMetric && !sameGroupSelected && (
          <p className="mt-2.5 text-[11px] text-ink-muted">
            Auto-selection evaluates sample size, skewness, and normality to pick between
            Welch&apos;s t-test and Mann-Whitney U. Multi-group BH-FDR is available for
            binary metrics.
          </p>
        )}
      </form>

      {error && <ModuleErrorBanner error={error} onRetry={handleSubmit} />}

      {loading && !response && (
        <div className="rounded-lg border border-border bg-surface p-8 text-center text-xs text-ink-muted shadow-card">
          Running hypothesis test and bootstrap resampling…
        </div>
      )}

      {!loading && !error && !response && (
        <div className="rounded-lg border border-dashed border-border-strong bg-surface-subtle p-8 text-center">
          <p className="text-sm font-medium text-ink">
            Configure a comparison and click Run Test
          </p>
          <p className="mt-1 text-xs text-ink-muted">
            Current global filters from the header bar apply automatically to the query cohort.
          </p>
        </div>
      )}

      {response && !narrowed && (
        <div className="space-y-4">
          <div className="rounded-lg border border-warning/30 bg-warning-subtle px-4 py-3 text-xs text-ink">
            <span className="font-semibold text-warning">
              ▲ Unrecognized Hypothesis Result Shape:{' '}
            </span>
            <span className="font-mono">
              {String(response.result.test ?? 'unknown')}
            </span>
            . Displaying the dual-audience interpretation and raw result payload below.
          </div>

          <InterpretationCard
            interpretation={response.interpretation}
            sql={response.sql}
            sqlTitle="Stat Lab · Hypothesis & A/B"
            onInspectSql={onInspectSql}
          />

          <pre className="overflow-x-auto rounded-lg border border-border bg-surface p-4 font-mono text-xs text-ink-secondary shadow-card">
            {JSON.stringify(response.result, null, 2)}
          </pre>
        </div>
      )}

      {response && narrowed && (
        <div className="space-y-4">
          {/* Test Selection & Verdict Banner */}
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-border bg-surface px-5 py-3.5 shadow-card">
            <div className="min-w-0 flex-1 space-y-1">
              <div className="flex flex-wrap items-center gap-2">
                <span className="rounded-sm bg-accent-subtle px-2 py-0.5 text-[11px] font-semibold text-accent-ink">
                  {testDisplayName(narrowed.test)}
                </span>
                {'significant' in narrowed ? (
                  <span
                    className={`inline-flex items-center gap-1 rounded-sm border px-2 py-0.5 text-[11px] font-semibold ${
                      narrowed.significant
                        ? 'border-signal/25 bg-signal-subtle text-signal'
                        : 'border-border-strong bg-noise-subtle text-noise'
                    }`}
                  >
                    <span aria-hidden="true">
                      {narrowed.significant ? '●' : '○'}
                    </span>
                    {narrowed.significant
                      ? `Statistically Significant (α = ${narrowed.alpha})`
                      : `Within Sampling Noise (α = ${narrowed.alpha})`}
                  </span>
                ) : (
                  <span
                    className={`inline-flex items-center gap-1 rounded-sm border px-2 py-0.5 text-[11px] font-semibold ${
                      narrowed.n_significant > 0
                        ? 'border-signal/25 bg-signal-subtle text-signal'
                        : 'border-border-strong bg-noise-subtle text-noise'
                    }`}
                  >
                    <span aria-hidden="true">
                      {narrowed.n_significant > 0 ? '●' : '○'}
                    </span>
                    {narrowed.n_significant} of {narrowed.groups.length} significant after BH-FDR
                  </span>
                )}
              </div>
              <p className="text-xs text-ink-secondary">
                <span className="font-semibold text-ink">Why this test: </span>
                {narrowed.reason}
              </p>
            </div>
            {loading && (
              <span className="rounded-sm bg-accent-subtle px-2 py-0.5 text-[11px] font-medium text-accent-ink">
                Updating…
              </span>
            )}
          </div>

          <InterpretationCard
            interpretation={response.interpretation}
            sql={response.sql}
            sqlTitle="Stat Lab · Hypothesis & A/B"
            onInspectSql={onInspectSql}
          />

          {narrowed.test === 'two_proportion_z' && (
            <BinaryResultView result={narrowed} charts={charts} />
          )}

          {(narrowed.test === 'welch_t' || narrowed.test === 'mann_whitney_u') && (
            <ContinuousResultView
              result={narrowed}
              charts={charts}
              metric={runMetric}
            />
          )}

          {narrowed.test === 'bh_fdr_vs_pooled' && (
            <MultiGroupResultView result={narrowed} charts={charts} />
          )}
        </div>
      )}
    </div>
  );
}
