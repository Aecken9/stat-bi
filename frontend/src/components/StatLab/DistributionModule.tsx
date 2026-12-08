import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import type { Data, Layout, Shape } from 'plotly.js';
import { post } from '../../api/client';
import { hexToRgba } from '../../charts/layout';
import { semanticColors, theme } from '../../theme';
import { ConceptButton, EvidenceBadge, Term } from '../explain';
import { ChartFrame } from './ChartFrame';
import {
  formatInt,
  formatMetricValue,
  formatSigFigs,
  isAbortError,
  isFiniteNumber,
  toModuleError,
} from './format';
import { InterpretationCard } from './InterpretationCard';
import { ModuleErrorBanner } from './ModuleErrorBanner';
import {
  type DistributionRequest,
  type DistributionResponse,
  type Filters,
  type HistogramPayload,
  type KdePayload,
  type ModuleErrorState,
  type QqPayload,
  type Segment,
  type SqlTraceEntry,
  type StatLabOptionsResponse,
  type StatLabPreset,
} from './types';
import {
  distributionLabel,
  isNovaCart,
  metricUnit,
  pickDefault,
  presetRequest,
  unitText,
} from './vocabulary';

export interface DistributionModuleProps {
  filters: Filters;
  /** Vocabulary of the active dataset; the workbench remounts on dataset change. */
  options: StatLabOptionsResponse;
  preset: StatLabPreset | null;
  onInspectSql: (title: string, traces: SqlTraceEntry[]) => void;
}

type QqKind = 'normal' | 'lognormal';

const SEGMENT_OPTIONS: readonly { value: Segment; label: string }[] = [
  { value: 'all', label: 'All' },
  { value: 'retail', label: 'Retail' },
  { value: 'wholesale', label: 'Wholesale' },
];

const QQ_OPTIONS: readonly { value: QqKind; label: string }[] = [
  { value: 'lognormal', label: 'Log-normal' },
  { value: 'normal', label: 'Normal' },
];

function defaultQqForMetric(dataset: string, metricName: string): QqKind {
  return metricUnit(dataset, metricName) === 'usd' ? 'lognormal' : 'normal';
}

function quantileLinear(sorted: number[], p: number): number {
  if (sorted.length === 0) return 0;
  const idx = (sorted.length - 1) * p;
  const lo = Math.floor(idx);
  const hi = Math.ceil(idx);
  if (lo === hi) return sorted[lo];
  return sorted[lo] + (sorted[hi] - sorted[lo]) * (idx - lo);
}

function fenceMethodLabel(method: DistributionResponse['fence_method']): string {
  switch (method) {
    case 'medcouple':
      return 'Medcouple-adjusted fence';
    case 'log_iqr':
      return 'Log-IQR fence';
    case 'iqr':
    default:
      return 'Classic 1.5×IQR fence';
  }
}

