import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import type { Data, Layout, Shape } from 'plotly.js';
import { post } from '../../api/client';
import { useDashboardStore } from '../../state/lens';
import { hexToRgbChannels, semanticColors, theme } from '../../theme';
import { ConceptButton, EvidenceBadge, Term } from '../explain';
import { ChartFrame } from './ChartFrame';
import {
  formatInterval,
  formatMetricValue,
  formatPValue,
  isAbortError,
  toModuleError,
} from './format';
import { InterpretationCard } from './InterpretationCard';
import { ModuleErrorBanner } from './ModuleErrorBanner';
import {
  type FilterOptionsResponse,
  type Filters,
  type ModuleErrorState,
  type SqlTraceEntry,
  type StatLabOptionsResponse,
  type StatLabPreset,
  type TimeseriesRequest,
  type TimeseriesResponse,
} from './types';
import {
  isNovaCart,
  metricUnit,
  pickDefault,
  presetRequest,
  timeseriesLabel,
  unitText,
} from './vocabulary';

export interface TimeSeriesModuleProps {
  filters: Filters;
  filterOptions: FilterOptionsResponse | null;
  /** Vocabulary of the active dataset; the workbench remounts on dataset change. */
  options: StatLabOptionsResponse;
  preset: StatLabPreset | null;
  onInspectSql: (title: string, traces: SqlTraceEntry[]) => void;
}

type LatencyStatistic = 'mean' | 'p75' | 'p95';

const STATISTIC_OPTIONS: readonly { value: LatencyStatistic; label: string; short: string }[] = [
  { value: 'mean', label: 'Mean', short: 'Mean' },
  { value: 'p75', label: '75th percentile (p75)', short: 'p75' },
  { value: 'p95', label: '95th percentile (p95)', short: 'p95' },
];

const STATISTIC_SHORT_LABELS: Record<LatencyStatistic, string> = {
  mean: 'Mean',
  p75: 'p75',
  p95: 'p95',
};

function isLatencyStatistic(value: unknown): value is LatencyStatistic {
  return value === 'mean' || value === 'p75' || value === 'p95';
}

function formatCusumP(
  fallbackP: number | null | undefined,
  cusumP: TimeseriesResponse['cusum_p'],
  nested = false,
): string {
  if (cusumP) {
    if (cusumP.floor_hit) {
      const floor = 1 / (cusumP.resamples + 1);
      const floorText = floor >= 0.001 ? floor.toFixed(3) : floor.toFixed(4);
      return nested
        ? `p < ${floorText}, ${cusumP.resamples} resamples`
        : `p < ${floorText} (${cusumP.resamples} resamples)`;
    }
    return nested
      ? `p = ${formatPValue(cusumP.value)}, ${cusumP.resamples} resamples`
      : `p = ${formatPValue(cusumP.value)} (${cusumP.resamples} resamples)`;
  }
  return `p = ${formatPValue(fallbackP)}`;
}

function formatVarianceP(pValue: number | null | undefined): string {
  if (pValue == null || !Number.isFinite(pValue)) return 'p not defined';
  if (pValue <= 0.001 + 1e-12) return 'p < 0.001';
  return `p = ${formatPValue(pValue)}`;
}

function rgbToRgba(hex: string, alpha: number): string {
  const [r, g, b] = hexToRgbChannels(hex).split(' ');
  return `rgba(${r}, ${g}, ${b}, ${alpha})`;
}

/** The widest share of the date axis one changepoint label covers, at 1024 px. */
const LABEL_SHARE = 0.22;

/**
 * A row and anchor per changepoint label (dates ascending): a label that would
 * run into the one before it drops a row, and labels near an end open inwards.
 */
function changepointLabelRows(
  dates: readonly string[],
  [from, to]: [string, string],
): { row: number; anchor: 'left' | 'center' | 'right' }[] {
  const span = Date.parse(to) - Date.parse(from) || 1;
  const takenUntil: number[] = [];
  return dates.map((date) => {
    const at = (Date.parse(date) - Date.parse(from)) / span;
    const anchor = at < LABEL_SHARE / 2 ? 'left' : at > 1 - LABEL_SHARE / 2 ? 'right' : 'center';
    const start = at - (anchor === 'left' ? 0 : anchor === 'right' ? 1 : 0.5) * LABEL_SHARE;
    let row = takenUntil.findIndex((end) => end <= start);
    if (row === -1) row = takenUntil.length;
    takenUntil[row] = start + LABEL_SHARE;
    return { row: row % 4, anchor };
  });
}

