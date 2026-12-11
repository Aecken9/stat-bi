import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import type { Data, Layout, Shape } from 'plotly.js';
import { post } from '../../api/client';
import { theme } from '../../theme';
import {
  ConceptButton,
  EvidenceBadge,
  Term,
  VerdictPill,
  type VerdictDirection,
} from '../explain';
import { ChannelBreakdown } from './ChannelBreakdown';
import { ChartFrame } from './ChartFrame';
import {
  formatCompactUsd,
  formatInt,
  formatInterval,
  formatMetricValue,
  formatNum,
  formatPStatement,
  formatPValue,
  formatPercent,
  formatPower,
  formatPp,
  formatSignedMinus,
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
  type ContinuousMethod,
  type DatasetOverviewResponse,
  type DollarImpact,
  type Filters,
  type HistogramPayload,
  type HypothesisChartsPayload,
  type HypothesisRequest,
  type HypothesisResponse,
  type ModuleErrorState,
  type MultiGroupHypothesisResult,
  type PowerAtTarget,
  type SqlTraceEntry,
  type StatLabOptionsResponse,
  type StatLabPreset,
  type StudyDesign,
  type Verdict,
} from './types';
import {
  defaultHypothesisThreshold,
  getDefaultGroupPair,
  getGroupChoices,
  groupByLabel,
  isDatePartGroupBy,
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

const CONTINUOUS_METHOD_OPTIONS: readonly {
  value: ContinuousMethod;
  label: string;
}[] = [
  { value: 'welch_bca', label: 'Mean (Welch t; cluster-robust if clustered)' },
  { value: 'quantile', label: 'Median difference (Quantile)' },
  { value: 'mann_whitney', label: 'Rank tendency (Mann–Whitney)' },
];

function testDisplayName(test: string, clusteredBy?: string | null): string {
  switch (test) {
    case 'two_proportion_z':
    case 'two_proportion_t_clustered':
      return clusteredBy ? 'Cluster-Robust Rate Test' : 'Two-Proportion Rate Test';
    case 'welch_t':
      return clusteredBy ? 'Cluster-Robust t on the Mean' : 'Welch t on the Mean';
    case 'quantile_diff':
      return 'Median Difference (Quantile)';
    case 'mann_whitney_u':
      return 'Mann–Whitney Rank Test';
    case 'bh_fdr_vs_pooled':
      return 'Multi-Group BH-FDR vs. Pooled Rate';
    default:
      return test;
  }
}

function designDisplayLabel(design: StudyDesign | null | undefined): string {
  switch (design) {
    case 'before_after':
      return 'Before/after (not randomized)';
    case 'randomized':
      return 'Randomized A/B test';
    case 'observational_groups':
    default:
      return 'Observational groups (not randomized)';
  }
}

function verdictDirection(verdict: Verdict | null | undefined): VerdictDirection {
  if (!verdict || !isFiniteNumber(verdict.estimate) || verdict.estimate === 0) {
    return 'neutral';
  }
  return verdict.estimate > 0 ? 'up' : 'down';
}

function formatVerdictUnit(
  value: number,
  unit: Verdict['unit'],
  signed = false,
): string {
  switch (unit) {
    case 'pp':
      return formatSignedMinus(formatPp(value, 2, signed));
    case 'pct':
      return formatSignedMinus(formatPercent(value, 1, signed));
    case 'usd':
      return formatSignedMinus(formatMetricValue(value, 'usd', signed));
    case 'ms':
      return formatSignedMinus(formatMetricValue(value, 'ms', signed));
    case 'count':
      return formatSignedMinus(formatMetricValue(value, 'count', signed));
    case 'units':
    default:
      return formatSignedMinus(formatMetricValue(value, 'number', signed));
  }
}

function verdictDetailText(verdict: Verdict | null | undefined): string | undefined {
  if (!verdict) return undefined;
  const parts: string[] = [];
  if (isFiniteNumber(verdict.ci_low) && isFiniteNumber(verdict.ci_high)) {
    const pct = Math.round(verdict.ci_level * 100);
    parts.push(
      `${pct}% CI ${formatInterval(verdict.ci_low, verdict.ci_high, (v) =>
        formatVerdictUnit(v, verdict.unit, true),
      )}`,
    );
  }
  if (isFiniteNumber(verdict.threshold)) {
    parts.push(`action threshold ±${formatVerdictUnit(verdict.threshold, verdict.unit)}`);
  }
  return parts.length > 0 ? parts.join(' · ') : undefined;
}

function MdeCallout({ mdeText }: { mdeText: string | null | undefined }) {
  if (!mdeText) return null;
  return (
    <div
      data-testid="hypothesis-mde-callout"
      className="flex flex-wrap items-center gap-x-2 gap-y-1 rounded-md border border-border bg-surface-subtle px-4 py-2.5 text-xs text-ink-secondary"
    >
      <span className="font-semibold text-ink">
        <Term id="mde">Detectable change</Term>:
      </span>
      <span>{mdeText}</span>
    </div>
  );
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
      className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-[13px] tabular-nums text-ink-secondary"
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
  verdict,
  powerAtTarget,
  mdeText,
  dollarImpact,
  clusteredBy,
}: {
  result: BinaryHypothesisResult;
  charts: HypothesisChartsPayload;
  rateLabel: string;
  countLabel: string;
  verdict: Verdict | null | undefined;
  powerAtTarget: PowerAtTarget | null | undefined;
  mdeText: string | null | undefined;
  dollarImpact: DollarImpact | null | undefined;
  clusteredBy: string | null | undefined;
}) {
  const groups = useMemo(
    () => result.groups ?? charts.group_rates ?? [],
    [result.groups, charts.group_rates],
  );
  const ciLevel = `${Math.round((1 - result.alpha) * 100)}%`;
  const isClustered = Boolean(clusteredBy);
  const statLabel = isClustered ? 't' : 'z';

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
          <div className="text-[13px] font-medium text-ink-muted">
            Difference (B − A)
          </div>
          <div className="mt-1 tabular-nums text-xl font-semibold text-ink">
            {formatSignedMinus(formatPp(result.diff_pp))}
          </div>
          <div className="mt-1 tabular-nums text-xs text-ink-secondary">
            <Term id="confidence_interval">{ciLevel} CI</Term>:{' '}
            {formatInterval(result.ci_low, result.ci_high, (v) =>
              formatSignedMinus(`${v >= 0 ? '+' : ''}${v.toFixed(2)} pp`),
            )}
          </div>
          <div className="mt-0.5 tabular-nums text-[13px] text-ink-muted">
            Relative: {formatSignedMinus(formatPercent(result.relative_lift_pct, 1, true))} (
            <Term id="pp_vs_pct">pp vs. %</Term>)
          </div>
        </div>

        <div className="rounded-lg border border-border bg-surface p-4 shadow-card">
          <div className="text-[13px] font-medium text-ink-muted">
            Test Statistic &amp; <Term id="p_value">p-Value</Term>
          </div>
          <div className="mt-1 tabular-nums text-xl font-semibold text-ink">
            {formatPStatement('p', result.p_value)}
          </div>
          <div className="mt-1 tabular-nums text-xs text-ink-secondary">
            {statLabel} = {formatSignedMinus(formatNum(result.z, 3))}
          </div>
          <div className="mt-0.5 tabular-nums text-[13px] text-ink-muted">
            {isFiniteNumber(verdict?.tost_p) && isFiniteNumber(verdict?.threshold) ? (
              <>
                <Term id="tost">TOST</Term> {formatPStatement('p', verdict.tost_p)} (±
                {formatVerdictUnit(verdict.threshold, verdict.unit)})
              </>
            ) : (
              <>
                Threshold <Term id="alpha">α</Term> = {result.alpha}
              </>
            )}
          </div>
        </div>

        <div
          data-testid="hypothesis-impact-card"
          className="rounded-lg border border-border bg-surface p-4 shadow-card"
        >
          {dollarImpact ? (
            <>
              <div className="text-[13px] font-medium text-ink-muted">
                Est. Monthly Impact
              </div>
              <div className="mt-1 tabular-nums text-xl font-semibold text-ink">
                {formatCompactUsd(dollarImpact.per_month, true)}/mo
              </div>
              <div className="mt-1 tabular-nums text-xs text-ink-secondary">
                {ciLevel} CI:{' '}
                {formatInterval(dollarImpact.ci_low, dollarImpact.ci_high, (v) =>
                  formatCompactUsd(v, true),
                )}
              </div>
              <div className="mt-0.5 text-[13px] text-ink-muted">
                If observed change held at this volume
              </div>
            </>
          ) : (
            <>
              <div className="text-[13px] font-medium text-ink-muted">
                <Term id="pp_vs_pct">Relative Change</Term>
              </div>
              <div className="mt-1 tabular-nums text-xl font-semibold text-ink">
                {formatSignedMinus(formatPercent(result.relative_lift_pct, 1, true))}
              </div>
              <div className="mt-1 tabular-nums text-xs text-ink-secondary">
                Absolute: {formatSignedMinus(formatPp(result.diff_pp))}
              </div>
              <div className="mt-0.5 text-[13px] text-ink-muted">
                No dollar value for this metric
              </div>
            </>
          )}
        </div>

        <div
          data-testid="hypothesis-mde-card"
          className="rounded-lg border border-border bg-surface p-4 shadow-card"
        >
          {powerAtTarget ? (
            <>
              <div className="text-[13px] font-medium text-ink-muted">
                <Term id="power">Power at Target</Term> &amp; <Term id="mde">MDE</Term>
              </div>
              <div className="mt-1 tabular-nums text-xl font-semibold text-ink">
                {formatPower(powerAtTarget.power)}
              </div>
              <div className="mt-1 tabular-nums text-xs text-ink-secondary">
                At ±{formatVerdictUnit(powerAtTarget.target, powerAtTarget.unit)} · 80% MDE:{' '}
                {formatPp(result.mde_pp, 2, false)}
              </div>
              <div className="mt-0.5 tabular-nums text-[13px] text-ink-muted">
                {isFiniteNumber(powerAtTarget.n_needed)
                  ? `~${formatInt(powerAtTarget.n_needed)}/group for 80% power`
                  : 'Planning power at your action threshold'}
              </div>
            </>
          ) : (
            <>
              <div className="text-[13px] font-medium text-ink-muted">
                <Term id="mde">Minimum Detectable Change</Term>
              </div>
              <div className="mt-1 tabular-nums text-xl font-semibold text-ink">
                {formatPp(result.mde_pp, 2, false)}
              </div>
              <div className="mt-1 tabular-nums text-xs text-ink-secondary">
                80% power at <Term id="alpha">α</Term> = {result.alpha}
              </div>
              <div className="mt-0.5 text-[13px] text-ink-muted">
                Set an action threshold for target power
              </div>
            </>
          )}
        </div>
      </div>

      <MdeCallout mdeText={mdeText} />

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <div className="min-w-0 overflow-hidden rounded-lg border border-border bg-surface p-4 shadow-card">
          <h4 className="text-xs font-semibold uppercase tracking-wider text-ink-muted">
            Group Rates with {ciLevel}{' '}
            {isClustered ? (
              <Term id="confidence_interval">Cluster-Robust CIs</Term>
            ) : (
              <Term id="wilson_interval">Wilson CIs</Term>
            )}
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
            {isClustered ? 'Cluster ' : ''}
            <Term id="bootstrap">Bootstrap</Term> Difference Distribution
          </h4>
          <BootstrapLegend
            observed={
              isFiniteNumber(result.diff_pp)
                ? formatSignedMinus(formatPp(result.diff_pp))
                : null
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
          <thead className="border-b border-border bg-surface-subtle text-[13px] font-semibold uppercase tracking-wider text-ink-muted">
            <tr>
              <th className="px-4 py-2.5">Group</th>
              <th className="px-4 py-2.5 text-right">{countLabel}</th>
              <th className="px-4 py-2.5 text-right">Successes</th>
              <th className="px-4 py-2.5 text-right">Rate</th>
              <th className="px-4 py-2.5 text-right">
                {ciLevel}{' '}
                {isClustered ? (
                  <Term id="confidence_interval">Cluster CI</Term>
                ) : (
                  <Term id="wilson_interval">Wilson CI</Term>
                )}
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
  verdict,
  powerAtTarget,
  mdeText,
  dollarImpact,
  clusteredBy,
}: {
  result: ContinuousHypothesisResult;
  charts: HypothesisChartsPayload;
  metric: string;
  dataset: string;
  verdict: Verdict | null | undefined;
  powerAtTarget: PowerAtTarget | null | undefined;
  mdeText: string | null | undefined;
  dollarImpact: DollarImpact | null | undefined;
  clusteredBy: string | null | undefined;
}) {
  const unit = metricUnit(dataset, metric);
  const groups = useMemo(
    () => result.groups ?? charts.group_summaries ?? [],
    [result.groups, charts.group_summaries],
  );
  const ciLevel = `${Math.round((1 - result.alpha) * 100)}%`;
  const isRankTest = result.test === 'mann_whitney_u';
  const isMedianTest = result.test === 'quantile_diff';
  const isClustered = Boolean(clusteredBy);
  const plotMedian = isMedianTest || isRankTest;

  const estimandLabel = isRankTest
    ? 'Rank tendency P(B > A)'
    : isMedianTest
      ? 'Median diff (B − A)'
      : 'Mean diff (B − A)';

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
        point: plotMedian ? g.median : g.mean,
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
        hovertemplate: `<b>%{x}</b><br>${plotMedian ? 'Median' : 'Mean'}: %{y:.2f}<extra></extra>`,
      },
    ];
    const layout: Partial<Layout> = {
      showlegend: false,
      margin: { l: 54, r: 16, t: 18, b: 40 },
      xaxis: { title: { text: 'Group' }, type: 'category' },
      yaxis: {
        title: { text: `${plotMedian ? 'Median' : 'Mean'} (${unitLabel})` },
      },
    };
    return { data, layout };
  }, [groups, plotMedian, unitLabel]);

  const bootstrapPlot = useMemo(
    () =>
      buildBootstrapHistogram(
        charts.bootstrap_diff,
        isRankTest ? (result.rank_biserial ?? null) : result.diff,
        result.ci_low,
        result.ci_high,
        isRankTest
          ? 'Bootstrap rank-biserial r'
          : `Bootstrap ${isMedianTest ? 'median' : 'mean'} difference (${unitLabel})`,
      ),
    [
      charts.bootstrap_diff,
      isRankTest,
      isMedianTest,
      result.rank_biserial,
      result.diff,
      result.ci_low,
      result.ci_high,
      unitLabel,
    ],
  );

  return (
    <div className="space-y-4">
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <div className="rounded-lg border border-border bg-surface p-4 shadow-card">
          <div className="text-[13px] font-medium text-ink-muted">
            {estimandLabel}
          </div>
          {isRankTest ? (
            <>
              <div className="mt-1 tabular-nums text-xl font-semibold text-ink">
                {isFiniteNumber(result.prob_superiority)
                  ? formatPower(result.prob_superiority)
                  : formatSignedMinus(formatNum(result.rank_biserial, 3, true))}
              </div>
              <div className="mt-1 tabular-nums text-xs text-ink-secondary">
                r = {formatSignedMinus(formatNum(result.rank_biserial, 3, true))} ·{' '}
                <Term id="confidence_interval">{ciLevel} CI</Term>{' '}
                {formatInterval(result.ci_low, result.ci_high, (v) =>
                  formatSignedMinus(formatNum(v, 3, true)),
                )}
              </div>
              <div className="mt-0.5 text-[13px] text-ink-muted">
                Chance a B row tends to exceed A (not medians)
              </div>
            </>
          ) : (
            <>
              <div className="mt-1 tabular-nums text-xl font-semibold text-ink">
                {formatSignedMinus(formatMetricValue(result.diff, unit, true))}
              </div>
              <div className="mt-1 tabular-nums text-xs text-ink-secondary">
                <Term id="confidence_interval">{ciLevel} CI</Term>:{' '}
                {formatInterval(result.ci_low, result.ci_high, (v) =>
                  formatSignedMinus(formatMetricValue(v, unit, true)),
                )}
              </div>
              <div className="mt-0.5 tabular-nums text-[13px] text-ink-muted">
                Relative: {formatSignedMinus(formatPercent(result.relative_lift_pct, 1, true))}
              </div>
            </>
          )}
        </div>

        <div className="rounded-lg border border-border bg-surface p-4 shadow-card">
          <div className="text-[13px] font-medium text-ink-muted">
            Test Statistic &amp; <Term id="p_value">p-Value</Term>
          </div>
          <div className="mt-1 tabular-nums text-xl font-semibold text-ink">
            {formatPStatement('p', result.p_value)}
          </div>
          <div className="mt-1 tabular-nums text-xs text-ink-secondary">
            {isRankTest
              ? `U = ${formatInt(result.u)}${
                  isFiniteNumber(result.df) ? ` · df = ${result.df.toFixed(1)}` : ''
                }`
              : isMedianTest
                ? 'Bootstrap median difference'
                : `t = ${formatSignedMinus(formatNum(result.t, 3))}${
                    isFiniteNumber(result.df) ? ` · df = ${result.df.toFixed(1)}` : ''
                  }`}
          </div>
          <div className="mt-0.5 tabular-nums text-[13px] text-ink-muted">
            {isFiniteNumber(verdict?.tost_p) && isFiniteNumber(verdict?.threshold) ? (
              <>
                <Term id="tost">TOST</Term> {formatPStatement('p', verdict.tost_p)} (±
                {formatVerdictUnit(verdict.threshold, verdict.unit)})
              </>
            ) : (
              <>
                Threshold <Term id="alpha">α</Term> = {result.alpha}
              </>
            )}
          </div>
        </div>

        <div
          data-testid="hypothesis-impact-card"
          className="rounded-lg border border-border bg-surface p-4 shadow-card"
        >
          {dollarImpact ? (
            <>
              <div className="text-[13px] font-medium text-ink-muted">
                Est. Monthly Impact
              </div>
              <div className="mt-1 tabular-nums text-xl font-semibold text-ink">
                {formatCompactUsd(dollarImpact.per_month, true)}/mo
              </div>
              <div className="mt-1 tabular-nums text-xs text-ink-secondary">
                {ciLevel} CI:{' '}
                {formatInterval(dollarImpact.ci_low, dollarImpact.ci_high, (v) =>
                  formatCompactUsd(v, true),
                )}
              </div>
              <div className="mt-0.5 text-[13px] text-ink-muted">
                If observed change held at this volume
              </div>
            </>
          ) : isRankTest ? (
            <>
              <div className="text-[13px] font-medium text-ink-muted">
                Est. Monthly Impact
              </div>
              <div className="mt-1 tabular-nums text-xl font-semibold text-ink">n/a</div>
              <div className="mt-1 text-xs text-ink-secondary">
                No dollar value for this metric
              </div>
              <div className="mt-0.5 text-[13px] text-ink-muted">
                Rank tests compare ordering, not amounts
              </div>
            </>
          ) : (
            <>
              <div className="text-[13px] font-medium text-ink-muted">
                <Term id="pp_vs_pct">Relative Change</Term>
              </div>
              <div className="mt-1 tabular-nums text-xl font-semibold text-ink">
                {formatSignedMinus(formatPercent(result.relative_lift_pct, 1, true))}
              </div>
              <div className="mt-1 tabular-nums text-xs text-ink-secondary">
                Absolute: {formatSignedMinus(formatMetricValue(result.diff, unit, true))}
              </div>
              <div className="mt-0.5 text-[13px] text-ink-muted">
                No dollar value for this metric
              </div>
            </>
          )}
        </div>

        <div
          data-testid="hypothesis-mde-card"
          className="rounded-lg border border-border bg-surface p-4 shadow-card"
        >
          {powerAtTarget ? (
            <>
              <div className="text-[13px] font-medium text-ink-muted">
                <Term id="power">Power at Target</Term> &amp; <Term id="mde">MDE</Term>
              </div>
              <div className="mt-1 tabular-nums text-xl font-semibold text-ink">
                {formatPower(powerAtTarget.power)}
              </div>
              <div className="mt-1 tabular-nums text-xs text-ink-secondary">
                At ±{formatVerdictUnit(powerAtTarget.target, powerAtTarget.unit)} · 80% MDE:{' '}
                {formatMde()}
              </div>
              <div className="mt-0.5 tabular-nums text-[13px] text-ink-muted">
                {isFiniteNumber(powerAtTarget.n_needed)
                  ? `~${formatInt(powerAtTarget.n_needed)}/group for 80% power`
                  : 'Planning power at your action threshold'}
              </div>
            </>
          ) : (
            <>
              <div className="text-[13px] font-medium text-ink-muted">
                <Term id="mde">Minimum Detectable Change</Term>
              </div>
              <div className="mt-1 tabular-nums text-xl font-semibold text-ink">
                {formatMde()}
              </div>
              <div className="mt-1 tabular-nums text-xs text-ink-secondary">
                80% power at <Term id="alpha">α</Term> = {result.alpha}
              </div>
              <div className="mt-0.5 text-[13px] text-ink-muted">
                {isRankTest
                  ? 'Rank-biserial effect size at 80% power'
                  : 'Set an action threshold for target power'}
              </div>
            </>
          )}
        </div>
      </div>

      <MdeCallout mdeText={mdeText} />

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <div className="min-w-0 overflow-hidden rounded-lg border border-border bg-surface p-4 shadow-card">
          <h4 className="text-xs font-semibold uppercase tracking-wider text-ink-muted">
            Group {plotMedian ? 'Medians' : 'Means'} &amp;{' '}
            <Term id="confidence_interval">{ciLevel} CIs</Term>
          </h4>
          {isRankTest && (
            <p className="mt-0.5 text-[13px] text-ink-muted">
              Shown for context; Mann–Whitney tests rank ordering (whether values tend to
              be larger), not medians.
            </p>
          )}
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
            {isRankTest
              ? 'Rank-Ordering Summary'
              : isMedianTest
                ? 'Bootstrap Median Difference Distribution'
                : isClustered
                  ? 'Cluster Bootstrap Distribution'
                  : 'Bootstrap Difference Distribution'}
          </h4>
          {bootstrapPlot && (
            <BootstrapLegend
              observed={
                isRankTest
                  ? isFiniteNumber(result.rank_biserial)
                    ? formatSignedMinus(formatNum(result.rank_biserial, 3, true))
                    : null
                  : isFiniteNumber(result.diff)
                    ? formatSignedMinus(formatMetricValue(result.diff, unit, true))
                    : null
              }
              hasInterval={isFiniteNumber(result.ci_low) && isFiniteNumber(result.ci_high)}
              ciLevel={ciLevel}
            />
          )}
          <div className="mt-2">
            {bootstrapPlot ? (
              <ChartFrame
                data={bootstrapPlot.data}
                layout={bootstrapPlot.layout}
                heightPx={250}
              />
            ) : (
              <div className="flex h-[250px] items-center justify-center px-4 text-center text-xs text-ink-muted">
                {isRankTest
                  ? 'Rank-ordering test uses the Brunner–Munzel / DeLong analytical estimator for rank-biserial r and P(B > A) rather than bootstrap resampling.'
                  : 'Analytical interval used for this comparison; bootstrap histogram not applicable.'}
              </div>
            )}
          </div>
        </div>
      </div>

      <div className="overflow-x-auto rounded-lg border border-border bg-surface shadow-card">
        <table className="w-full text-left text-xs">
          <thead className="border-b border-border bg-surface-subtle text-[13px] font-semibold uppercase tracking-wider text-ink-muted">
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
                  {formatSignedMinus(formatMetricValue(g.mean, unit))}
                </td>
                <td className="px-4 py-2.5 text-right tabular-nums font-semibold text-ink">
                  {formatSignedMinus(formatMetricValue(g.median, unit))}
                </td>
                <td className="px-4 py-2.5 text-right tabular-nums text-ink-secondary">
                  {formatMetricValue(g.sd, unit)}
                </td>
                <td className="px-4 py-2.5 text-right tabular-nums text-ink-secondary">
                  {formatInterval(g.ci_low, g.ci_high, (v) =>
                    formatSignedMinus(formatMetricValue(v, unit)),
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
          <div className="text-[13px] font-medium text-ink-muted">Pooled Rate</div>
          <div className="mt-1 tabular-nums text-xl font-semibold text-ink">
            {formatPercent(result.pooled_rate_pct, 2)}
          </div>
          <div className="mt-1 text-xs text-ink-secondary">
            Across all {groups.length} groups
          </div>
        </div>

        <div className="rounded-lg border border-border bg-surface p-4 shadow-card">
          <div className="text-[13px] font-medium text-ink-muted">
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
          <div className="text-[13px] font-medium text-ink-muted">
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
          <div className="text-[13px] font-medium text-ink-muted">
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
          <thead className="border-b border-border bg-surface-subtle text-[13px] font-semibold uppercase tracking-wider text-ink-muted">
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
                    className={`inline-flex items-center gap-1 rounded-sm border px-1.5 py-0.5 text-[13px] font-medium ${
                      g.significant
                        ? 'border-signal/25 bg-signal-subtle text-signal'
                        : 'border-border-strong bg-noise-subtle text-noise'
                    }`}
                  >
                    <span aria-hidden="true">{g.significant ? '●' : '○'}</span>
                    {g.significant ? 'Flagged' : 'Within chance'}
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
  const [thresholdInput, setThresholdInput] = useState<string>(() =>
    defaultHypothesisThreshold(
      dataset,
      pickDefault(
        dataset,
        metricOptions.map((m) => m.name),
        'converted',
      ),
    ),
  );
  const [continuousMethod, setContinuousMethod] =
    useState<ContinuousMethod>('welch_bca');
  const [clusterBy, setClusterBy] = useState<string>('');

  const [response, setResponse] = useState<HypothesisResponse | null>(null);
  const [runMetric, setRunMetric] = useState<string>(metric);
  const [runRequest, setRunRequest] = useState<HypothesisRequest | null>(null);
  const [loading, setLoading] = useState<boolean>(false);
  const [error, setError] = useState<ModuleErrorState | null>(null);

  const abortRef = useRef<AbortController | null>(null);

  const activeMetricMeta = metricOptions.find((m) => m.name === metric) ?? null;
  const binaryMetric = activeMetricMeta?.kind === 'binary';
  const mode: CompareMode = binaryMetric ? compareMode : 'two';
  const clusterColumns = options.hypothesis.cluster_columns ?? [];
  const formIsBeforeAfter = isDatePartGroupBy(dataset, groupBy);
  const thresholdUnit = binaryMetric
    ? 'pp'
    : unitText(metricUnit(dataset, metric)) || 'units';
  const thresholdDisabled = !binaryMetric && continuousMethod === 'mann_whitney';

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
    const nextMetric = typeof p.metric === 'string' ? p.metric : '';
    if (nextMetric) setMetric(nextMetric);
    if (typeof p.group_by === 'string') setGroupBy(p.group_by);
    const pair = asGroupPair(p.groups);
    setPickedPair(pair);
    setCompareMode(pair ? 'two' : 'all');
    setAlpha(typeof p.alpha === 'number' ? p.alpha : 0.05);
    setThresholdInput(
      typeof p.threshold === 'number' && Number.isFinite(p.threshold)
        ? String(p.threshold)
        : defaultHypothesisThreshold(dataset, nextMetric),
    );
    setContinuousMethod(
      p.continuous_method === 'quantile' || p.continuous_method === 'mann_whitney'
        ? p.continuous_method
        : 'welch_bca',
    );
    setClusterBy(typeof p.cluster_by === 'string' ? p.cluster_by : '');

    const controller = executeRun(presetRequest<HypothesisRequest>(preset));
    return () => {
      controller.abort();
      if (abortRef.current === controller) {
        abortRef.current = null;
        setLoading(false);
      }
    };
  }, [preset, executeRun, dataset]);

  const handleMetricChange = (nextMetric: string) => {
    setMetric(nextMetric);
    setThresholdInput(defaultHypothesisThreshold(dataset, nextMetric));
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
        message: formIsBeforeAfter
          ? 'Choose two different periods for Period A and Period B.'
          : 'Choose two different groups for Group A and Group B.',
      });
      return;
    }
    const trimmedThreshold = thresholdInput.trim();
    let parsedThreshold: number | undefined;
    if (mode === 'two' && !thresholdDisabled && trimmedThreshold !== '') {
      const value = Number(trimmedThreshold);
      if (!Number.isFinite(value) || value <= 0) {
        setError({
          code: 'bad_filter',
          message: 'Action threshold must be a positive number (or leave blank).',
        });
        return;
      }
      parsedThreshold = value;
    }
    executeRun({
      filters,
      metric,
      group_by: groupBy,
      alpha,
      ...(mode === 'two' ? { groups: [groupA, groupB] } : {}),
      ...(parsedThreshold !== undefined ? { threshold: parsedThreshold } : {}),
      ...(!binaryMetric ? { continuous_method: continuousMethod } : {}),
      ...(mode === 'two' && !isNovaCart(dataset) && clusterBy
        ? { cluster_by: clusterBy }
        : {}),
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
                    className="text-[13px] font-semibold uppercase tracking-wider text-ink-muted"
                  >
                    Metric
                  </label>
                  <ConceptButton
                    id="input_hypothesis_metric"
                    label="Explain Metric input"
                  />
                </span>
                {activeMetricHint && (
                  <span className="text-[13px] text-ink-muted">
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
                  className="text-[13px] font-semibold uppercase tracking-wider text-ink-muted"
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
                <span className="text-[13px] font-semibold uppercase tracking-wider text-ink-muted">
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
                      className="text-[13px] font-semibold uppercase tracking-wider text-ink-muted"
                    >
                      {formIsBeforeAfter ? 'Period A (Earlier)' : 'Group A'}
                    </label>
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
                      className="text-[13px] font-semibold uppercase tracking-wider text-ink-muted"
                    >
                      {formIsBeforeAfter ? 'Period B (Later)' : 'Group B'}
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

            {!binaryMetric && (
              <div className="min-w-[195px]">
                <div className="flex items-center gap-1.5">
                  <label
                    htmlFor="hypothesis-continuous-method"
                    className="text-[13px] font-semibold uppercase tracking-wider text-ink-muted"
                  >
                    Method
                  </label>
                  <ConceptButton
                    id="mean_vs_median"
                    label="Explain mean vs. median methods"
                  />
                </div>
                <select
                  id="hypothesis-continuous-method"
                  data-testid="hypothesis-continuous-method"
                  value={continuousMethod}
                  onChange={(e) =>
                    setContinuousMethod(e.target.value as ContinuousMethod)
                  }
                  className="mt-1.5 w-full rounded-md border border-border bg-surface-subtle px-3 py-2 text-xs font-medium text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                >
                  {CONTINUOUS_METHOD_OPTIONS.map((opt) => (
                    <option key={opt.value} value={opt.value}>
                      {opt.label}
                    </option>
                  ))}
                </select>
              </div>
            )}

            {mode === 'two' && (
              <div className="w-[155px]">
                <div className="flex items-center gap-1.5">
                  <label
                    htmlFor="hypothesis-threshold"
                    className="text-[13px] font-semibold uppercase tracking-wider text-ink-muted"
                  >
                    <Term id="tost">Action Threshold</Term>
                  </label>
                </div>
                <div className="relative mt-1.5">
                  <input
                    id="hypothesis-threshold"
                    data-testid="hypothesis-threshold"
                    type="number"
                    min="0"
                    step="any"
                    disabled={thresholdDisabled}
                    value={thresholdDisabled ? '' : thresholdInput}
                    placeholder={
                      thresholdDisabled
                        ? 'N/A (rank)'
                        : defaultHypothesisThreshold(dataset, metric)
                          ? `Default (${defaultHypothesisThreshold(dataset, metric)})`
                          : 'Optional'
                    }
                    onChange={(e) => setThresholdInput(e.target.value)}
                    className="w-full rounded-md border border-border bg-surface-subtle py-2 pl-3 pr-11 text-xs font-medium tabular-nums text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:cursor-not-allowed disabled:opacity-50"
                  />
                  {!thresholdDisabled && (
                    <span className="pointer-events-none absolute right-2.5 top-1/2 -translate-y-1/2 text-[13px] font-medium text-ink-muted">
                      {thresholdUnit}
                    </span>
                  )}
                </div>
              </div>
            )}

            {mode === 'two' && !isNovaCart(dataset) && clusterColumns.length > 0 && (
              <div className="min-w-[165px]">
                <div className="flex items-center gap-1.5">
                  <label
                    htmlFor="hypothesis-cluster-by"
                    className="text-[13px] font-semibold uppercase tracking-wider text-ink-muted"
                  >
                    Cluster By
                  </label>
                </div>
                <select
                  id="hypothesis-cluster-by"
                  data-testid="hypothesis-cluster-by"
                  value={clusterBy}
                  onChange={(e) => setClusterBy(e.target.value)}
                  className="mt-1.5 w-full rounded-md border border-border bg-surface-subtle px-3 py-2 text-xs font-medium text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                >
                  <option value="">None (independent rows)</option>
                  {clusterColumns.map((col) => (
                    <option key={col} value={col}>
                      {col}
                    </option>
                  ))}
                </select>
              </div>
            )}

            <div className="w-[125px]">
              <div className="flex items-center gap-1.5">
                <label
                  htmlFor="hypothesis-alpha"
                  className="text-[13px] font-semibold uppercase tracking-wider text-ink-muted"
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
            {formIsBeforeAfter
              ? 'Period A and Period B must be different to run a two-period comparison.'
              : 'Group A and Group B must be different to run a two-group comparison.'}
          </p>
        )}

        {hasValidVocabulary && awaitingGroups && (
          <p className="mt-2.5 text-[13px] text-ink-muted" aria-live="polite">
            Loading group values from the dataset overview…
          </p>
        )}

        {hasValidVocabulary && missingGroups && overviewError && (
          <p role="alert" className="mt-2.5 text-xs font-medium text-critical">
            Group values are unavailable because the dataset overview failed:{' '}
            {overviewError}
          </p>
        )}

        {hasValidVocabulary && !sameGroupSelected && !tooFewGroups && (
          <div className="mt-3 flex flex-wrap items-center gap-x-3 gap-y-1 border-t border-border pt-2.5 text-[13px] text-ink-muted">
            <span className="inline-flex items-center gap-1">
              Design:{' '}
              <span className="font-medium text-ink-secondary">
                {formIsBeforeAfter
                  ? 'Before/after (not randomized)'
                  : 'Observational groups (not randomized)'}
              </span>
            </span>
            {mode === 'two' && isNovaCart(dataset) && (
              <span>
                · Clustering:{' '}
                <span className="font-medium text-ink-secondary">
                  {!binaryMetric && continuousMethod !== 'welch_bca'
                    ? 'Row-level (customer clustering applies to rate and mean tests)'
                    : 'Clustered by customer_id (anonymous sessions as singletons)'}
                </span>
              </span>
            )}
            {!binaryMetric && continuousMethod === 'mann_whitney' && (
              <span>
                · Tests whether Group B values tend to exceed Group A (rank ordering, not
                medians).
              </span>
            )}
          </div>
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
          {/* Study Design, Verdict & Method Banner */}
          <div
            data-testid="hypothesis-verdict-banner"
            className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-border bg-surface px-5 py-3.5 shadow-card"
          >
            <div className="min-w-0 flex-1 space-y-1.5">
              <div className="flex flex-wrap items-center gap-2">
                {'significant' in narrowed ? (
                  response.verdict ? (
                    <VerdictPill
                      state={response.verdict.state}
                      direction={verdictDirection(response.verdict)}
                      detail={verdictDetailText(response.verdict)}
                      size="md"
                    />
                  ) : (
                    <VerdictPill
                      state={narrowed.significant ? 'clear_change' : 'inconclusive'}
                      size="md"
                    />
                  )
                ) : (
                  <span
                    className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-xs font-semibold ${
                      narrowed.n_significant > 0
                        ? 'border-signal/25 bg-signal-subtle text-signal'
                        : 'border-border-strong bg-surface-subtle text-ink-secondary'
                    }`}
                  >
                    <span aria-hidden="true">
                      {narrowed.n_significant > 0 ? '●' : '○'}
                    </span>
                    {narrowed.n_significant} of {narrowed.groups.length} flagged after{' '}
                    <Term id="bh_fdr">BH-FDR</Term>
                  </span>
                )}

                <span
                  data-testid="hypothesis-design-badge"
                  className="inline-flex items-center rounded-sm border border-border bg-surface-subtle px-2 py-0.5 text-[13px] font-medium text-ink-secondary"
                >
                  {designDisplayLabel(response.design)}
                </span>

                <EvidenceBadge
                  level={response.interpretation.evidence_level ?? 'descriptive'}
                />

                <span className="rounded-sm bg-accent-subtle px-2 py-0.5 text-[13px] font-semibold text-accent-ink">
                  {testDisplayName(narrowed.test, response.clustered_by)}
                </span>

                {'significant' in narrowed && (
                  <span
                    data-testid="hypothesis-cluster-badge"
                    className="rounded-sm border border-border bg-surface px-2 py-0.5 text-[13px] text-ink-muted"
                  >
                    {response.clustered_by
                      ? `Clustered by ${response.clustered_by}`
                      : 'Independent rows'}
                  </span>
                )}
              </div>
              <p className="text-xs text-ink-secondary">
                <span className="font-semibold text-ink">Why this test: </span>
                {narrowed.reason}
              </p>
            </div>
            {loading && (
              <span className="rounded-sm bg-accent-subtle px-2 py-0.5 text-[13px] font-medium text-accent-ink">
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

          {(narrowed.test === 'two_proportion_z' ||
            narrowed.test === 'two_proportion_t_clustered') && (
            <BinaryResultView
              result={narrowed}
              charts={charts}
              rateLabel={
                isNovaCart(dataset)
                  ? 'Conversion Rate (%)'
                  : `Rate of ${runMetric} = 1 (%)`
              }
              countLabel={isNovaCart(dataset) ? 'Sessions (n)' : 'Rows (n)'}
              verdict={response.verdict}
              powerAtTarget={response.power_at_target}
              mdeText={response.mde_text}
              dollarImpact={response.dollar_impact}
              clusteredBy={response.clustered_by}
            />
          )}

          {(narrowed.test === 'welch_t' ||
            narrowed.test === 'quantile_diff' ||
            narrowed.test === 'mann_whitney_u') && (
            <ContinuousResultView
              result={narrowed}
              charts={charts}
              metric={runMetric}
              dataset={dataset}
              verdict={response.verdict}
              powerAtTarget={response.power_at_target}
              mdeText={response.mde_text}
              dollarImpact={response.dollar_impact}
              clusteredBy={response.clustered_by}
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
