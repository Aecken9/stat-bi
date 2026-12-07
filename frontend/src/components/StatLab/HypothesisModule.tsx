import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import type { Data, Layout, Shape } from 'plotly.js';
import { post } from '../../api/client';
import { theme } from '../../theme';
import { ConceptButton, Term } from '../explain';
import { ChannelBreakdown } from './ChannelBreakdown';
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
import { quarterWindow } from './quarters';
import {
  ALPHA_OPTIONS,
  narrowHypothesisResult,
  type BinaryHypothesisResult,
  type ContinuousHypothesisResult,
  type DatasetOverviewResponse,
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
import {
  getDefaultGroupPair,
  getGroupChoices,
  groupByLabel,
  isNovaCart,
  metricUnit,
  pickDefault,
  presetRequest,
  reachableChoices,
  unitText,
  type HypothesisMetric,
} from './vocabulary';

export interface HypothesisModuleProps {
  filters: Filters;
  /** Vocabulary of the active dataset; the workbench remounts on dataset change. */
  options: StatLabOptionsResponse;
  /** Uploads only: row counts per period for date groupings; group values come from `options`. */
  overview: DatasetOverviewResponse | null;
  overviewError: string | null;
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
  }

  return {
    data: [barTrace],
    layout: {
      bargap: 0.04,
      showlegend: false,
      margin: { l: 48, r: 16, t: 10, b: 44 },
      xaxis: { title: { text: xAxisTitle } },
      yaxis: { title: { text: 'Bootstrap count' }, rangemode: 'tozero' },
      shapes,
    },
  };
}

/** Names the bootstrap chart's lines outside the plot, where no label can cover a bar. */
function BootstrapLegend({
  observed,
  hasInterval,
  ciLevel,
}: {
  observed: string | null;
  hasInterval: boolean;
  ciLevel: string;
}) {
  return (
    <div
      data-testid="bootstrap-legend"
      className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] tabular-nums text-ink-secondary"
    >
      {observed !== null && (
        <span className="inline-flex items-center gap-1.5 font-medium text-accent-ink">
          <span aria-hidden="true" className="inline-block w-3.5 border-t-2 border-accent-hover" />
          Observed {observed}
        </span>
      )}
      <span className="inline-flex items-center gap-1.5">
        <span
          aria-hidden="true"
          className="inline-block w-3.5 border-t-2 border-dashed border-ink-muted"
        />
        Null (0)
      </span>
      {hasInterval && (
        <span className="inline-flex items-center gap-1.5">
          <span
            aria-hidden="true"
            className="inline-block h-2.5 w-3.5 border-x border-dotted border-accent bg-accent-subtle"
          />
          {ciLevel} CI
        </span>
      )}
    </div>
  );
}