export function DistributionModule({
  filters,
  options,
  preset,
  onInspectSql,
}: DistributionModuleProps) {
  const dataset = options.dataset;
  const novaCart = isNovaCart(dataset);
  const metricOptions = options.distribution.metrics;
  const initialMetric = pickDefault(dataset, metricOptions, 'gross_revenue');

  const [metric, setMetric] = useState<string>(initialMetric);
  const [segment, setSegment] = useState<Segment>('all');
  const [qqScale, setQqScale] = useState<QqKind>(() =>
    defaultQqForMetric(dataset, initialMetric),
  );

  const [response, setResponse] = useState<DistributionResponse | null>(null);
  const [runMetric, setRunMetric] = useState<string>(initialMetric);
  const [loading, setLoading] = useState<boolean>(false);
  const [error, setError] = useState<ModuleErrorState | null>(null);

  const abortRef = useRef<AbortController | null>(null);

  const executeRun = useCallback((payload: DistributionRequest) => {
    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;

    setLoading(true);
    setError(null);

    post<DistributionResponse, DistributionRequest>(
      '/api/statlab/distribution',
      payload,
      { signal: controller.signal },
    )
      .then((res) => {
        if (controller.signal.aborted) return;
        setResponse(res);
        setRunMetric(payload.metric);
        if (res.segment) setSegment(res.segment);
        if (res.qq_kind) setQqScale(res.qq_kind);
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

  useEffect(() => {
    return () => {
      abortRef.current?.abort();
    };
  }, []);

  // Mirror a preset in the form and run it as sent (StrictMode-safe).
  useEffect(() => {
    if (!preset) return;

    const p = preset.params;
    const nextMetric = typeof p.metric === 'string' ? p.metric : initialMetric;
    if (typeof p.metric === 'string') setMetric(p.metric);
    if (p.segment === 'all' || p.segment === 'retail' || p.segment === 'wholesale') {
      setSegment(p.segment);
    } else {
      setSegment('all');
    }
    if (p.qq === 'normal' || p.qq === 'lognormal') {
      setQqScale(p.qq);
    } else {
      setQqScale(defaultQqForMetric(dataset, nextMetric));
    }

    const controller = executeRun(presetRequest<DistributionRequest>(preset));
    return () => {
      controller.abort();
      if (abortRef.current === controller) {
        abortRef.current = null;
        setLoading(false);
      }
    };
  }, [preset, dataset, initialMetric, executeRun]);

  const hasValidVocabulary = metricOptions.length > 0;

  const buildRequest = useCallback(
    (
      nextMetric: string,
      nextSegment: Segment,
      nextQq: QqKind,
    ): DistributionRequest => ({
      filters,
      metric: nextMetric,
      trim_pct: 0,
      ...(novaCart ? { segment: nextSegment } : {}),
      qq: nextQq,
    }),
    [filters, novaCart],
  );

  const handleMetricChange = (nextMetric: string) => {
    const nextQq = defaultQqForMetric(dataset, nextMetric);
    setMetric(nextMetric);
    setQqScale(nextQq);
  };

  const handleSegmentChange = (nextSegment: Segment) => {
    setSegment(nextSegment);
    if (response && hasValidVocabulary) {
      executeRun(buildRequest(metric, nextSegment, qqScale));
    }
  };

  const handleQqChange = (nextQq: QqKind) => {
    setQqScale(nextQq);
    if (response && hasValidVocabulary) {
      executeRun(buildRequest(metric, segment, nextQq));
    }
  };

  const handleSubmit = () => {
    if (!hasValidVocabulary) {
      setError({
        code: 'insufficient_data',
        message: 'Distribution analysis requires at least one numeric column.',
      });
      return;
    }
    executeRun(buildRequest(metric, segment, qqScale));
  };

  const unit = metricUnit(dataset, runMetric);
  const unitLabel = unitText(unit);
  const unitSuffix = unitLabel ? ` (${unitLabel})` : '';
  const isMoneyMetric = unit === 'usd';
  const rowNoun = novaCart && isMoneyMetric ? 'orders' : 'observations';
  const totalNoun =
    runMetric === 'gross_revenue'
      ? 'revenue'
      : runMetric === 'net_margin'
        ? 'net margin'
        : 'total';

  const histPayload = response?.histogram as HistogramPayload | undefined;
  const kdePayload = response?.kde as KdePayload | undefined;
  const qqPayload = response?.qq as QqPayload | undefined;

  const detailStats = response?.interpretation.details.statistics ?? {};
  const tailDominated = detailStats.tail_dominated === 1;
  const nIqrOutliers = isFiniteNumber(detailStats.n_iqr_outliers)
    ? detailStats.n_iqr_outliers
    : null;
  const nMedcoupleOutliers = isFiniteNumber(detailStats.n_medcouple_outliers)
    ? detailStats.n_medcouple_outliers
    : null;
  const nLogIqrOutliers = isFiniteNumber(detailStats.n_log_iqr_outliers)
    ? detailStats.n_log_iqr_outliers
    : null;
  const top01Rows = isFiniteNumber(detailStats.top_0_1_pct_rows)
    ? detailStats.top_0_1_pct_rows
    : response
      ? Math.max(1, Math.ceil(0.001 * response.summary.n))
      : null;
  const top1Rows = isFiniteNumber(detailStats.top_1_pct_rows)
    ? detailStats.top_1_pct_rows
    : response
      ? Math.max(1, Math.ceil(0.01 * response.summary.n))
      : null;
  const gini = isFiniteNumber(detailStats.gini) ? detailStats.gini : null;

  const histKdePlot = useMemo(() => {
    if (
      !response ||
      !histPayload ||
      !Array.isArray(histPayload.bin_edges) ||
      !Array.isArray(histPayload.counts)
    ) {
      return null;
    }
    const countLen = Math.min(
      histPayload.counts.length,
      histPayload.bin_edges.length - 1,
    );
    if (countLen <= 0) return null;

    const widths: number[] = [];
    for (let i = 0; i < countLen; i += 1) {
      widths.push(
        Math.max(histPayload.bin_edges[i + 1] - histPayload.bin_edges[i], 1e-6),
      );
    }

    const regularWidths = widths
      .slice(0, Math.max(1, countLen - 1))
      .sort((a, b) => a - b);
    const typicalWidth =
      regularWidths[Math.floor(regularWidths.length / 2)] || widths[0];
    // Overflow bin exists only when the last edge jumps noticeably past regular bin widths.
    const hasOverflow = countLen >= 2 && widths[countLen - 1] > typicalWidth * 1.5;

    const mainEnd = hasOverflow ? countLen - 1 : countLen;
    const mainCenters: number[] = [];
    const mainWidths: number[] = [];
    const mainCounts: number[] = [];
    const mainHover: [string, string][] = [];

    for (let i = 0; i < mainEnd; i += 1) {
      const left = histPayload.bin_edges[i];
      const right = histPayload.bin_edges[i + 1];
      mainCenters.push((left + right) / 2);
      mainWidths.push(right - left);
      mainCounts.push(histPayload.counts[i]);
      mainHover.push([
        formatMetricValue(left, unit),
        formatMetricValue(right, unit),
      ]);
    }

    const traces: Data[] = [
      {
        type: 'bar',
        name: hasOverflow ? 'Histogram (≤ p99)' : 'Histogram',
        x: mainCenters,
        y: mainCounts,
        width: mainWidths,
        marker: {
          color: theme.colors.ciRibbonFill,
          line: { color: theme.colors.accent, width: 1 },
        },
        customdata: mainHover,
        hovertemplate:
          'Range: %{customdata[0]} – %{customdata[1]}<br>Count: %{y:,}<extra></extra>',
      },
    ];

    if (hasOverflow) {
      const ovStart = histPayload.bin_edges[countLen - 1];
      const ovEnd = histPayload.bin_edges[countLen];
      const ovCount = histPayload.counts[countLen - 1];
      traces.push({
        type: 'bar',
        name: `Overflow (≥ ${formatMetricValue(ovStart, unit)})`,
        x: [ovStart + typicalWidth * 0.65],
        y: [ovCount],
        width: [typicalWidth * 1.1],
        marker: {
          color: theme.colors.warningSubtle,
          line: { color: theme.colors.warning, width: 1.5 },
        },
        customdata: [
          [formatMetricValue(ovStart, unit), formatMetricValue(ovEnd, unit)],
        ],
        hovertemplate:
          '<b>Overflow tail (&gt; p99)</b><br>Range: %{customdata[0]} – %{customdata[1]}<br>Count: %{y:,}<extra></extra>',
      });
    }

    if (
      kdePayload &&
      Array.isArray(kdePayload.x) &&
      Array.isArray(kdePayload.density) &&
      kdePayload.x.length > 0
    ) {
      traces.push({
        type: 'scatter',
        mode: 'lines',
        name: 'KDE Density',
        x: kdePayload.x,
        y: kdePayload.density,
        yaxis: 'y2',
        line: { color: theme.colors.chartPalette[1], width: 2.25 },
        hovertemplate: `Value: %{x:.1f} ${unitLabel}<br>Density: %{y:.5f}<extra></extra>`,
      });
    }

    const xMaxVisible = hasOverflow
      ? histPayload.bin_edges[countLen - 1] + typicalWidth * 1.4
      : histPayload.bin_edges[countLen];

    const refLines: {
      value: number;
      color: string;
      dash: 'solid' | 'dash';
    }[] = [
      {
        value: response.summary.median,
        color: semanticColors.adjusted.fg,
        dash: 'solid',
      },
      {
        value: response.summary.mean,
        color: semanticColors.down.fg,
        dash: 'dash',
      },
    ];

    const shapes: Partial<Shape>[] = [];
    for (const ref of refLines) {
      if (isFiniteNumber(ref.value) && ref.value <= xMaxVisible) {
        shapes.push({
          type: 'line',
          x0: ref.value,
          x1: ref.value,
          y0: 0,
          y1: 1,
          yref: 'paper',
          line: { color: ref.color, width: 1.85, dash: ref.dash },
        });
      }
    }

    const layout: Partial<Layout> = {
      barmode: 'overlay',
      showlegend: false,
      margin: { l: 50, r: 54, t: 10, b: 44 },
      xaxis: {
        title: {
          text: isNovaCart(dataset)
            ? distributionLabel(dataset, runMetric)
            : `${runMetric}${unitSuffix}`,
        },
      },
      yaxis: { title: { text: 'Observations' }, rangemode: 'tozero' },
      yaxis2: {
        title: { text: 'KDE Density' },
        overlaying: 'y',
        side: 'right',
        showgrid: false,
        rangemode: 'tozero',
      },
      shapes,
    };

    const overflowFrom = hasOverflow
      ? formatMetricValue(histPayload.bin_edges[countLen - 1], unit)
      : null;
    return { data: traces, layout, hasOverflow, overflowFrom };
  }, [
    response,
    histPayload,
    kdePayload,
    dataset,
    runMetric,
    unit,
    unitLabel,
    unitSuffix,
  ]);

  const activeQqKind: QqKind = response?.qq_kind ?? qqScale;
  const clippedPoints = response?.clipped_points ?? [];

  const qqPlot = useMemo(() => {
    if (
      !qqPayload ||
      !Array.isArray(qqPayload.theoretical) ||
      !Array.isArray(qqPayload.sample)
    ) {
      return null;
    }
    const len = Math.min(qqPayload.theoretical.length, qqPayload.sample.length);
    if (len < 2) return null;

    const theo = qqPayload.theoretical.slice(0, len);
    const samp = qqPayload.sample.slice(0, len);

    const sortedTheo = [...theo].sort((a, b) => a - b);
    const sortedSamp = [...samp].sort((a, b) => a - b);
    const x25 = quantileLinear(sortedTheo, 0.25);
    const x75 = quantileLinear(sortedTheo, 0.75);
    const y25 = quantileLinear(sortedSamp, 0.25);
    const y75 = quantileLinear(sortedSamp, 0.75);
    const slope = x75 !== x25 ? (y75 - y25) / (x75 - x25) : 0;
    const intercept = y25 - slope * x25;
    const xMin = sortedTheo[0];
    const xMax = sortedTheo[sortedTheo.length - 1];

    const isLog = activeQqKind === 'lognormal';
    const customdata = isLog
      ? samp.map((v) => formatMetricValue(Math.exp(v), unit))
      : undefined;

    const data: Data[] = [
      {
        type: 'scatter',
        mode: 'lines',
        name: isLog ? 'Log-normal reference (Q1–Q3)' : 'Normal reference (Q1–Q3)',
        x: [xMin, xMax],
        y: [slope * xMin + intercept, slope * xMax + intercept],
        line: { color: theme.colors.textMuted, width: 1.5, dash: 'dash' },
        hoverinfo: 'skip',
      },
      {
        type: 'scatter',
        mode: 'markers',
        name: isLog ? 'ln(Sample) quantiles' : 'Sample quantiles',
        x: theo,
        y: samp,
        ...(customdata ? { customdata } : {}),
        marker: {
          size: 6,
          color: theme.colors.accent,
          opacity: 0.85,
        },
        hovertemplate: isLog
          ? 'Theoretical z: %{x:.2f}<br>ln(value): %{y:.2f} (%{customdata})<extra></extra>'
          : `Theoretical z: %{x:.2f}<br>Sample: %{y:.2f} ${unitLabel}<extra></extra>`,
      },
    ];

    const layout: Partial<Layout> = {
      margin: { l: 64, r: 18, t: 24, b: 44 },
      xaxis: { title: { text: 'Theoretical Normal Quantiles (z)' } },
      yaxis: {
        title: {
          text: isLog
            ? `ln(Sample)${unitLabel ? ` [ln(${unitLabel})]` : ''}`
            : `Sample Quantiles${unitSuffix}`,
          standoff: 10,
        },
      },
    };

    return { data, layout };
  }, [qqPayload, activeQqKind, unit, unitLabel, unitSuffix]);

  const lorenzPlot = useMemo(() => {
    const pts = response?.lorenz;
    if (!pts || pts.length < 2) return null;
    const pop = pts.map((p) => p.population_pct);
    const val = pts.map((p) => p.value_pct);

    const data: Data[] = [
      {
        type: 'scatter',
        mode: 'lines',
        name: 'Perfect equality (45°)',
        x: [0, 100],
        y: [0, 100],
        line: { color: theme.colors.textMuted, width: 1.4, dash: 'dash' },
        hoverinfo: 'skip',
      },
      {
        type: 'scatter',
        mode: 'lines+markers',
        name: 'Lorenz curve',
        x: pop,
        y: val,
        fill: 'tonexty',
        fillcolor: hexToRgba(theme.colors.accent, 0.12),
        line: { color: theme.colors.accent, width: 2.25 },
        marker: { size: 5, color: theme.colors.accent },
        hovertemplate: `Bottom %{x:.0f}% of ${rowNoun}<br>Hold %{y:.1f}% of ${totalNoun}<extra></extra>`,
      },
    ];

    const layout: Partial<Layout> = {
      margin: { l: 54, r: 18, t: 18, b: 44 },
      xaxis: {
        title: { text: `Cumulative % of ${rowNoun} (smallest → largest)` },
        range: [0, 100],
        ticksuffix: '%',
      },
      yaxis: {
        title: { text: `Cumulative % of ${totalNoun}` },
        range: [0, 100],
        ticksuffix: '%',
      },
      showlegend: true,
    };

    return { data, layout };
  }, [response?.lorenz, rowNoun, totalNoun]);

  const tailPlot = useMemo(() => {
    const pts = response?.tail_sensitivity;
    if (!pts || pts.length === 0) return null;
    const pcts = pts.map((p) => p.top_pct);
    const means = pts.map((p) => p.mean);
    const medians = pts.map((p) => p.median);
    const custom = pts.map((p) => [p.n_removed]);

    const data: Data[] = [
      {
        type: 'scatter',
        mode: 'lines+markers',
        name: 'Mean (robustness check)',
        x: pcts,
        y: means,
        customdata: custom,
        line: { color: semanticColors.down.fg, width: 2.25 },
        marker: { size: 7, color: semanticColors.down.fg },
        hovertemplate: `Top %{x:g}% removed (%{customdata[0]:,} rows)<br>Mean: %{y:.2f} ${unitLabel}<extra></extra>`,
      },
      {
        type: 'scatter',
        mode: 'lines+markers',
        name: 'Median (typical)',
        x: pcts,
        y: medians,
        customdata: custom,
        line: { color: semanticColors.adjusted.fg, width: 1.85, dash: 'dash' },
        marker: { size: 6, color: semanticColors.adjusted.fg },
        hovertemplate: `Top %{x:g}% removed (%{customdata[0]:,} rows)<br>Median: %{y:.2f} ${unitLabel}<extra></extra>`,
      },
    ];

    const layout: Partial<Layout> = {
      margin: { l: 58, r: 18, t: 18, b: 44 },
      xaxis: {
        title: { text: 'Top tail removed (% largest values only)' },
        ticksuffix: '%',
      },
      yaxis: { title: { text: `Estimator${unitSuffix}` } },
      showlegend: true,
    };

    return { data, layout };
  }, [response?.tail_sensitivity, unitLabel, unitSuffix]);

  const meanMedianGap = response
    ? response.summary.mean - response.summary.median
    : null;
  const meanMedianGapPct =
    response && response.summary.median !== 0
      ? ((response.summary.mean - response.summary.median) /
          Math.abs(response.summary.median)) *
        100
      : null;
  const isHeavilySkewed =
    response !== null && Math.abs(response.summary.skew) > 2;
  const rightTailed = isHeavilySkewed && (response?.summary.skew ?? 0) > 0;

  const top1TailRow = response?.tail_sensitivity?.find((p) => p.top_pct === 1.0);
  const flagColumn =
    response !== null &&
    response.outliers.length > 0 &&
    (response.summary.median === 0 || response.summary.median === 1) &&
    response.outliers.every((o) => o.value === 0 || o.value === 1);
  const topOutliers = response ? response.outliers.slice(0, 10) : [];
  const maxClippedSample =
    clippedPoints.length > 0
      ? Math.max(...clippedPoints.map((pt) => pt.sample))
      : null;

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
            Distribution &amp; outlier diagnostics require at least one numeric column.
          </div>
        ) : (
          <>
            <div className="flex flex-wrap items-end gap-4">
              <div className="min-w-[210px] flex-1">
                <div className="flex items-center gap-1.5">
                  <label
                    htmlFor="distribution-metric"
                    className="text-[11px] font-semibold uppercase tracking-wider text-ink-muted"
                  >
                    Metric
                  </label>
                  <ConceptButton
                    id="mean_vs_median"
                    label="Explain Distribution Metric (mean vs. median)"
                  />
                </div>
                <select
                  id="distribution-metric"
                  data-testid="distribution-metric"
                  value={metric}
                  onChange={(e) => handleMetricChange(e.target.value)}
                  className="mt-1.5 w-full rounded-md border border-border bg-surface-subtle px-3 py-2 text-xs font-medium text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:opacity-60"
                >
                  {metricOptions.map((m) => (
                    <option key={m} value={m}>
                      {distributionLabel(dataset, m)}
                    </option>
                  ))}
                </select>
              </div>

              {novaCart && (
                <div>
                  <div className="text-[11px] font-semibold uppercase tracking-wider text-ink-muted">
                    Segment
                  </div>
                  <div
                    role="group"
                    aria-label="Order segment"
                    className="mt-1.5 inline-flex rounded-md border border-border bg-surface-muted p-0.5 text-xs"
                  >
                    {SEGMENT_OPTIONS.map((opt) => {
                      const active = segment === opt.value;
                      return (
                        <button
                          key={opt.value}
                          type="button"
                          data-testid={`distribution-segment-${opt.value}`}
                          aria-pressed={active}
                          onClick={() => handleSegmentChange(opt.value)}
                          className={`rounded-sm px-3 py-1.5 font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent ${
                            active
                              ? 'bg-surface text-ink shadow-card'
                              : 'text-ink-secondary hover:text-ink'
                          }`}
                        >
                          {opt.label}
                        </button>
                      );
                    })}
                  </div>
                </div>
              )}

              <div>
                <div className="text-[11px] font-semibold uppercase tracking-wider text-ink-muted">
                  <Term id="qq_plot">Q-Q Scale</Term>
                </div>
                <div
                  role="group"
                  aria-label="Q-Q scale"
                  className="mt-1.5 inline-flex rounded-md border border-border bg-surface-muted p-0.5 text-xs"
                >
                  {QQ_OPTIONS.map((opt) => {
                    const active = qqScale === opt.value;
                    return (
                      <button
                        key={opt.value}
                        type="button"
                        data-testid={`distribution-qq-${opt.value}`}
                        aria-pressed={active}
                        onClick={() => handleQqChange(opt.value)}
                        className={`rounded-sm px-3 py-1.5 font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent ${
                          active
                            ? 'bg-surface text-ink shadow-card'
                            : 'text-ink-secondary hover:text-ink'
                        }`}
                      >
                        {opt.label}
                      </button>
                    );
                  })}
                </div>
              </div>

              <button
                type="submit"
                data-testid="distribution-run"
                disabled={loading}
                className="inline-flex items-center gap-2 rounded-md bg-accent px-4 py-2 text-xs font-semibold text-surface shadow-card transition-colors hover:bg-accent-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:cursor-not-allowed disabled:opacity-60"
              >
                {loading ? 'Updating…' : 'Analyze Distribution'}
              </button>
            </div>

            <p className="mt-2.5 text-[11px] text-ink-muted">
              {novaCart ? (
                <>
                  Separate Retail and Wholesale by customer segment instead of dropping top orders.
                  Skewed positive metrics default to{' '}
                  <Term id="medcouple">medcouple-adjusted fences</Term> and a{' '}
                  <Term id="lognormal_qq_plot">log-normal Q-Q plot</Term>.
                </>
              ) : (
                <>
                  Inspects shape, <Term id="medcouple">medcouple-adjusted fences</Term> for skewed
                  positive data, revenue concentration, and{' '}
                  <Term id="top_tail_trimming">top-tail robustness</Term>.
                </>
              )}
            </p>
          </>
        )}
      </form>

      {error && <ModuleErrorBanner error={error} onRetry={handleSubmit} />}

      {loading && !response && (
        <div className="rounded-lg border border-border bg-surface p-8 text-center text-xs text-ink-muted shadow-card">
          Computing histogram, KDE, Q-Q quantiles, medcouple fences, and Lorenz curve…
        </div>
      )}

      {hasValidVocabulary && !loading && !error && !response && (
        <div className="rounded-lg border border-dashed border-border-strong bg-surface-subtle p-8 text-center">
          <p className="text-sm font-medium text-ink">
            Pick a metric and segment, then click Analyze Distribution
          </p>
          <p className="mt-1 text-xs text-ink-muted">
            Separates segments cleanly, uses skew-adjusted fences, and shows top-tail concentration.
          </p>
        </div>
      )}

      {response && (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-border bg-surface px-4 py-2 text-xs shadow-card">
            <div className="flex flex-wrap items-center gap-2">
              <EvidenceBadge
                level={response.interpretation.evidence_level ?? 'descriptive'}
              />
              {novaCart && (
                <span
                  data-testid="distribution-active-segment"
                  className="rounded-sm border border-border bg-surface-subtle px-2 py-0.5 text-[11px] font-medium text-ink-secondary"
                >
                  Segment:{' '}
                  <strong className="font-semibold text-ink">
                    {response.segment === 'retail'
                      ? 'Retail'
                      : response.segment === 'wholesale'
                        ? 'Wholesale'
                        : 'All orders'}
                  </strong>
                </span>
              )}
              <span className="rounded-sm border border-border bg-surface-subtle px-2 py-0.5 text-[11px] text-ink-secondary">
                {fenceMethodLabel(response.fence_method)}
              </span>
            </div>
            <span className="text-[11px] font-medium text-ink-secondary">
              {isMoneyMetric
                ? 'The mean is what adds up to revenue; the median is the typical order.'
                : 'The mean is what adds up to the total; the median is the typical observation.'}
            </span>
          </div>

          <InterpretationCard
            interpretation={response.interpretation}
            sql={response.sql}
            sqlTitle="Stat Lab · Distribution & Outliers"
            onInspectSql={onInspectSql}
          />

          {/* Mean / Median Comparison + Shape & Fence Diagnostics */}
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
            <div className="overflow-x-auto rounded-lg border border-border bg-surface shadow-card lg:col-span-2">
              <div className="flex items-center justify-between border-b border-border bg-surface-subtle px-4 py-2.5">
                <span className="text-[11px] font-semibold uppercase tracking-wider text-ink-muted">
                  Location Estimator Comparison
                </span>
                {loading && (
                  <span className="rounded-sm bg-accent-subtle px-2 py-0.5 text-[11px] font-medium text-accent-ink">
                    Updating…
                  </span>
                )}
              </div>
              <table className="w-full text-left text-xs">
                <thead className="border-b border-border bg-surface-subtle/50 text-[11px] font-semibold text-ink-muted">
                  <tr>
                    <th className="px-4 py-2">Estimator</th>
                    <th className="px-4 py-2 text-right">Value</th>
                    <th className="px-4 py-2 text-right">vs. Median</th>
                    <th className="px-4 py-2">Role</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  <tr className="hover:bg-surface-subtle/60">
                    <td className="px-4 py-2.5 font-medium text-ink">
                      <Term id="median_vs_mean">Arithmetic Mean</Term>
                    </td>
                    <td className="px-4 py-2.5 text-right tabular-nums font-semibold text-ink">
                      {formatMetricValue(response.summary.mean, unit)}
                    </td>
                    <td className="px-4 py-2.5 text-right tabular-nums text-ink-secondary">
                      {formatMetricValue(meanMedianGap, unit, true)}
                      {isFiniteNumber(meanMedianGapPct)
                        ? ` (${meanMedianGapPct >= 0 ? '+' : '−'}${Math.abs(meanMedianGapPct).toFixed(1)}%)`
                        : ''}
                    </td>
                    <td className="px-4 py-2.5 text-ink-secondary">
                      {isMoneyMetric
                        ? 'Adds up to total revenue (mean × n)'
                        : 'Adds up to the total (mean × n)'}
                    </td>
                  </tr>
                  <tr className="hover:bg-surface-subtle/60">
                    <td className="px-4 py-2.5 font-medium text-ink">
                      <Term id="median_vs_mean">Median (50th percentile)</Term>
                    </td>
                    <td className="px-4 py-2.5 text-right tabular-nums font-semibold text-accent-ink">
                      {formatMetricValue(response.summary.median, unit)}
                    </td>
                    <td className="px-4 py-2.5 text-right tabular-nums text-ink-muted">
                      Baseline
                    </td>
                    <td className="px-4 py-2.5 text-ink-secondary">
                      {isMoneyMetric
                        ? 'Typical order — unaffected by extreme values'
                        : 'Typical observation — unaffected by extremes'}
                    </td>
                  </tr>
                  {top1TailRow && (
                    <tr className="hover:bg-surface-subtle/60">
                      <td className="px-4 py-2.5 font-medium text-ink">
                        Excl. top 1%{' '}
                        <span className="text-[11px] font-normal text-ink-muted">
                          (robustness check · {formatInt(top1TailRow.n_removed)} rows)
                        </span>
                      </td>
                      <td className="px-4 py-2.5 text-right tabular-nums font-semibold text-ink-secondary">
                        {formatMetricValue(top1TailRow.mean, unit)}
                      </td>
                      <td className="px-4 py-2.5 text-right tabular-nums text-ink-secondary">
                        {formatMetricValue(
                          top1TailRow.mean - response.summary.median,
                          unit,
                          true,
                        )}
                      </td>
                      <td className="px-4 py-2.5 text-ink-secondary">
                        Robustness check only — not an alternative revenue metric
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>

            <div className="grid grid-cols-2 gap-3 rounded-lg border border-border bg-surface p-4 shadow-card">
              <div>
                <div className="text-[11px] font-medium text-ink-muted">
                  <Term id="skewness">Skewness (γ₁)</Term>
                </div>
                <div
                  data-testid="distribution-skew-value"
                  className="mt-1 tabular-nums text-lg font-semibold text-ink"
                >
                  {formatSigFigs(response.summary.skew, 3)}
                </div>
                <span
                  data-testid="distribution-skew-badge"
                  className={`mt-1 inline-flex items-center gap-1 rounded-sm border px-1.5 py-0.5 text-[10px] font-semibold ${
                    tailDominated || isHeavilySkewed
                      ? 'border-warning/30 bg-warning-subtle text-warning'
                      : 'border-border bg-surface-subtle text-ink-secondary'
                  }`}
                >
                  {tailDominated
                    ? `Driven by a few ${rowNoun}`
                    : isHeavilySkewed
                      ? rightTailed
                        ? 'Right-skewed'
                        : 'Heavy skew'
                      : 'Moderate'}
                </span>
              </div>

              <div>
                <div className="text-[11px] font-medium text-ink-muted">
                  <Term id="kurtosis">Excess Kurtosis</Term>
                </div>
                <div
                  data-testid="distribution-kurtosis-value"
                  className="mt-1 tabular-nums text-lg font-semibold text-ink"
                >
                  {formatSigFigs(response.summary.kurtosis, 3)}
                </div>
                <div className="mt-1 text-[11px] text-ink-muted">
                  {tailDominated
                    ? `Driven by a few ${rowNoun}`
                    : 'Normal = 0'}
                </div>
              </div>

              <div>
                <div className="text-[11px] font-medium text-ink-muted">
                  Sample Size (n)
                </div>
                <div className="mt-1 tabular-nums text-lg font-semibold text-ink">
                  {formatInt(response.summary.n)}
                </div>
                {novaCart && (
                  <div className="text-[11px] text-ink-muted">
                    {response.segment === 'retail'
                      ? 'Retail segment'
                      : response.segment === 'wholesale'
                        ? 'Wholesale segment'
                        : 'All segments'}
                  </div>
                )}
              </div>

              <div>
                <div className="text-[11px] font-medium text-ink-muted">
                  <Term id="outlier_fences">Flagged ({response.fence_method ?? 'iqr'})</Term>
                </div>
                <div
                  data-testid="distribution-flagged-count"
                  className="mt-1 tabular-nums text-lg font-semibold text-ink"
                >
                  {formatInt(response.outliers.length)}
                </div>
                <div className="text-[11px] tabular-nums text-ink-muted">
                  {nIqrOutliers !== null && response.fence_method === 'medcouple'
                    ? `vs. ${formatInt(nIqrOutliers)} classic 1.5×IQR`
                    : nMedcoupleOutliers !== null && response.fence_method === 'iqr'
                      ? `vs. ${formatInt(nMedcoupleOutliers)} medcouple`
                      : fenceMethodLabel(response.fence_method)}
                </div>
              </div>
            </div>
          </div>

          {/* Histogram + KDE and Q-Q Plot */}
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
            <div className="min-w-0 overflow-hidden rounded-lg border border-border bg-surface p-4 shadow-card">
              <h4 className="text-xs font-semibold uppercase tracking-wider text-ink-muted">
                Histogram &amp; <Term id="kde">Kernel Density Estimate (KDE)</Term>
              </h4>
              <p className="mt-0.5 text-xs text-ink-muted">
                {histKdePlot?.hasOverflow
                  ? 'Amber bar gathers the top 1% overflow tail above the 99th percentile.'
                  : 'Distribution with Median (typical) and Mean (revenue-additive) markers.'}
              </p>
              <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1 rounded-md border border-border bg-surface-subtle px-3 py-1.5 text-[11px]">
                <span className="inline-flex items-center gap-1.5 tabular-nums font-medium text-accent-ink">
                  <span
                    aria-hidden="true"
                    className="inline-block h-0.5 w-3.5"
                    style={{ backgroundColor: semanticColors.adjusted.fg }}
                  />
                  Median {formatMetricValue(response.summary.median, unit)}
                </span>
                <span className="inline-flex items-center gap-1.5 tabular-nums font-medium text-ink">
                  <span
                    aria-hidden="true"
                    className="inline-block w-3.5 border-t-2 border-dashed"
                    style={{ borderColor: semanticColors.down.fg }}
                  />
                  Mean {formatMetricValue(response.summary.mean, unit)}
                </span>
                <span className="inline-flex items-center gap-1.5 text-ink-secondary">
                  <span
                    aria-hidden="true"
                    className="inline-block h-2.5 w-3.5 border border-accent bg-accent-subtle"
                  />
                  Histogram
                </span>
                {histKdePlot?.overflowFrom && (
                  <span className="inline-flex items-center gap-1.5 tabular-nums text-ink-secondary">
                    <span
                      aria-hidden="true"
                      className="inline-block h-2.5 w-3.5 border border-warning bg-warning-subtle"
                    />
                    Overflow ≥ {histKdePlot.overflowFrom}
                  </span>
                )}
              </div>
              <div className="mt-2">
                {histKdePlot ? (
                  <ChartFrame
                    data={histKdePlot.data}
                    layout={histKdePlot.layout}
                    heightPx={270}
                  />
                ) : (
                  <div className="flex h-[270px] items-center justify-center text-xs text-ink-muted">
                    Histogram data unavailable.
                  </div>
                )}
              </div>
            </div>

            <div className="min-w-0 overflow-hidden rounded-lg border border-border bg-surface p-4 shadow-card">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h4 className="text-xs font-semibold uppercase tracking-wider text-ink-muted">
                  <Term id={activeQqKind === 'lognormal' ? 'lognormal_qq_plot' : 'qq_plot'}>
                    {activeQqKind === 'lognormal'
                      ? 'Log-Normal Q-Q Diagnostic Plot'
                      : 'Normal Q-Q Diagnostic Plot'}
                  </Term>
                </h4>
                <div
                  role="group"
                  aria-label="Q-Q plot scale"
                  className="inline-flex rounded-sm border border-border bg-surface-muted p-0.5 text-[11px]"
                >
                  {QQ_OPTIONS.map((opt) => (
                    <button
                      key={opt.value}
                      type="button"
                      aria-pressed={activeQqKind === opt.value}
                      onClick={() => handleQqChange(opt.value)}
                      className={`rounded-sm px-2 py-0.5 font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent ${
                        activeQqKind === opt.value
                          ? 'bg-surface text-ink shadow-card'
                          : 'text-ink-secondary hover:text-ink'
                      }`}
                    >
                      {opt.label}
                    </button>
                  ))}
                </div>
              </div>
              <p className="mt-0.5 text-xs text-ink-muted">
                {activeQqKind === 'lognormal'
                  ? 'Plots ln(value) against normal quantiles so extreme orders remain visible without clipping.'
                  : 'Points bending above the dashed line indicate a heavier right tail than a normal bell curve.'}
              </p>
              {clippedPoints.length > 0 && (
                <div
                  data-testid="distribution-qq-clipped-banner"
                  className="mt-2 flex flex-wrap items-center justify-between gap-2 rounded-md border border-warning/30 bg-warning-subtle px-3 py-1.5 text-[11px] text-warning"
                >
                  <span>
                    <strong>{formatInt(clippedPoints.length)}</strong> extreme{' '}
                    {clippedPoints.length === 1 ? 'point' : 'points'} outside the
                    linear y-axis
                    {maxClippedSample !== null
                      ? ` (up to ${formatMetricValue(maxClippedSample, unit)})`
                      : ''}
                    . Nothing is dropped silently.
                  </span>
                  <button
                    type="button"
                    onClick={() => handleQqChange('lognormal')}
                    className="rounded-sm border border-warning/40 bg-surface px-2 py-0.5 font-medium text-warning hover:bg-warning-subtle"
                  >
                    Show all on Log-normal Q-Q
                  </button>
                </div>
              )}
              <div className="mt-2">
                {qqPlot ? (
                  <ChartFrame
                    data={qqPlot.data}
                    layout={qqPlot.layout}
                    heightPx={270}
                  />
                ) : (
                  <div className="flex h-[270px] items-center justify-center text-xs text-ink-muted">
                    Q-Q data unavailable.
                  </div>
                )}
              </div>
            </div>
          </div>

          {/* Concentration & Lorenz Curve + Top-Tail Robustness Check */}
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
            <div
              data-testid="distribution-concentration-card"
              className="min-w-0 overflow-hidden rounded-lg border border-border bg-surface p-4 shadow-card"
            >
              <h4 className="text-xs font-semibold uppercase tracking-wider text-ink-muted">
                Concentration &amp; <Term id="lorenz_curve">Lorenz Curve</Term>
              </h4>
              {response.concentration && lorenzPlot ? (
                <>
                  <div className="mt-2 flex flex-wrap items-center gap-2 text-xs">
                    <span
                      data-testid="distribution-top-01-share"
                      className="tabular-nums rounded-sm border border-accent/25 bg-accent-subtle px-2.5 py-1 font-semibold text-accent-ink"
                    >
                      Top 0.1% of {rowNoun}
                      {top01Rows !== null ? ` (${formatInt(top01Rows)})` : ''} ={' '}
                      {formatSigFigs(response.concentration.top_0_1_pct_share, 3)}% of{' '}
                      {totalNoun}
                    </span>
                    <span className="tabular-nums rounded-sm border border-border bg-surface-subtle px-2 py-1 text-[11px] font-medium text-ink-secondary">
                      Top 1%{top1Rows !== null ? ` (${formatInt(top1Rows)})` : ''} ={' '}
                      {formatSigFigs(response.concentration.top_1_pct_share, 3)}%
                    </span>
                    {gini !== null && (
                      <span className="tabular-nums rounded-sm border border-border bg-surface-subtle px-2 py-1 text-[11px] text-ink-muted">
                        <Term id="gini_coefficient">Gini</Term> {formatSigFigs(gini, 3)}
                      </span>
                    )}
                  </div>
                  <div className="mt-2">
                    <ChartFrame
                      data={lorenzPlot.data}
                      layout={lorenzPlot.layout}
                      heightPx={260}
                    />
                  </div>
                </>
              ) : (
                <div className="mt-4 rounded-md border border-dashed border-border bg-surface-subtle p-6 text-center text-xs text-ink-muted">
                  Concentration and Lorenz curve require non-negative values with a positive total.
                </div>
              )}
            </div>

            <div
              data-testid="distribution-tail-sensitivity-card"
              className="min-w-0 overflow-hidden rounded-lg border border-border bg-surface p-4 shadow-card"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h4 className="text-xs font-semibold uppercase tracking-wider text-ink-muted">
                  <Term id="top_tail_trimming">Top-Tail Sensitivity</Term>
                </h4>
                <span className="rounded-sm border border-border bg-surface-subtle px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-ink-secondary">
                  Robustness check
                </span>
              </div>
              <p className="mt-0.5 text-xs text-ink-muted">
                Removes only the largest values (never small {rowNoun}) to test how much the
                upper tail moves the mean — not an alternative revenue metric.
              </p>
              <div className="mt-2">
                {tailPlot ? (
                  <ChartFrame
                    data={tailPlot.data}
                    layout={tailPlot.layout}
                    heightPx={205}
                  />
                ) : (
                  <div className="flex h-[205px] items-center justify-center text-xs text-ink-muted">
                    Top-tail sensitivity data unavailable.
                  </div>
                )}
              </div>
              {response.tail_sensitivity && response.tail_sensitivity.length > 0 && (
                <div className="mt-2 overflow-x-auto rounded-md border border-border">
                  <table className="w-full text-left text-[11px]">
                    <thead className="border-b border-border bg-surface-subtle text-ink-muted">
                      <tr>
                        <th className="px-2.5 py-1.5">Top removed</th>
                        <th className="px-2.5 py-1.5 text-right">Rows</th>
                        <th className="px-2.5 py-1.5 text-right">Mean</th>
                        <th className="px-2.5 py-1.5 text-right">Median</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-border tabular-nums">
                      {response.tail_sensitivity.map((pt) => (
                        <tr key={pt.top_pct} className="hover:bg-surface-subtle/60">
                          <td className="px-2.5 py-1 font-medium text-ink">
                            {pt.top_pct === 0 ? '0% (all)' : `${pt.top_pct}%`}
                          </td>
                          <td className="px-2.5 py-1 text-right text-ink-secondary">
                            {formatInt(pt.n_removed)}
                          </td>
                          <td className="px-2.5 py-1 text-right font-semibold text-ink">
                            {formatMetricValue(pt.mean, unit)}
                          </td>
                          <td className="px-2.5 py-1 text-right text-accent-ink">
                            {formatMetricValue(pt.median, unit)}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          </div>

          {/* Fence Comparison & Top Flagged Observations */}
          <div className="overflow-x-auto rounded-lg border border-border bg-surface shadow-card">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border bg-surface-subtle px-4 py-2.5">
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-[11px] font-semibold uppercase tracking-wider text-ink-muted">
                  Top Flagged Observations ({fenceMethodLabel(response.fence_method)})
                </span>
                <span className="tabular-nums text-[11px] text-ink-muted">
                  Showing {topOutliers.length} of {formatInt(response.outliers.length)}
                </span>
              </div>
              <div
                data-testid="distribution-fence-comparison"
                className="flex flex-wrap items-center gap-2 tabular-nums text-[11px] text-ink-secondary"
              >
                {nMedcoupleOutliers !== null && (
                  <span
                    className={`rounded-sm border px-2 py-0.5 ${
                      response.fence_method === 'medcouple'
                        ? 'border-accent/30 bg-accent-subtle font-semibold text-accent-ink'
                        : 'border-border bg-surface'
                    }`}
                  >
                    Medcouple: {formatInt(nMedcoupleOutliers)}
                  </span>
                )}
                {nIqrOutliers !== null && (
                  <span
                    className={`rounded-sm border px-2 py-0.5 ${
                      response.fence_method === 'iqr'
                        ? 'border-accent/30 bg-accent-subtle font-semibold text-accent-ink'
                        : 'border-border bg-surface'
                    }`}
                  >
                    Classic 1.5×IQR: {formatInt(nIqrOutliers)}
                  </span>
                )}
                {nLogIqrOutliers !== null && (
                  <span
                    className={`rounded-sm border px-2 py-0.5 ${
                      response.fence_method === 'log_iqr'
                        ? 'border-accent/30 bg-accent-subtle font-semibold text-accent-ink'
                        : 'border-border bg-surface'
                    }`}
                  >
                    Log-IQR: {formatInt(nLogIqrOutliers)}
                  </span>
                )}
              </div>
            </div>
            {flagColumn && (
              <p className="border-b border-border bg-warning-subtle px-4 py-2 text-[11px] text-warning">
                In a 0/1 column the fence flags every rare value: they are uncommon, not wrong.
              </p>
            )}
            <table className="w-full text-left text-xs">
              <thead className="border-b border-border bg-surface-subtle/50 text-[11px] font-semibold text-ink-muted">
                <tr>
                  <th className="px-4 py-2">Record ID</th>
                  <th className="px-4 py-2 text-right">Value</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {topOutliers.length === 0 ? (
                  <tr>
                    <td colSpan={2} className="px-4 py-4 text-center text-ink-muted">
                      No observations lie beyond the {fenceMethodLabel(response.fence_method).toLowerCase()}.
                    </td>
                  </tr>
                ) : (
                  topOutliers.map((o, idx) => (
                    <tr key={`${o.id}-${idx}`} className="hover:bg-surface-subtle/60">
                      <td className="px-4 py-1.5 font-mono text-xs text-ink-secondary">
                        #{o.id}
                      </td>
                      <td className="px-4 py-1.5 text-right tabular-nums font-semibold text-ink">
                        {formatMetricValue(o.value, unit)}
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}
