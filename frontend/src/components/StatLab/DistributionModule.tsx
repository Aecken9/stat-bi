import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import type { Data, Layout, Shape } from 'plotly.js';
import { post } from '../../api/client';
import { theme } from '../../theme';
import { ConceptButton, Term } from '../explain';
import { ChartFrame } from './ChartFrame';
import {
  formatInt,
  formatMetricValue,
  formatNum,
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

const SLIDER_DEBOUNCE_MS = 250;

function quantileLinear(sorted: number[], p: number): number {
  if (sorted.length === 0) return 0;
  const idx = (sorted.length - 1) * p;
  const lo = Math.floor(idx);
  const hi = Math.ceil(idx);
  if (lo === hi) return sorted[lo];
  return sorted[lo] + (sorted[hi] - sorted[lo]) * (idx - lo);
}

export function DistributionModule({
  filters,
  options,
  preset,
  onInspectSql,
}: DistributionModuleProps) {
  const dataset = options.dataset;
  const metricOptions = options.distribution.metrics;
  const [metric, setMetric] = useState<string>(() =>
    pickDefault(dataset, metricOptions, 'gross_revenue'),
  );
  const [trimPct, setTrimPct] = useState<number>(5);

  const [response, setResponse] = useState<DistributionResponse | null>(null);
  const [runMetric, setRunMetric] = useState<string>(metric);
  const [runTrimPct, setRunTrimPct] = useState<number>(5);
  const [loading, setLoading] = useState<boolean>(false);
  const [error, setError] = useState<ModuleErrorState | null>(null);

  const abortRef = useRef<AbortController | null>(null);
  const debounceRef = useRef<number | null>(null);

  const cancelDebounce = useCallback(() => {
    if (debounceRef.current !== null) {
      window.clearTimeout(debounceRef.current);
      debounceRef.current = null;
    }
  }, []);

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
        setRunTrimPct(payload.trim_pct);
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
      cancelDebounce();
      abortRef.current?.abort();
    };
  }, [cancelDebounce]);

  // Mirror a preset in the form and run it as sent (StrictMode-safe).
  useEffect(() => {
    if (!preset) return;
    cancelDebounce();

    const p = preset.params;
    if (typeof p.metric === 'string') setMetric(p.metric);
    if (typeof p.trim_pct === 'number') setTrimPct(p.trim_pct);

    const controller = executeRun(presetRequest<DistributionRequest>(preset));
    return () => {
      controller.abort();
      if (abortRef.current === controller) {
        abortRef.current = null;
        setLoading(false);
      }
    };
  }, [preset, cancelDebounce, executeRun]);

  const hasValidVocabulary = metricOptions.length > 0;

  const handleTrimSliderChange = (nextTrim: number) => {
    setTrimPct(nextTrim);
    if (!hasValidVocabulary) return;
    cancelDebounce();
    debounceRef.current = window.setTimeout(() => {
      debounceRef.current = null;
      executeRun({
        filters,
        metric,
        trim_pct: nextTrim,
      });
    }, SLIDER_DEBOUNCE_MS);
  };

  const handleSubmit = () => {
    if (!hasValidVocabulary) {
      setError({
        code: 'insufficient_data',
        message: 'Distribution analysis requires at least one numeric column.',
      });
      return;
    }
    cancelDebounce();
    executeRun({
      filters,
      metric,
      trim_pct: trimPct,
    });
  };

  const unit = metricUnit(dataset, runMetric);
  const unitLabel = unitText(unit);
  const unitSuffix = unitLabel ? ` (${unitLabel})` : '';

  const histPayload = response?.histogram as HistogramPayload | undefined;
  const kdePayload = response?.kde as KdePayload | undefined;
  const qqPayload = response?.qq as QqPayload | undefined;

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
      widths.push(Math.max(histPayload.bin_edges[i + 1] - histPayload.bin_edges[i], 1e-6));
    }

    const regularWidths = widths.slice(0, Math.max(1, countLen - 1)).sort((a, b) => a - b);
    const typicalWidth = regularWidths[Math.floor(regularWidths.length / 2)] || widths[0];
    // Per API.md, the last histogram bin is always the > p99 overflow bin.
    const hasOverflow = countLen >= 2;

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
        name: 'Histogram (≤ p99)',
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
        customdata: [[formatMetricValue(ovStart, unit), formatMetricValue(ovEnd, unit)]],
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
      dash: 'solid' | 'dash' | 'dot';
    }[] = [
      {
        value: response.summary.median,
        color: theme.colors.signal,
        dash: 'solid',
      },
      {
        value: response.summary.trimmed_mean,
        color: theme.colors.accent,
        dash: 'dot',
      },
      {
        value: response.summary.mean,
        color: theme.colors.critical,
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
          line: { color: ref.color, width: 1.75, dash: ref.dash },
        });
      }
    }

    const layout: Partial<Layout> = {
      barmode: 'overlay',
      showlegend: false, // the key above the plot names every trace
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
  }, [response, histPayload, kdePayload, dataset, runMetric, unit, unitLabel, unitSuffix]);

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

    // Standard Q-Q reference line through Q1 (25%) and Q3 (75%) quartiles.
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

    const data: Data[] = [
      {
        type: 'scatter',
        mode: 'lines',
        name: 'Normal reference (Q1–Q3)',
        x: [xMin, xMax],
        y: [slope * xMin + intercept, slope * xMax + intercept],
        line: { color: theme.colors.textMuted, width: 1.5, dash: 'dash' },
        hoverinfo: 'skip',
      },
      {
        type: 'scatter',
        mode: 'markers',
        name: 'Sample quantiles',
        x: theo,
        y: samp,
        marker: {
          size: 6,
          color: theme.colors.accent,
          opacity: 0.85,
        },
        hovertemplate: `Theoretical z: %{x:.2f}<br>Sample: %{y:.2f} ${unitLabel}<extra></extra>`,
      },
    ];

    const layout: Partial<Layout> = {
      margin: { l: 54, r: 18, t: 28, b: 44 },
      xaxis: { title: { text: 'Theoretical Normal Quantiles (z)' } },
      yaxis: { title: { text: `Sample Quantiles${unitSuffix}` } },
    };

    return { data, layout };
  }, [qqPayload, unitLabel, unitSuffix]);

  const sensitivityPlot = useMemo(() => {
    if (!response || response.sensitivity.length === 0) return null;
    const pts = response.sensitivity;
    const trimVals = pts.map((pt) => pt.trim_pct);
    const means = pts.map((pt) => pt.mean);

    const data: Data[] = [
      {
        type: 'scatter',
        mode: 'lines+markers',
        name: 'Trimmed Mean',
        x: trimVals,
        y: means,
        line: { color: theme.colors.accent, width: 2.25 },
        marker: { size: 7, color: theme.colors.accent },
        hovertemplate: `Trim %{x}% each tail<br>Mean: %{y:.2f} ${unitLabel}<extra></extra>`,
      },
      {
        type: 'scatter',
        mode: 'markers',
        name: `Active (${runTrimPct.toFixed(1)}%)`,
        x: [runTrimPct],
        y: [response.summary.trimmed_mean],
        marker: {
          size: 11,
          color: theme.colors.critical,
          line: { color: theme.colors.surface, width: 2 },
        },
        hovertemplate: `Displayed %{x:.1f}% trim<br>Trimmed Mean: %{y:.2f} ${unitLabel}<extra></extra>`,
      },
      {
        type: 'scatter',
        mode: 'lines',
        name: `Median (${formatMetricValue(response.summary.median, unit)})`,
        x: [Math.min(...trimVals), Math.max(...trimVals)],
        y: [response.summary.median, response.summary.median],
        line: { color: theme.colors.signal, width: 1.5, dash: 'dash' },
        hoverinfo: 'skip',
      },
    ];

    const layout: Partial<Layout> = {
      margin: { l: 54, r: 18, t: 28, b: 44 },
      xaxis: {
        title: { text: 'Trim % (removed from each tail)' },
        ticksuffix: '%',
      },
      yaxis: { title: { text: `Trimmed Mean${unitSuffix}` } },
    };

    return { data, layout };
  }, [response, runTrimPct, unit, unitLabel, unitSuffix]);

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
  // The captions speak of a right tail only when the result has one.
  const rightTailed = isHeavilySkewed && (response?.summary.skew ?? 0) > 0;
  const trimmedAt = (pct: number) => response?.sensitivity.find((p) => p.trim_pct === pct)?.mean;
  const trimCaption = (() => {
    const [raw, one] = [trimmedAt(0), trimmedAt(1)];
    if (raw === undefined || one === undefined) {
      return 'How the mean moves as more of each tail is removed.';
    }
    const [from, to] = [formatMetricValue(raw, unit), formatMetricValue(one, unit)];
    return from === to
      ? `Trimming 1% from each tail leaves the mean at ${from}.`
      : `Trimming 1% from each tail moves the mean from ${from} to ${to}.`;
  })();
  // The fence flags every 1 of a rare 0/1 column, which makes them rare, not unusual.
  const flagColumn =
    response !== null &&
    response.outliers.length > 0 &&
    (response.summary.median === 0 || response.summary.median === 1) &&
    response.outliers.every((o) => o.value === 0 || o.value === 1);
  const topOutliers = response ? response.outliers.slice(0, 10) : [];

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
            Distribution &amp; outlier sensitivity analysis requires at least one
            numeric column.
          </div>
        ) : (
          <>
            <div className="flex flex-wrap items-end gap-5">
              <div className="min-w-[220px] flex-1">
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
                  onChange={(e) => setMetric(e.target.value)}
                  className="mt-1.5 w-full rounded-md border border-border bg-surface-subtle px-3 py-2 text-xs font-medium text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:opacity-60"
                >
                  {metricOptions.map((m) => (
                    <option key={m} value={m}>
                      {distributionLabel(dataset, m)}
                    </option>
                  ))}
                </select>
              </div>

              <div className="min-w-[240px] flex-1">
                <div className="flex items-center justify-between">
                  <span className="inline-flex items-center gap-1.5">
                    <label
                      htmlFor="distribution-trim-slider"
                      className="text-[11px] font-semibold uppercase tracking-wider text-ink-muted"
                    >
                      Tail Trim Sensitivity (Each Tail)
                    </label>
                    <ConceptButton
                      id="input_trim_slider"
                      label="Explain Tail Trim Sensitivity"
                    />
                  </span>
                  <span className="tabular-nums rounded-sm bg-accent-subtle px-2 py-0.5 font-mono text-xs font-semibold text-accent-ink">
                    {trimPct.toFixed(1)}%
                  </span>
                </div>
                <input
                  id="distribution-trim-slider"
                  data-testid="distribution-trim-slider"
                  type="range"
                  min={0}
                  max={5}
                  step={0.5}
                  value={trimPct}
                  onChange={(e) => handleTrimSliderChange(Number(e.target.value))}
                  className="mt-2.5 h-2 w-full cursor-pointer accent-accent"
                />
                <div className="mt-1 flex justify-between tabular-nums text-[10px] text-ink-muted">
                  <span>0% (raw)</span>
                  <span>1%</span>
                  <span>2%</span>
                  <span>3%</span>
                  <span>4%</span>
                  <span>5%</span>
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
              Dragging the trim slider updates live (debounced) to show how top/bottom tail
              trimming pulls the mean toward the median.
            </p>
          </>
        )}
      </form>

      {error && <ModuleErrorBanner error={error} onRetry={handleSubmit} />}

      {loading && !response && (
        <div className="rounded-lg border border-border bg-surface p-8 text-center text-xs text-ink-muted shadow-card">
          Computing histogram, KDE, Q-Q quantiles, and trim sensitivity curve…
        </div>
      )}

      {hasValidVocabulary && !loading && !error && !response && (
        <div className="rounded-lg border border-dashed border-border-strong bg-surface-subtle p-8 text-center">
          <p className="text-sm font-medium text-ink">
            Pick a metric and trim level, then click Analyze Distribution
          </p>
          <p className="mt-1 text-xs text-ink-muted">
            Exposes skew, non-normality, and upper-fence outliers hidden behind averages.
          </p>
        </div>
      )}

      {response && (
        <div className="space-y-4">
          <InterpretationCard
            interpretation={response.interpretation}
            sql={response.sql}
            sqlTitle="Stat Lab · Distribution & Outliers"
            onInspectSql={onInspectSql}
          />

          {/* Mean / Median / Trimmed-Mean Table + Shape Diagnostics */}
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
                    <th className="px-4 py-2">Interpretation</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  <tr className="hover:bg-surface-subtle/60">
                    <td className="px-4 py-2.5 font-medium text-ink">
                      <Term id="median_vs_mean">Arithmetic Mean (Raw)</Term>
                    </td>
                    <td className="px-4 py-2.5 text-right tabular-nums font-semibold text-ink">
                      {formatMetricValue(response.summary.mean, unit)}
                    </td>
                    <td className="px-4 py-2.5 text-right tabular-nums text-critical">
                      {formatMetricValue(meanMedianGap, unit, true)}
                      {isFiniteNumber(meanMedianGapPct)
                        ? ` (${meanMedianGapPct >= 0 ? '+' : ''}${meanMedianGapPct.toFixed(1)}%)`
                        : ''}
                    </td>
                    <td className="px-4 py-2.5 text-ink-secondary">
                      {rightTailed ? 'Pulled up by the long right tail' : 'Sensitive to extreme values'}
                    </td>
                  </tr>
                  <tr className="hover:bg-surface-subtle/60">
                    <td className="px-4 py-2.5 font-medium text-ink">
                      <Term id="trimmed_mean">Trimmed Mean</Term> ({runTrimPct.toFixed(1)}% each tail)
                    </td>
                    <td className="px-4 py-2.5 text-right tabular-nums font-semibold text-accent-ink">
                      {formatMetricValue(response.summary.trimmed_mean, unit)}
                    </td>
                    <td className="px-4 py-2.5 text-right tabular-nums text-ink-secondary">
                      {formatMetricValue(
                        response.summary.trimmed_mean - response.summary.median,
                        unit,
                        true,
                      )}
                    </td>
                    <td className="px-4 py-2.5 text-ink-secondary">
                      Robust mean after trimming extreme tails
                    </td>
                  </tr>
                  <tr className="hover:bg-surface-subtle/60">
                    <td className="px-4 py-2.5 font-medium text-ink">
                      <Term id="median_vs_mean">Median (50th percentile)</Term>
                    </td>
                    <td className="px-4 py-2.5 text-right tabular-nums font-semibold text-signal">
                      {formatMetricValue(response.summary.median, unit)}
                    </td>
                    <td className="px-4 py-2.5 text-right tabular-nums text-ink-muted">
                      Baseline
                    </td>
                    <td className="px-4 py-2.5 text-ink-secondary">
                      Typical observation, unaffected by extremes
                    </td>
                  </tr>
                </tbody>
              </table>
            </div>

            <div className="grid grid-cols-2 gap-3 rounded-lg border border-border bg-surface p-4 shadow-card">
              <div>
                <div className="text-[11px] font-medium text-ink-muted">
                  <Term id="skewness">Skewness (γ₁)</Term>
                </div>
                <div className="mt-1 tabular-nums text-lg font-semibold text-ink">
                  {formatNum(response.summary.skew, 2)}
                </div>
                <span
                  className={`mt-1 inline-flex items-center gap-1 rounded-sm border px-1.5 py-0.5 text-[10px] font-semibold ${
                    isHeavilySkewed
                      ? 'border-warning/30 bg-warning-subtle text-warning'
                      : 'border-signal/25 bg-signal-subtle text-signal'
                  }`}
                >
                  <span aria-hidden="true">{isHeavilySkewed ? '▲' : '✓'}</span>
                  {isHeavilySkewed ? 'Heavy skew' : 'Moderate'}
                </span>
              </div>

              <div>
                <div className="text-[11px] font-medium text-ink-muted">
                  <Term id="kurtosis">Excess Kurtosis</Term>
                </div>
                <div className="mt-1 tabular-nums text-lg font-semibold text-ink">
                  {formatNum(response.summary.kurtosis, 1)}
                </div>
                <div className="mt-1 text-[11px] text-ink-muted">
                  Normal = 0
                </div>
              </div>

              <div>
                <div className="text-[11px] font-medium text-ink-muted">
                  Sample Size (n)
                </div>
                <div className="mt-1 tabular-nums text-lg font-semibold text-ink">
                  {formatInt(response.summary.n)}
                </div>
              </div>

              <div>
                <div className="text-[11px] font-medium text-ink-muted">
                  Upper Outliers
                </div>
                <div className="mt-1 tabular-nums text-lg font-semibold text-ink">
                  {formatInt(response.outliers.length)}
                </div>
                <div className="text-[11px] text-ink-muted">
                  &gt; <Term id="outlier_fences">1.5×IQR fence</Term>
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
                  ? 'Amber bar: the top bin, from the 99th percentile to the maximum.'
                  : 'Distribution with Median, Trimmed Mean, and Mean reference markers.'}
              </p>
              <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1 rounded-md border border-border bg-surface-subtle px-3 py-1.5 text-[11px]">
                <span className="inline-flex items-center gap-1.5 tabular-nums font-medium text-signal">
                  <span
                    aria-hidden="true"
                    className="inline-block h-0.5 w-3.5 bg-signal"
                  />
                  Median {formatMetricValue(response.summary.median, unit)}
                </span>
                <span className="inline-flex items-center gap-1.5 tabular-nums font-medium text-accent-ink">
                  <span
                    aria-hidden="true"
                    className="inline-block w-3.5 border-t-2 border-dotted border-accent"
                  />
                  Trimmed {formatMetricValue(response.summary.trimmed_mean, unit)}
                </span>
                <span className="inline-flex items-center gap-1.5 tabular-nums font-medium text-critical">
                  <span
                    aria-hidden="true"
                    className="inline-block w-3.5 border-t-2 border-dashed border-critical"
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
                <span className="inline-flex items-center gap-1.5 text-ink-secondary">
                  <span
                    aria-hidden="true"
                    className="inline-block w-3.5 border-t-2"
                    style={{ borderColor: theme.colors.chartPalette[1] }}
                  />
                  KDE density
                </span>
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
              <h4 className="text-xs font-semibold uppercase tracking-wider text-ink-muted">
                <Term id="qq_plot">Normal Q-Q Diagnostic Plot</Term>
              </h4>
              <p className="mt-0.5 text-xs text-ink-muted">
                {rightTailed
                  ? 'Upward bend above the dashed line reveals a heavy right tail.'
                  : 'Points bending away from the dashed line mark tails heavier or lighter than normal.'}
              </p>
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

          {/* Trim Sensitivity Curve + Top Outliers */}
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
            <div className="min-w-0 overflow-hidden rounded-lg border border-border bg-surface p-4 shadow-card lg:col-span-2">
              <h4 className="text-xs font-semibold uppercase tracking-wider text-ink-muted">
                Trim Sensitivity Curve (0% to 5% Each Tail)
              </h4>
              <p className="mt-0.5 text-xs text-ink-muted">
                {trimCaption}
              </p>
              <div className="mt-2">
                {sensitivityPlot ? (
                  <ChartFrame
                    data={sensitivityPlot.data}
                    layout={sensitivityPlot.layout}
                    heightPx={250}
                  />
                ) : (
                  <div className="flex h-[250px] items-center justify-center text-xs text-ink-muted">
                    Sensitivity curve unavailable.
                  </div>
                )}
              </div>
            </div>

            <div className="overflow-x-auto rounded-lg border border-border bg-surface shadow-card">
              <div className="flex items-center justify-between border-b border-border bg-surface-subtle px-4 py-2.5">
                <span className="text-[11px] font-semibold uppercase tracking-wider text-ink-muted">
                  Top Outliers
                </span>
                <span className="tabular-nums text-[11px] text-ink-muted">
                  {topOutliers.length} of {formatInt(response.outliers.length)}
                </span>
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
                        No observations above upper 1.5×IQR fence.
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
        </div>
      )}
    </div>
  );
}