function BinaryResultView({
  result,
  charts,
  rateLabel,
  countLabel,
}: {
  result: BinaryHypothesisResult;
  charts: HypothesisChartsPayload;
  rateLabel: string;
  countLabel: string;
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
      yaxis: { title: { text: rateLabel }, rangemode: 'tozero' },
    };
    return { data, layout };
  }, [groups, rateLabel]);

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
            <Term id="confidence_interval">{ciLevel} CI</Term>:{' '}
            {formatInterval(result.ci_low, result.ci_high, (v) => `${v >= 0 ? '+' : ''}${v.toFixed(2)} pp`)}
          </div>
          <div className="mt-0.5 tabular-nums text-[11px] text-ink-muted">
            Relative lift: {formatPercent(result.relative_lift_pct, 1, true)} (
            <Term id="pp_vs_pct">pp vs. %</Term>)
          </div>
        </div>

        <div className="rounded-lg border border-border bg-surface p-4 shadow-card">
          <div className="text-[11px] font-medium text-ink-muted">
            Test Statistic &amp; <Term id="p_value">p-Value</Term>
          </div>
          <div className="mt-1 tabular-nums text-xl font-semibold text-ink">
            p = {formatPValue(result.p_value)}
          </div>
          <div className="mt-1 tabular-nums text-xs text-ink-secondary">
            z = {formatNum(result.z, 3)}
          </div>
          <div className="mt-0.5 tabular-nums text-[11px] text-ink-muted">
            Threshold <Term id="alpha">α</Term> = {result.alpha}
          </div>
        </div>

        <div className="rounded-lg border border-border bg-surface p-4 shadow-card">
          <div className="text-[11px] font-medium text-ink-muted">
            <Term id="effect_size">Effect Size</Term>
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
            <Term id="power">Power</Term> &amp; <Term id="mde">MDE</Term> (80% Power)
          </div>
          <div className="mt-1 tabular-nums text-xl font-semibold text-ink">
            {formatPower(result.power)}
          </div>
          <div className="mt-1 tabular-nums text-xs text-ink-secondary">
            <Term id="mde">MDE</Term>: {formatPp(result.mde_pp, 2, false)}
          </div>
          <div className="mt-0.5 text-[11px] text-ink-muted">
            Achieved power at observed lift
          </div>
        </div>
      </div>

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <div className="min-w-0 overflow-hidden rounded-lg border border-border bg-surface p-4 shadow-card">
          <h4 className="text-xs font-semibold uppercase tracking-wider text-ink-muted">
            Group Rates with {ciLevel}{' '}
            <Term id="wilson_interval">Wilson CIs</Term>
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
            <Term id="bootstrap">Bootstrap</Term> Difference Distribution
          </h4>
          <BootstrapLegend
            observed={isFiniteNumber(result.diff_pp) ? formatPp(result.diff_pp) : null}
            hasInterval={isFiniteNumber(result.ci_low) && isFiniteNumber(result.ci_high)}
            ciLevel={ciLevel}
          />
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
              <th className="px-4 py-2.5 text-right">{countLabel}</th>
              <th className="px-4 py-2.5 text-right">Successes</th>
              <th className="px-4 py-2.5 text-right">Rate</th>
              <th className="px-4 py-2.5 text-right">
                {ciLevel} <Term id="wilson_interval">Wilson CI</Term>
              </th>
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
  dataset,
}: {
  result: ContinuousHypothesisResult;
  charts: HypothesisChartsPayload;
  metric: string;
  dataset: string;
}) {
  const unit = metricUnit(dataset, metric);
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

  const unitLabel = unitText(unit) || metric;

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
            <Term id="confidence_interval">{ciLevel} CI</Term>:{' '}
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
            Test Statistic &amp; <Term id="p_value">p-Value</Term>
          </div>
          <div className="mt-1 tabular-nums text-xl font-semibold text-ink">
            p = {formatPValue(result.p_value)}
          </div>
          <div className="mt-1 tabular-nums text-xs text-ink-secondary">
            {statLabel} = {formatNum(statValue, 3)}
            {isFiniteNumber(result.df) ? ` · df = ${result.df.toFixed(1)}` : ''}
          </div>
          <div className="mt-0.5 tabular-nums text-[11px] text-ink-muted">
            Threshold <Term id="alpha">α</Term> = {result.alpha}
          </div>
        </div>

        <div className="rounded-lg border border-border bg-surface p-4 shadow-card">
          <div className="text-[11px] font-medium text-ink-muted">
            <Term id="effect_size">Effect Size</Term>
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
            <Term id="power">Power</Term> &amp; <Term id="mde">MDE</Term> (80% Power)
          </div>
          <div className="mt-1 tabular-nums text-xl font-semibold text-ink">
            {formatPower(result.power)}
          </div>
          <div className="mt-1 tabular-nums text-xs text-ink-secondary">
            <Term id="mde">MDE</Term>: {formatMde()}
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
            Group {isRankTest ? 'Medians' : 'Means'} &amp;{' '}
            <Term id="confidence_interval">{ciLevel} CIs</Term>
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
            <Term id="bootstrap">Bootstrap</Term> Difference Distribution
          </h4>
          <BootstrapLegend
            observed={
              isFiniteNumber(result.diff) ? formatMetricValue(result.diff, unit, true) : null
            }
            hasInterval={isFiniteNumber(result.ci_low) && isFiniteNumber(result.ci_high)}
            ciLevel={ciLevel}
          />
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

    if (showShrunkOnFunnel) {
      const withShrunk = groups.filter((g) => isFiniteNumber(g.shrunk_pct));
      if (withShrunk.length > 0) {
        traces.push({
          type: 'scatter',
          mode: 'markers',
          name: 'Small-sample adjusted',
          x: withShrunk.map((g) => g.n),
          y: withShrunk.map((g) => g.shrunk_pct as number),
          text: withShrunk.map((g) => g.name),
          marker: {
            // Wider than the status markers drawn over it, so neither hides the other.
            size: 14,
            color: theme.colors.accent,
            symbol: 'x-thin',
            line: { color: theme.colors.accent, width: 1.5 },
          },
          hovertemplate:
            '<b>%{text}</b> (small-sample adjusted)<br>n = %{x:,}<br>Adjusted rate: %{y:.2f}%<extra></extra>',
        });
      }
    }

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
          '<b>%{text}</b><br>n = %{x:,}<br>Raw rate: %{y:.2f}%<br>Small-sample adjusted: %{customdata[0]}<br>p = %{customdata[1]} · q = %{customdata[2]}<extra></extra>',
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
          '<b>%{text}</b><br>n = %{x:,}<br>Raw rate: %{y:.2f}%<br>Small-sample adjusted: %{customdata[0]}<br>p = %{customdata[1]} · q = %{customdata[2]}<extra></extra>',
      });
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
            Surviving <Term id="bh_fdr">BH-FDR</Term>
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
            Minimum <Term id="bh_fdr">q-Value</Term>
          </div>
          <div className="mt-1 tabular-nums text-xl font-semibold text-ink">
            {formatPValue(minQ)}
          </div>
          <div className="mt-1 text-xs text-ink-secondary">
            Smallest adjusted p-value
          </div>
        </div>

        <div className="rounded-lg border border-border bg-surface p-4 shadow-card">
          <div className="text-[11px] font-medium text-ink-muted">
            Rate Adjustment
          </div>
          <div className="mt-1 text-sm font-semibold text-ink">
            <Term id="eb_shrinkage">Small-sample adjusted</Term>
          </div>
          <div className="mt-1 text-xs text-ink-secondary">
            Pulls noisy small-n groups toward typical rate
          </div>
        </div>
      </div>

      <div className="min-w-0 overflow-hidden rounded-lg border border-border bg-surface p-4 shadow-card">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h4 className="text-xs font-semibold uppercase tracking-wider text-ink-muted">
            <Term id="funnel_plot">Funnel Plot</Term> (Rate vs. Sample Size)
          </h4>
          <label className="inline-flex cursor-pointer items-center gap-1.5 text-xs text-ink-secondary">
            <input
              type="checkbox"
              checked={showShrunkOnFunnel}
              onChange={(e) => setShowShrunkOnFunnel(e.target.checked)}
              className="rounded border-border-strong text-accent focus:ring-accent"
            />
            Show small-sample adjusted markers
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
              <th className="px-4 py-2.5 text-right">
                <Term id="confidence_interval">{ciLevel} CI</Term>
              </th>
              <th className="px-4 py-2.5 text-right">
                <Term id="eb_shrinkage">Adjusted Rate</Term>
              </th>
              <th className="px-4 py-2.5 text-right">
                <Term id="p_value">p-Value</Term>
              </th>
              <th className="px-4 py-2.5 text-right">
                <Term id="bh_fdr">BH q-Value</Term>
              </th>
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