export function TimeSeriesModule({
  filters,
  options,
  preset,
  onInspectSql,
}: TimeSeriesModuleProps) {
  const setFilterValues = useDashboardStore((s) => s.setFilterValues);

  const dataset = options.dataset;
  const metricOptions = options.timeseries.metrics;
  const [metric, setMetric] = useState<string>(() =>
    pickDefault(dataset, metricOptions, 'checkout_latency_ms'),
  );
  const [statistic, setStatistic] = useState<LatencyStatistic>('mean');
  const [freq, setFreq] = useState<'D' | 'W'>('D');
  const [horizonInput, setHorizonInput] = useState<string>('30');

  const [response, setResponse] = useState<TimeseriesResponse | null>(null);
  const [runMetric, setRunMetric] = useState<string>(metric);
  const [runFreq, setRunFreq] = useState<'D' | 'W'>(freq);
  const [runStatistic, setRunStatistic] = useState<LatencyStatistic | null>(null);
  const [loading, setLoading] = useState<boolean>(false);
  const [error, setError] = useState<ModuleErrorState | null>(null);

  const abortRef = useRef<AbortController | null>(null);

  const supportsDeviceFilter = options.filters.includes('devices');
  const supportsStatistic = isNovaCart(dataset) && metric === 'checkout_latency_ms';
  const activeDevices = filters.devices ?? [];

  const parsedHorizon = Number.parseInt(horizonInput, 10);
  const horizonValid =
    Number.isInteger(parsedHorizon) &&
    parsedHorizon >= 1 &&
    parsedHorizon <= 365;

  const executeRun = useCallback((payload: TimeseriesRequest) => {
    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;

    setLoading(true);
    setError(null);

    post<TimeseriesResponse, TimeseriesRequest>(
      '/api/statlab/timeseries',
      payload,
      { signal: controller.signal },
    )
      .then((res) => {
        if (controller.signal.aborted) return;
        setResponse(res);
        setRunMetric(payload.metric);
        setRunFreq(payload.freq === 'W' ? 'W' : 'D');
        setRunStatistic(
          isLatencyStatistic(res.statistic)
            ? res.statistic
            : isLatencyStatistic(payload.statistic)
              ? payload.statistic
              : null,
        );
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
    return () => abortRef.current?.abort();
  }, []);

  // Mirror a preset in the form and run it as sent (StrictMode-safe).
  useEffect(() => {
    if (!preset) return;

    const p = preset.params;
    if (typeof p.metric === 'string') setMetric(p.metric);
    setStatistic(isLatencyStatistic(p.statistic) ? p.statistic : 'mean');
    setFreq(p.freq === 'W' ? 'W' : 'D');
    setHorizonInput(String(typeof p.horizon === 'number' ? p.horizon : 30));

    const controller = executeRun(presetRequest<TimeseriesRequest>(preset));
    return () => {
      controller.abort();
      if (abortRef.current === controller) {
        abortRef.current = null;
        setLoading(false);
      }
    };
  }, [preset, executeRun]);

  const hasValidVocabulary = metricOptions.length > 0;

  const handleSubmit = () => {
    if (!hasValidVocabulary) {
      setError({
        code: 'insufficient_data',
        message: 'Time-Series analysis requires a date column in this dataset.',
      });
      return;
    }
    if (!horizonValid) {
      setError({
        code: 'bad_filter',
        message: 'Forecast horizon must be a whole number between 1 and 365.',
      });
      return;
    }
    const payload: TimeseriesRequest = {
      filters,
      metric,
      freq,
      horizon: parsedHorizon,
      ...(supportsStatistic ? { statistic } : {}),
    };
    executeRun(payload);
  };

  const unit =
    !isNovaCart(dataset) && runMetric === 'rows'
      ? 'count'
      : metricUnit(dataset, runMetric);
  const unitLabel = isNovaCart(dataset) ? unitText(unit) : '';
  const activeRunStatistic: LatencyStatistic | null =
    isNovaCart(dataset) && runMetric === 'checkout_latency_ms'
      ? (isLatencyStatistic(response?.statistic) ? response.statistic : runStatistic ?? 'mean')
      : null;
  const valueAxisTitle = isNovaCart(dataset)
    ? activeRunStatistic && activeRunStatistic !== 'mean'
      ? `${STATISTIC_SHORT_LABELS[activeRunStatistic]} (${unitLabel})`
      : unitLabel
    : timeseriesLabel(dataset, runMetric, options.distribution.metrics);

  const blockLength = response?.cusum_p?.block_length ?? null;
  const approxBlocks =
    blockLength && blockLength > 0 && response ? response.stl.length / blockLength : null;
  const isFewBlocks =
    response?.interpretation.details.assumptions.some(
      (a) => a.name === 'Enough bootstrap blocks' && !a.passed,
    ) ?? false;
  const hasBacktestCaveat =
    response?.forecast_caveats?.some((c) => c.startsWith('Rolling-origin backtest covered')) ??
    false;
  const periodUnitLabel =
    runFreq === 'W'
      ? blockLength === 1
        ? 'week'
        : 'weeks'
      : blockLength === 1
        ? 'day'
        : 'days';

  const stlPanels = useMemo(() => {
    if (!response || response.stl.length === 0) return null;
    const dates = response.stl.map((pt) => pt.date);
    const xRange: [string, string] = [dates[0], dates[dates.length - 1]];
    const cpColor = isFewBlocks ? semanticColors.caution.fg : theme.colors.critical;
    const cpBg = isFewBlocks ? semanticColors.caution.bg : theme.colors.criticalSubtle;

    const cpShapes: Partial<Shape>[] = response.changepoints.map((cp) => ({
      type: 'line',
      x0: cp.date,
      x1: cp.date,
      y0: 0,
      y1: 1,
      yref: 'paper',
      line: { color: cpColor, width: 1.75, dash: 'dash' },
    }));

    const labelRows = changepointLabelRows(
      response.changepoints.map((cp) => cp.date),
      xRange,
    );
    const cpAnnotations: NonNullable<Layout['annotations']> =
      response.changepoints.map((cp, i) => {
        const displaySize =
          i === 0 && response.level_shift ? response.level_shift.size : cp.magnitude;
        const sizeLabel =
          i === 0 && response.level_shift ? 'adj. ' : '';
        return {
          x: cp.date,
          y: 1.04 - labelRows[i].row * 0.2,
          xanchor: labelRows[i].anchor,
          yref: 'paper',
          text: `${cp.date} (${sizeLabel}${formatMetricValue(displaySize, unit, true)})`,
          showarrow: false,
          font: { size: 10, color: cpColor },
          bgcolor: cpBg,
          bordercolor: cpColor,
          borderwidth: 1,
          borderpad: 2,
        };
      });

    const sharedMargin = { l: 58, r: 18, t: 10, b: 8 };

    return {
      observed: {
        data: [
          {
            type: 'scatter',
            mode: 'lines',
            name: 'Observed',
            x: dates,
            y: response.stl.map((pt) => pt.observed),
            line: { color: theme.colors.textPrimary, width: 1.5 },
            hovertemplate: `%{x}<br>Observed: %{y:.2f} ${unitLabel}<extra></extra>`,
          } as Data,
        ],
        layout: {
          showlegend: false,
          margin: { l: 58, r: 18, t: 24, b: 8 },
          xaxis: { range: xRange, showticklabels: false },
          yaxis: { title: { text: 'Observed' } },
          shapes: cpShapes,
          annotations: cpAnnotations,
        } as Partial<Layout>,
      },
      trend: {
        data: [
          {
            type: 'scatter',
            mode: 'lines',
            name: 'Trend',
            x: dates,
            y: response.stl.map((pt) => pt.trend),
            line: { color: semanticColors.adjusted.fg, width: 2 },
            hovertemplate: `%{x}<br>Trend: %{y:.2f} ${unitLabel}<extra></extra>`,
          } as Data,
        ],
        layout: {
          showlegend: false,
          margin: sharedMargin,
          xaxis: { range: xRange, showticklabels: false },
          yaxis: { title: { text: 'Trend' } },
          shapes: cpShapes,
        } as Partial<Layout>,
      },
      seasonal: {
        data: [
          {
            type: 'scatter',
            mode: 'lines',
            name: 'Seasonal',
            x: dates,
            y: response.stl.map((pt) => pt.seasonal),
            line: { color: semanticColors.up.fg, width: 1.4 },
            hovertemplate: `%{x}<br>Seasonal: %{y:+.2f} ${unitLabel}<extra></extra>`,
          } as Data,
        ],
        layout: {
          showlegend: false,
          margin: sharedMargin,
          xaxis: { range: xRange, showticklabels: false },
          yaxis: { title: { text: 'Seasonal' }, zeroline: true },
          shapes: cpShapes,
        } as Partial<Layout>,
      },
      resid: {
        data: [
          {
            type: 'bar',
            name: 'Residual',
            x: dates,
            y: response.stl.map((pt) => pt.resid),
            marker: { color: semanticColors.raw.fg },
            hovertemplate: `%{x}<br>Residual: %{y:+.2f} ${unitLabel}<extra></extra>`,
          } as Data,
        ],
        layout: {
          showlegend: false,
          margin: { l: 58, r: 18, t: 10, b: 36 },
          xaxis: { range: xRange, title: { text: 'Date' } },
          yaxis: { title: { text: 'Residual' }, zeroline: true },
          shapes: cpShapes,
        } as Partial<Layout>,
      },
    };
  }, [response, unit, unitLabel, isFewBlocks]);

  const forecastPlot = useMemo(() => {
    if (!response || response.forecast.length === 0) return null;
    const fitFrom = response.forecast_fit_from ?? null;
    const fitIdx = fitFrom ? response.stl.findIndex((pt) => pt.date === fitFrom) : -1;
    // Include at least 60 trailing periods, or extend slightly to show post-break fit origin.
    const defaultStart = Math.max(0, response.stl.length - 60);
    const historyStart =
      fitIdx > 0 && response.stl.length - fitIdx <= 150
        ? Math.min(defaultStart, Math.max(0, fitIdx - 14))
        : defaultStart;
    const recentHistory = response.stl.slice(historyStart);
    const fc = response.forecast;
    const fcDates = fc.map((pt) => pt.date);

    const band95Fill = rgbToRgba(semanticColors.adjusted.fg, 0.11);
    const band80Fill = rgbToRgba(semanticColors.adjusted.fg, 0.22);

    const traces: Data[] = [
      {
        type: 'scatter',
        mode: 'lines',
        name: 'Recent Observed',
        x: recentHistory.map((pt) => pt.date),
        y: recentHistory.map((pt) => pt.observed),
        line: { color: semanticColors.raw.fg, width: 1.75 },
        hovertemplate: `%{x}<br>Observed: %{y:.2f} ${unitLabel}<extra></extra>`,
      },
      {
        type: 'scatter',
        mode: 'lines',
        name: '95% PI (lower)',
        x: fcDates,
        y: fc.map((pt) => pt.lo95),
        line: { width: 0 },
        showlegend: false,
        hoverinfo: 'skip',
      },
      {
        type: 'scatter',
        mode: 'lines',
        name: '95% Prediction Interval',
        x: fcDates,
        y: fc.map((pt) => pt.hi95),
        fill: 'tonexty',
        fillcolor: band95Fill,
        line: { width: 0 },
        hovertemplate: `%{x}<br>95% high: %{y:.2f} ${unitLabel}<extra></extra>`,
      },
      {
        type: 'scatter',
        mode: 'lines',
        name: '80% PI (lower)',
        x: fcDates,
        y: fc.map((pt) => pt.lo80),
        line: { width: 0 },
        showlegend: false,
        hoverinfo: 'skip',
      },
      {
        type: 'scatter',
        mode: 'lines',
        name: '80% Prediction Interval',
        x: fcDates,
        y: fc.map((pt) => pt.hi80),
        fill: 'tonexty',
        fillcolor: band80Fill,
        line: { width: 0 },
        hovertemplate: `%{x}<br>80% high: %{y:.2f} ${unitLabel}<extra></extra>`,
      },
      {
        type: 'scatter',
        mode: 'lines',
        name: 'Forecast Mean',
        x: fcDates,
        y: fc.map((pt) => pt.mean),
        line: { color: semanticColors.adjusted.fg, width: 2.25 },
        customdata: fc.map((pt) => [pt.lo80, pt.hi80, pt.lo95, pt.hi95]),
        hovertemplate:
          `<b>%{x}</b><br>Mean: %{y:.2f} ${unitLabel}<br>80% PI: [%{customdata[0]:.1f}, %{customdata[1]:.1f}]<br>95% PI: [%{customdata[2]:.1f}, %{customdata[3]:.1f}]<extra></extra>`,
      },
    ];

    const boundaryDate = fcDates[0];
    const shapes: Partial<Shape>[] = [
      {
        type: 'line',
        x0: boundaryDate,
        x1: boundaryDate,
        y0: 0,
        y1: 1,
        yref: 'paper',
        line: { color: theme.colors.borderStrong, width: 1.5, dash: 'dot' },
      },
    ];
    const annotations: NonNullable<Layout['annotations']> = [
      {
        x: boundaryDate,
        y: 1.02,
        yref: 'paper',
        text: 'Forecast start',
        showarrow: false,
        xanchor: 'left',
        xshift: 4,
        font: { size: 10, color: theme.colors.textMuted },
      },
    ];

    const showPostBreakMarker =
      fitFrom !== null &&
      fitIdx > 0 &&
      recentHistory.some((pt) => pt.date === fitFrom);
    if (showPostBreakMarker && fitFrom) {
      shapes.push({
        type: 'line',
        x0: fitFrom,
        x1: fitFrom,
        y0: 0,
        y1: 1,
        yref: 'paper',
        line: { color: semanticColors.adjusted.fg, width: 1.25, dash: 'dash' },
      });
      annotations.push({
        x: fitFrom,
        y: 1.02,
        yref: 'paper',
        text: `ETS fit from ${fitFrom}`,
        showarrow: false,
        xanchor: 'left',
        xshift: 4,
        font: { size: 10, color: semanticColors.adjusted.fg },
      });
    }

    const layout: Partial<Layout> = {
      margin: { l: 58, r: 18, t: 28, b: 44 },
      xaxis: { title: { text: 'Date' } },
      yaxis: { title: { text: valueAxisTitle } },
      shapes,
      annotations,
    };

    return { data: traces, layout, historyCount: recentHistory.length };
  }, [response, unitLabel, valueAxisTitle]);

  const lastForecast =
    response && response.forecast.length > 0
      ? response.forecast[response.forecast.length - 1]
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
            Time-Series decomposition and forecasting require a date column in the
            uploaded dataset.
          </div>
        ) : (
          <>
            <div className="flex flex-wrap items-end gap-4">
              <div className="min-w-[200px] flex-1">
                <div className="flex items-center gap-1.5">
                  <label
                    htmlFor="timeseries-metric"
                    className="text-[13px] font-semibold uppercase tracking-wider text-ink-muted"
                  >
                    Metric
                  </label>
                  <ConceptButton
                    id="input_ts_metric"
                    label="Explain Time-Series Metric"
                  />
                </div>
                <select
                  id="timeseries-metric"
                  data-testid="timeseries-metric"
                  value={metric}
                  onChange={(e) => setMetric(e.target.value)}
                  className="mt-1.5 w-full rounded-md border border-border bg-surface-subtle px-3 py-2 text-xs font-medium text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:opacity-60"
                >
                  {metricOptions.map((m) => (
                    <option key={m} value={m}>
                      {timeseriesLabel(dataset, m, options.distribution.metrics)}
                    </option>
                  ))}
                </select>
              </div>

              {supportsStatistic && (
                <div className="w-[195px]">
                  <label
                    htmlFor="timeseries-statistic"
                    className="block text-[13px] font-semibold uppercase tracking-wider text-ink-muted"
                  >
                    Statistic
                  </label>
                  <select
                    id="timeseries-statistic"
                    data-testid="timeseries-statistic"
                    value={statistic}
                    onChange={(e) => setStatistic(e.target.value as LatencyStatistic)}
                    className="mt-1.5 w-full rounded-md border border-border bg-surface-subtle px-3 py-2 text-xs font-medium text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                  >
                    {STATISTIC_OPTIONS.map((opt) => (
                      <option key={opt.value} value={opt.value}>
                        {opt.label}
                      </option>
                    ))}
                  </select>
                </div>
              )}

              <div className="w-[140px]">
                <div className="flex items-center gap-1.5">
                  <label
                    htmlFor="timeseries-freq"
                    className="text-[13px] font-semibold uppercase tracking-wider text-ink-muted"
                  >
                    Frequency
                  </label>
                  <ConceptButton
                    id="input_ts_freq"
                    label="Explain Frequency"
                  />
                </div>
                <select
                  id="timeseries-freq"
                  data-testid="timeseries-freq"
                  value={freq}
                  onChange={(e) => setFreq(e.target.value as 'D' | 'W')}
                  className="mt-1.5 w-full rounded-md border border-border bg-surface-subtle px-3 py-2 text-xs font-medium text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                >
                  <option value="D">Daily (D)</option>
                  <option value="W">Weekly (W)</option>
                </select>
              </div>

              <div className="w-[130px]">
                <div className="flex items-center gap-1.5">
                  <label
                    htmlFor="timeseries-horizon"
                    className="text-[13px] font-semibold uppercase tracking-wider text-ink-muted"
                  >
                    Horizon ({freq === 'W' ? 'weeks' : 'days'})
                  </label>
                  <ConceptButton
                    id="input_ts_horizon"
                    label="Explain Forecast Horizon"
                  />
                </div>
                <input
                  id="timeseries-horizon"
                  data-testid="timeseries-horizon"
                  type="number"
                  min={1}
                  max={365}
                  value={horizonInput}
                  onChange={(e) => setHorizonInput(e.target.value)}
                  className={`mt-1.5 w-full rounded-md border bg-surface-subtle px-3 py-2 tabular-nums text-xs font-medium text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent ${
                    horizonValid ? 'border-border' : 'border-critical'
                  }`}
                  aria-invalid={!horizonValid}
                  aria-describedby={horizonValid ? undefined : 'timeseries-horizon-error'}
                />
                {!horizonValid && (
                  <p id="timeseries-horizon-error" className="mt-1 text-[13px] text-critical">
                    Enter a whole number, 1–365.
                  </p>
                )}
              </div>

              <button
                type="submit"
                data-testid="timeseries-run"
                disabled={loading || !horizonValid}
                className="inline-flex items-center gap-2 rounded-md bg-accent px-4 py-2 text-xs font-semibold text-surface shadow-card transition-colors hover:bg-accent-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:cursor-not-allowed disabled:opacity-60"
              >
                {loading ? 'Decomposing…' : 'Analyze Series'}
              </button>
            </div>

            {supportsDeviceFilter && (
              <div className="mt-3 flex flex-wrap items-center gap-2 border-t border-border/70 pt-2.5 text-[13px] text-ink-muted">
                <span className="inline-flex items-center gap-1 font-semibold uppercase tracking-wider">
                  Global device filter
                  <ConceptButton
                    id="input_ts_device"
                    label="Explain Device Filter"
                  />
                </span>
                <span
                  data-testid="timeseries-device-chip"
                  style={
                    activeDevices.length > 0
                      ? {
                          color: semanticColors.adjusted.fg,
                          backgroundColor: semanticColors.adjusted.bg,
                          borderColor: semanticColors.adjusted.border,
                        }
                      : {
                          color: semanticColors.raw.fg,
                          backgroundColor: semanticColors.raw.bg,
                          borderColor: semanticColors.raw.border,
                        }
                  }
                  className="inline-flex items-center gap-1.5 rounded-sm border px-2 py-0.5 font-medium"
                >
                  <span>
                    {activeDevices.length === 0
                      ? 'All devices'
                      : `${activeDevices.length === 1 ? 'Device' : 'Devices'}: ${activeDevices.join(', ')}`}
                  </span>
                  {activeDevices.length > 0 && (
                    <button
                      type="button"
                      aria-label="Clear global device filter"
                      onClick={() => setFilterValues('devices', [])}
                      className="ml-0.5 inline-flex h-4 w-4 items-center justify-center rounded-sm text-xs leading-none opacity-80 transition-opacity hover:opacity-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                    >
                      ×
                    </button>
                  )}
                </span>
                <span>
                  {activeDevices.length === 0
                    ? 'Change devices in the global filter bar above (e.g. mobile for checkout latency).'
                    : 'Linked to the global filter bar above.'}
                </span>
              </div>
            )}
          </>
        )}
      </form>

      {error && <ModuleErrorBanner error={error} onRetry={handleSubmit} />}

      {loading && !response && (
        <div className="rounded-lg border border-border bg-surface p-8 text-center text-xs text-ink-muted shadow-card">
          Running step-adjusted STL decomposition, moving-block bootstrap CUSUM, and post-break ETS forecast…
        </div>
      )}

      {hasValidVocabulary && !loading && !error && !response && (
        <div className="rounded-lg border border-dashed border-border-strong bg-surface-subtle p-8 text-center">
          <p className="text-sm font-medium text-ink">
            Select a metric, frequency, and horizon, then click Analyze Series
          </p>
          <p className="mt-1 text-xs text-ink-muted">
            Separates trend and weekly seasonality so structural{' '}
            <Term id="level_shift">level shifts</Term> stand out clearly.
          </p>
        </div>
      )}

      {response && (
        <div className="space-y-4">
          {/* Changepoint & Diagnostics Summary Card */}
          <div className="space-y-3 rounded-lg border border-border bg-surface px-5 py-4 shadow-card">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-xs font-semibold uppercase tracking-wider text-ink-muted">
                  Detected <Term id="changepoint">Changepoints</Term>
                </span>
                <EvidenceBadge
                  level={response.interpretation.evidence_level ?? 'descriptive'}
                  detail="Time-series decomposition, level-shift tests, and forecasts describe patterns in observed history; they do not establish cause on their own."
                />
                {activeRunStatistic && (
                  <span
                    data-testid="timeseries-active-statistic"
                    style={{
                      color: semanticColors.adjusted.fg,
                      backgroundColor: semanticColors.adjusted.bg,
                      borderColor: semanticColors.adjusted.border,
                    }}
                    className="inline-flex items-center rounded-sm border px-2 py-0.5 text-[13px] font-medium"
                  >
                    Latency:{' '}
                    {activeRunStatistic === 'mean' ? (
                      STATISTIC_SHORT_LABELS[activeRunStatistic]
                    ) : (
                      <Term id="p75_p95">{STATISTIC_SHORT_LABELS[activeRunStatistic]}</Term>
                    )}
                  </span>
                )}
              </div>

              <div className="tabular-nums text-xs text-ink-muted">
                {response.stl.length} periods observed · {response.forecast.length} forecast
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              {response.changepoints.length === 0 ? (
                <span
                  style={{
                    color: semanticColors.neutral.fg,
                    backgroundColor: semanticColors.neutral.bg,
                    borderColor: semanticColors.neutral.border,
                  }}
                  className="inline-flex items-center gap-1 rounded-sm border px-2 py-0.5 text-xs font-medium"
                >
                  <span aria-hidden="true">○</span>
                  None detected
                </span>
              ) : (
                response.changepoints.map((cp, idx) => (
                  <span
                    key={cp.date}
                    style={
                      isFewBlocks
                        ? {
                            color: semanticColors.caution.fg,
                            backgroundColor: semanticColors.caution.bg,
                            borderColor: semanticColors.caution.border,
                          }
                        : undefined
                    }
                    className={`inline-flex items-center gap-1.5 rounded-sm border px-2.5 py-1 tabular-nums text-xs font-medium ${
                      isFewBlocks
                        ? ''
                        : 'border-critical/30 bg-critical-subtle text-critical'
                    }`}
                  >
                    <span aria-hidden="true">{isFewBlocks ? '▲' : '●'}</span>
                    <span className="font-mono font-semibold">{cp.date}</span>
                    <span>
                      raw mean Δ {formatMetricValue(cp.magnitude, unit, true)}
                    </span>
                    <span className="opacity-85">
                      ({formatCusumP(cp.p_value, idx === 0 ? response.cusum_p : null, true)})
                    </span>
                  </span>
                ))
              )}
            </div>

            {/* Few-blocks caveat banner */}
            {isFewBlocks && (
              <div
                data-testid="timeseries-few-blocks-caveat"
                role="status"
                style={{
                  color: semanticColors.caution.fg,
                  backgroundColor: semanticColors.caution.bg,
                  borderColor: semanticColors.caution.border,
                }}
                className="rounded-md border px-3.5 py-2.5 text-xs leading-relaxed"
              >
                <div className="font-semibold">
                  ▲ Few bootstrap blocks — treat the changepoint p-value as tentative
                </div>
                <p className="mt-0.5 text-ink-secondary">
                  Only{' '}
                  {approxBlocks !== null ? `about ${approxBlocks.toFixed(1)}` : 'fewer than 8'}{' '}
                  moving blocks fit in this persistent series (below 8), so the block-bootstrap
                  p-value is optimistic (false-alarm rate around 13–16% instead of 5%). Do not
                  call a shift clear on this test alone — corroborate with a longer history or an
                  external event log.
                </p>
              </div>
            )}

            {/* Wave 5 Diagnostics Strip: Level-Shift Intervention · Block-Bootstrap CUSUM · Spread Check */}
            {(response.level_shift || response.cusum_p || response.variance_change) && (
              <div className="grid grid-cols-1 gap-3 border-t border-border/70 pt-3 md:grid-cols-3">
                {/* Level-Shift Intervention */}
                <div
                  data-testid="timeseries-level-shift"
                  className="rounded-md border border-border bg-surface-subtle px-3.5 py-2.5"
                >
                  <div className="flex flex-wrap items-center justify-between gap-1.5">
                    <span className="text-[13px] font-semibold uppercase tracking-wider text-ink-muted">
                      <Term id="level_shift">Level-Shift Intervention</Term>
                    </span>
                    {response.level_shift?.removed_from_stl && (
                      <span
                        style={{
                          color: semanticColors.adjusted.fg,
                          backgroundColor: semanticColors.adjusted.bg,
                          borderColor: semanticColors.adjusted.border,
                        }}
                        className="rounded-sm border px-1.5 py-0.5 text-[13px] font-semibold"
                      >
                        Removed from STL
                      </span>
                    )}
                  </div>
                  {response.level_shift ? (
                    <>
                      <div className="mt-1 tabular-nums text-sm font-semibold text-ink">
                        {formatMetricValue(response.level_shift.size, unit, true)}{' '}
                        <span className="font-mono text-xs font-normal text-ink-muted">
                          on {response.level_shift.date}
                        </span>
                      </div>
                      <div className="mt-0.5 tabular-nums text-[13px] text-ink-secondary">
                        Trend- &amp; weekday-adjusted · <Term id="confidence_interval">95% CI</Term>:{' '}
                        {formatInterval(
                          response.level_shift.ci_low,
                          response.level_shift.ci_high,
                          (v) => formatMetricValue(v, unit, true),
                        )}
                      </div>
                    </>
                  ) : (
                    <div className="mt-1 text-xs text-ink-secondary">
                      No step intervention fitted (no changepoint detected).
                    </div>
                  )}
                </div>

                {/* Moving-Block Bootstrap CUSUM */}
                <div
                  data-testid="timeseries-cusum-p"
                  className="rounded-md border border-border bg-surface-subtle px-3.5 py-2.5"
                >
                  <div className="text-[13px] font-semibold uppercase tracking-wider text-ink-muted">
                    <Term id="bootstrap">Block-Bootstrap</Term>{' '}
                    <Term id="cusum">CUSUM</Term>
                  </div>
                  {response.cusum_p ? (
                    <>
                      <div className="mt-1 tabular-nums text-sm font-semibold text-ink">
                        {formatCusumP(response.cusum_p.value, response.cusum_p)}
                      </div>
                      <div className="mt-0.5 tabular-nums text-[13px] text-ink-secondary">
                        {response.cusum_p.block_length != null
                          ? `Block length ${response.cusum_p.block_length} ${periodUnitLabel}`
                          : 'Automatic block length'}
                        {approxBlocks !== null ? ` (~${approxBlocks.toFixed(0)} blocks)` : ''}
                      </div>
                    </>
                  ) : (
                    <div className="mt-1 text-xs text-ink-secondary">
                      Series too short for moving-block bootstrap CUSUM.
                    </div>
                  )}
                </div>

                {/* Variance-Change Check */}
                <div
                  data-testid="timeseries-variance-change"
                  className="rounded-md border border-border bg-surface-subtle px-3.5 py-2.5"
                >
                  <div className="flex flex-wrap items-center justify-between gap-1.5">
                    <span className="text-[13px] font-semibold uppercase tracking-wider text-ink-muted">
                      <Term id="residual_spread">Residual Spread</Term>
                    </span>
                    {response.variance_change && (
                      <span
                        style={
                          response.variance_change.detected
                            ? {
                                color: semanticColors.caution.fg,
                                backgroundColor: semanticColors.caution.bg,
                                borderColor: semanticColors.caution.border,
                              }
                            : {
                                color: semanticColors.neutral.fg,
                                backgroundColor: semanticColors.neutral.bg,
                                borderColor: semanticColors.neutral.border,
                              }
                        }
                        className="rounded-sm border px-1.5 py-0.5 text-[13px] font-semibold"
                      >
                        {response.variance_change.detected ? 'Spread shifted' : 'Spread stable'}
                      </span>
                    )}
                  </div>
                  {response.variance_change ? (
                    <>
                      <div className="mt-1 tabular-nums text-sm font-semibold text-ink">
                        {response.variance_change.ratio != null
                          ? `${response.variance_change.ratio.toFixed(2)}× SD ratio`
                          : 'SD ratio n/a'}
                        {response.variance_change.detected && response.variance_change.date && (
                          <span className="ml-1.5 font-mono text-xs font-normal text-ink-muted">
                            from {response.variance_change.date}
                          </span>
                        )}
                      </div>
                      <div className="mt-0.5 tabular-nums text-[13px] text-ink-secondary">
                        {formatVarianceP(response.variance_change.p_value)} on{' '}
                        <Term id="residuals">STL residuals</Term>
                      </div>
                    </>
                  ) : (
                    <div className="mt-1 text-xs text-ink-secondary">
                      Series too short to test for a change in residual spread.
                    </div>
                  )}
                </div>
              </div>
            )}
          </div>

          <InterpretationCard
            interpretation={response.interpretation}
            sql={response.sql}
            sqlTitle="Stat Lab · Time-Series Intelligence"
            onInspectSql={onInspectSql}
          />

          {/* 4-Panel STL Decomposition */}
          {stlPanels && (
            <div className="min-w-0 overflow-hidden rounded-lg border border-border bg-surface p-4 shadow-card">
              <div className="mb-2 flex flex-wrap items-start justify-between gap-2">
                <div>
                  <div className="flex flex-wrap items-center gap-2">
                    <h4 className="text-xs font-semibold uppercase tracking-wider text-ink-muted">
                      <Term id="stl">Trend &amp; Seasonality Split (STL)</Term> (Observed ·
                      Trend · Seasonal · Residual)
                    </h4>
                    {response.level_shift?.removed_from_stl && (
                      <span
                        data-testid="stl-step-removed-badge"
                        style={{
                          color: semanticColors.adjusted.fg,
                          backgroundColor: semanticColors.adjusted.bg,
                          borderColor: semanticColors.adjusted.border,
                        }}
                        className="inline-flex items-center rounded-sm border px-2 py-0.5 text-[13px] font-medium"
                      >
                        Step removed before STL
                      </span>
                    )}
                  </div>
                  <p className="mt-0.5 text-xs text-ink-muted">
                    {response.level_shift?.removed_from_stl ? (
                      <>
                        The{' '}
                        <span className="tabular-nums font-medium text-ink-secondary">
                          {formatMetricValue(response.level_shift.size, unit, true)}
                        </span>{' '}
                        trend- and weekday-adjusted step on{' '}
                        <span className="font-mono text-ink-secondary">
                          {response.level_shift.date}
                        </span>{' '}
                        was removed before STL smoothing and restored sharply at the break date so
                        the trend does not leak backward.
                      </>
                    ) : (
                      <>
                        Dashed vertical markers show detected{' '}
                        <Term id="cusum">running-sum (CUSUM)</Term> level shifts.
                      </>
                    )}
                  </p>
                </div>
                {loading && (
                  <span className="rounded-sm bg-accent-subtle px-2 py-0.5 text-[13px] font-medium text-accent-ink">
                    Updating…
                  </span>
                )}
              </div>

              <div className="divide-y divide-border/60">
                <ChartFrame
                  data={stlPanels.observed.data}
                  layout={stlPanels.observed.layout}
                  heightPx={165}
                />
                <ChartFrame
                  data={stlPanels.trend.data}
                  layout={stlPanels.trend.layout}
                  heightPx={125}
                />
                <ChartFrame
                  data={stlPanels.seasonal.data}
                  layout={stlPanels.seasonal.layout}
                  heightPx={115}
                />
                <ChartFrame
                  data={stlPanels.resid.data}
                  layout={stlPanels.resid.layout}
                  heightPx={135}
                />
              </div>
            </div>
          )}

          {/* Forecast with 80/95% Bands, Backtest Coverage, and Caveats */}
          {forecastPlot && (
            <div className="min-w-0 overflow-hidden rounded-lg border border-border bg-surface p-4 shadow-card">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <div className="flex flex-wrap items-center gap-2">
                    <h4 className="text-xs font-semibold uppercase tracking-wider text-ink-muted">
                      Short-Term Forecast with{' '}
                      <Term id="forecast_interval">80% &amp; 95% Prediction Intervals</Term>
                    </h4>
                    {response.forecast_fit_from &&
                      response.stl.length > 0 &&
                      response.forecast_fit_from !== response.stl[0].date && (
                        <span
                          data-testid="forecast-fit-from"
                          style={{
                            color: semanticColors.adjusted.fg,
                            backgroundColor: semanticColors.adjusted.bg,
                            borderColor: semanticColors.adjusted.border,
                          }}
                          className="inline-flex items-center rounded-sm border px-2 py-0.5 text-[13px] font-medium"
                        >
                          Post-break fit from {response.forecast_fit_from}
                        </span>
                      )}
                  </div>
                  <p className="mt-0.5 text-xs text-ink-muted">
                    Showing {forecastPlot.historyCount} observed periods followed by{' '}
                    {response.forecast.length}-step <Term id="ets">ETS</Term> forecast
                    {response.forecast_fit_from
                      ? ` (model fitted from ${response.forecast_fit_from})`
                      : ''}
                    .
                  </p>
                </div>

                {lastForecast && (
                  <div className="rounded-md border border-border bg-surface-subtle px-3 py-1.5 text-right text-xs">
                    <div className="text-[13px] text-ink-muted">
                      Horizon end ({lastForecast.date})
                    </div>
                    <div className="tabular-nums font-semibold text-ink">
                      {formatMetricValue(lastForecast.mean, unit)}{' '}
                      <span className="font-normal text-ink-secondary">
                        (95% PI [{formatMetricValue(lastForecast.lo95, unit)},{' '}
                        {formatMetricValue(lastForecast.hi95, unit)}])
                      </span>
                    </div>
                  </div>
                )}
              </div>

              {/* Rolling-origin backtest empirical coverage */}
              {response.backtest && (
                <div
                  data-testid="forecast-backtest"
                  className="mt-3 flex flex-wrap items-center justify-between gap-2 rounded-md border border-border bg-surface-subtle px-3.5 py-2 text-xs"
                >
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="text-[13px] font-semibold uppercase tracking-wider text-ink-muted">
                      <Term id="rolling_origin_backtest">Rolling-origin backtest</Term>
                    </span>
                    <span
                      style={
                        hasBacktestCaveat && response.backtest.coverage_80 < 0.65
                          ? {
                              color: semanticColors.caution.fg,
                              backgroundColor: semanticColors.caution.bg,
                              borderColor: semanticColors.caution.border,
                            }
                          : {
                              color: semanticColors.adjusted.fg,
                              backgroundColor: semanticColors.adjusted.bg,
                              borderColor: semanticColors.adjusted.border,
                            }
                      }
                      className="inline-flex items-center rounded-sm border px-2 py-0.5 tabular-nums font-medium"
                    >
                      80% PI covered {(response.backtest.coverage_80 * 100).toFixed(1)}%
                    </span>
                    <span
                      style={
                        hasBacktestCaveat && response.backtest.coverage_95 < 0.85
                          ? {
                              color: semanticColors.caution.fg,
                              backgroundColor: semanticColors.caution.bg,
                              borderColor: semanticColors.caution.border,
                            }
                          : {
                              color: semanticColors.adjusted.fg,
                              backgroundColor: semanticColors.adjusted.bg,
                              borderColor: semanticColors.adjusted.border,
                            }
                      }
                      className="inline-flex items-center rounded-sm border px-2 py-0.5 tabular-nums font-medium"
                    >
                      95% PI covered {(response.backtest.coverage_95 * 100).toFixed(1)}%
                    </span>
                  </div>
                  <span className="tabular-nums text-[13px] text-ink-muted">
                    {response.backtest.windows} rolling origins ·{' '}
                    {response.backtest.horizon ?? response.forecast.length}-step horizon
                  </span>
                </div>
              )}

              <div className="mt-2">
                <ChartFrame
                  data={forecastPlot.data}
                  layout={forecastPlot.layout}
                  heightPx={280}
                />
              </div>

              {/* Forecast caveats */}
              {response.forecast_caveats && response.forecast_caveats.length > 0 && (
                <div
                  data-testid="forecast-caveats"
                  style={{
                    color: semanticColors.caution.fg,
                    backgroundColor: semanticColors.caution.bg,
                    borderColor: semanticColors.caution.border,
                  }}
                  className="mt-3 rounded-md border px-3.5 py-2.5 text-xs"
                >
                  <div className="font-semibold">▲ Forecast caveats</div>
                  <ul className="mt-1 list-disc space-y-1 pl-4 text-ink-secondary">
                    {response.forecast_caveats.map((caveat) => (
                      <li key={caveat}>{caveat}</li>
                    ))}
                  </ul>
                </div>
              )}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