function asGroupPair(value: unknown): [string, string] | null {
  if (!Array.isArray(value) || value.length !== 2) return null;
  const [a, b]: unknown[] = value;
  return typeof a === 'string' && typeof b === 'string' ? [a, b] : null;
}

function firstGroupBy(
  options: StatLabOptionsResponse,
  metric: HypothesisMetric | undefined,
): string {
  const compatible = options.hypothesis.group_by.filter(
    (g) => !metric || g.grains.includes(metric.grain),
  );
  return pickDefault(
    options.dataset,
    compatible.map((g) => g.name),
    'month',
  );
}

export function HypothesisModule({
  filters,
  options,
  overview,
  overviewError,
  preset,
  onInspectSql,
}: HypothesisModuleProps) {
  const dataset = options.dataset;
  const metricOptions = options.hypothesis.metrics;
  const groupByOptions = options.hypothesis.group_by;

  const [metric, setMetric] = useState<string>(() =>
    pickDefault(
      dataset,
      metricOptions.map((m) => m.name),
      'converted',
    ),
  );
  const [groupBy, setGroupBy] = useState<string>(() =>
    firstGroupBy(
      options,
      metricOptions.find((m) => m.name === metric),
    ),
  );
  const [compareMode, setCompareMode] = useState<CompareMode>('two');
  // null = follow the default pair for the current group-by (it can change late:
  // an upload's row counts per period come with its overview).
  const [pickedPair, setPickedPair] = useState<[string, string] | null>(null);
  const [alpha, setAlpha] = useState<number>(0.05);

  const [response, setResponse] = useState<HypothesisResponse | null>(null);
  const [runMetric, setRunMetric] = useState<string>(metric);
  const [runRequest, setRunRequest] = useState<HypothesisRequest | null>(null);
  const [loading, setLoading] = useState<boolean>(false);
  const [error, setError] = useState<ModuleErrorState | null>(null);

  const abortRef = useRef<AbortController | null>(null);

  const activeMetricMeta = metricOptions.find((m) => m.name === metric) ?? null;
  const binaryMetric = activeMetricMeta?.kind === 'binary';
  const mode: CompareMode = binaryMetric ? compareMode : 'two';

  const groupSource = useMemo(
    () => ({ options, filters, overview }),
    [options, filters, overview],
  );
  const [groupA, groupB] = pickedPair ?? getDefaultGroupPair(groupBy, groupSource);
  const groupChoices = useMemo(() => {
    const merged = getGroupChoices(groupBy, groupSource);
    if (groupA && !merged.includes(groupA)) merged.unshift(groupA);
    if (groupB && !merged.includes(groupB)) merged.push(groupB);
    return merged;
  }, [groupBy, groupSource, groupA, groupB]);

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
        setRunRequest(payload);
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

  // Mirror a blindspot or overview-check preset in the form and run it as sent
  // (StrictMode-safe).
  useEffect(() => {
    if (!preset) return;

    const p = preset.params;
    if (typeof p.metric === 'string') setMetric(p.metric);
    if (typeof p.group_by === 'string') setGroupBy(p.group_by);
    const pair = asGroupPair(p.groups);
    setPickedPair(pair);
    setCompareMode(pair ? 'two' : 'all');
    setAlpha(typeof p.alpha === 'number' ? p.alpha : 0.05);

    const controller = executeRun(presetRequest<HypothesisRequest>(preset));
    return () => {
      controller.abort();
      if (abortRef.current === controller) {
        abortRef.current = null;
        setLoading(false);
      }
    };
  }, [preset, executeRun]);

  const handleMetricChange = (nextMetric: string) => {
    setMetric(nextMetric);
    const next = metricOptions.find((m) => m.name === nextMetric);
    if (next?.kind !== 'binary') setCompareMode('two');
    const current = groupByOptions.find((g) => g.name === groupBy);
    if (next && current && !current.grains.includes(next.grain)) {
      setGroupBy(firstGroupBy(options, next));
      setPickedPair(null);
    }
  };

  const handleGroupByChange = (nextGroupBy: string) => {
    setGroupBy(nextGroupBy);
    setPickedPair(null);
  };

  const hasValidVocabulary =
    metricOptions.length > 0 && groupByOptions.length > 0;
  const awaitingGroups =
    mode === 'two' && !isNovaCart(dataset) && !overview && !overviewError;
  // A date filter can leave a date-part grouping with fewer than two periods.
  const tooFewGroups =
    mode === 'two' &&
    !awaitingGroups &&
    !overviewError &&
    reachableChoices(groupBy, groupChoices, groupSource).length < 2;
  const sameGroupSelected = mode === 'two' && Boolean(groupA) && groupA === groupB;
  const missingGroups = mode === 'two' && (!groupA || !groupB);

  const handleSubmit = () => {
    if (sameGroupSelected || missingGroups) {
      setError({
        code: 'bad_filter',
        message: 'Choose two different groups for Group A and Group B.',
      });
      return;
    }
    executeRun({
      filters,
      metric,
      group_by: groupBy,
      alpha,
      ...(mode === 'two' ? { groups: [groupA, groupB] } : {}),
    });
  };

  const activeMetricHint = activeMetricMeta
    ? `${binaryMetric ? 'Binary' : 'Continuous'} · per ${activeMetricMeta.grain}`
    : undefined;
  const narrowed = response ? narrowHypothesisResult(response.result) : null;
  const charts = (response?.charts ?? {}) as HypothesisChartsPayload;
  // Conversion compared between two quarters also gets its split by channel.
  const byQuarter =
    runRequest !== null &&
    isNovaCart(dataset) &&
    runRequest.metric === 'converted' &&
    runRequest.group_by === 'quarter';
  const channelWindow = byQuarter ? quarterWindow(runRequest.groups, runRequest.filters) : null;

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
        {!hasValidVocabulary ? (
          <div className="rounded-md border border-dashed border-border-strong bg-surface-subtle p-4 text-xs text-ink-muted">
            Hypothesis testing requires at least one numeric metric and one grouping
            column (categorical with 2–50 values or a date column).
          </div>
        ) : (
          <div className="flex flex-wrap items-end gap-4">
            <div className="min-w-[210px] flex-1">
              <div className="flex items-center justify-between gap-2">
                <span className="inline-flex items-center gap-1.5">
                  <label
                    htmlFor="hypothesis-metric"
                    className="text-[11px] font-semibold uppercase tracking-wider text-ink-muted"
                  >
                    Metric
                  </label>
                  <ConceptButton
                    id="input_hypothesis_metric"
                    label="Explain Metric input"
                  />
                </span>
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
                onChange={(e) => handleMetricChange(e.target.value)}
                className="mt-1.5 w-full rounded-md border border-border bg-surface-subtle px-3 py-2 text-xs font-medium text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
              >
                {metricOptions.map((opt) => (
                  <option key={opt.name} value={opt.name}>
                    {opt.label || opt.name}
                  </option>
                ))}
              </select>
            </div>

            <div className="min-w-[165px] flex-1">
              <div className="flex items-center gap-1.5">
                <label
                  htmlFor="hypothesis-group-by"
                  className="text-[11px] font-semibold uppercase tracking-wider text-ink-muted"
                >
                  Group By
                </label>
                <ConceptButton
                  id="input_hypothesis_group_by"
                  label="Explain Group By input"
                />
              </div>
              <select
                id="hypothesis-group-by"
                data-testid="hypothesis-group-by"
                value={groupBy}
                onChange={(e) => handleGroupByChange(e.target.value)}
                className="mt-1.5 w-full rounded-md border border-border bg-surface-subtle px-3 py-2 text-xs font-medium text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
              >
                {groupByOptions.map((opt) => {
                  const disabled =
                    activeMetricMeta !== null &&
                    !opt.grains.includes(activeMetricMeta.grain);
                  const label = groupByLabel(dataset, opt.name);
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
              <div className="flex items-center gap-1.5">
                <span className="text-[11px] font-semibold uppercase tracking-wider text-ink-muted">
                  Comparison Scope
                </span>
                <ConceptButton
                  id="input_comparison_scope"
                  label="Explain Comparison Scope"
                />
              </div>
              <div className="mt-1.5 inline-flex rounded-md border border-border bg-surface-subtle p-0.5">
                <button
                  type="button"
                  aria-pressed={mode === 'two'}
                  data-testid="hypothesis-mode-two"
                  onClick={() => setCompareMode('two')}
                  className={`rounded-sm px-2.5 py-1.5 text-xs font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent ${
                    mode === 'two'
                      ? 'bg-accent text-surface shadow-card'
                      : 'text-ink-secondary hover:text-ink'
                  }`}
                >
                  Two groups
                </button>
                <button
                  type="button"
                  aria-pressed={mode === 'all'}
                  data-testid="hypothesis-mode-all"
                  disabled={!binaryMetric}
                  title={
                    binaryMetric
                      ? 'Compare every group against the pooled rate with BH-FDR'
                      : 'All-groups BH-FDR requires a binary (0/1) metric'
                  }
                  onClick={() => setCompareMode('all')}
                  className={`rounded-sm px-2.5 py-1.5 text-xs font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:cursor-not-allowed disabled:opacity-45 ${
                    mode === 'all'
                      ? 'bg-accent text-surface shadow-card'
                      : 'text-ink-secondary hover:text-ink'
                  }`}
                >
                  All groups (BH-FDR)
                </button>
              </div>
            </div>

            {mode === 'two' && (
              <>
                <div className="min-w-[140px]">
                  <div className="flex items-center gap-1.5">
                    <label
                      htmlFor="hypothesis-group-a"
                      className="text-[11px] font-semibold uppercase tracking-wider text-ink-muted"
                    >
                      Group A (Baseline)
                    </label>
                    <ConceptButton
                      id="before_after_vs_ab"
                      label="Explain Baseline vs Variant"
                    />
                  </div>
                  <select
                    id="hypothesis-group-a"
                    data-testid="hypothesis-group-a"
                    value={groupA}
                    disabled={groupChoices.length === 0}
                    onChange={(e) => setPickedPair([e.target.value, groupB])}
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
                  <div className="flex items-center gap-1.5">
                    <label
                      htmlFor="hypothesis-group-b"
                      className="text-[11px] font-semibold uppercase tracking-wider text-ink-muted"
                    >
                      Group B (Variant)
                    </label>
                    <ConceptButton
                      id="before_after_vs_ab"
                      label="Explain before/after vs A/B test"
                    />
                  </div>
                  <select
                    id="hypothesis-group-b"
                    data-testid="hypothesis-group-b"
                    value={groupB}
                    disabled={groupChoices.length === 0}
                    onChange={(e) => setPickedPair([groupA, e.target.value])}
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
              <div className="flex items-center gap-1.5">
                <label
                  htmlFor="hypothesis-alpha"
                  className="text-[11px] font-semibold uppercase tracking-wider text-ink-muted"
                >
                  Alpha <span className="normal-case">(α)</span>
                </label>
                <ConceptButton id="input_alpha" label="Explain Alpha (α)" />
              </div>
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
              disabled={loading || tooFewGroups || sameGroupSelected || missingGroups}
              className="inline-flex items-center gap-2 rounded-md bg-accent px-4 py-2 text-xs font-semibold text-surface shadow-card transition-colors hover:bg-accent-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:cursor-not-allowed disabled:opacity-60"
            >
              {loading ? 'Running…' : 'Run Test'}
            </button>
          </div>
        )}

        {hasValidVocabulary && tooFewGroups && (
          <p className="mt-2.5 text-xs font-medium text-warning" aria-live="polite">
            Fewer than two groups fall in this date range. Widen it or choose another
            grouping.
          </p>
        )}

        {hasValidVocabulary && sameGroupSelected && !tooFewGroups && (
          <p
            role="alert"
            data-testid="hypothesis-same-group-warning"
            className="mt-2.5 text-xs font-medium text-critical"
          >
            Group A and Group B must be different to run a two-group comparison.
          </p>
        )}

        {hasValidVocabulary && awaitingGroups && (
          <p className="mt-2.5 text-[11px] text-ink-muted" aria-live="polite">
            Loading group values from the dataset overview…
          </p>
        )}

        {hasValidVocabulary && missingGroups && overviewError && (
          <p role="alert" className="mt-2.5 text-xs font-medium text-critical">
            Group values are unavailable because the dataset overview failed:{' '}
            {overviewError}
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

      {hasValidVocabulary && !loading && !error && !response && (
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

          {byQuarter && channelWindow && (
            <ChannelBreakdown
              filters={runRequest.filters}
              window={channelWindow}
              onInspectSql={onInspectSql}
            />
          )}
          {byQuarter && !channelWindow && (
            <p className="rounded-md border border-dashed border-border-strong bg-surface-subtle px-4 py-2.5 text-xs text-ink-muted">
              To see conversion split by channel, compare two consecutive quarters that the date
              filters cover whole.
            </p>
          )}

          {narrowed.test === 'two_proportion_z' && (
            <BinaryResultView
              result={narrowed}
              charts={charts}
              rateLabel={
                isNovaCart(dataset)
                  ? 'Conversion Rate (%)'
                  : `Rate of ${runMetric} = 1 (%)`
              }
              countLabel={isNovaCart(dataset) ? 'Sessions (n)' : 'Rows (n)'}
            />
          )}

          {(narrowed.test === 'welch_t' || narrowed.test === 'mann_whitney_u') && (
            <ContinuousResultView
              result={narrowed}
              charts={charts}
              metric={runMetric}
              dataset={dataset}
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
