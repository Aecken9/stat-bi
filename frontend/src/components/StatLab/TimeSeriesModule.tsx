import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import type { Data, Layout, Shape } from 'plotly.js';
import { post } from '../../api/client';
import { useDashboardStore } from '../../state/lens';
import { hexToRgbChannels, theme } from '../../theme';
import { ConceptButton, Term } from '../explain';
import { ChartFrame } from './ChartFrame';
import {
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

const DEFAULT_DEVICES = ['desktop', 'mobile', 'tablet'];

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
  filterOptions,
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
  const [freq, setFreq] = useState<'D' | 'W'>('D');
  const [horizonInput, setHorizonInput] = useState<string>('30');

  const [response, setResponse] = useState<TimeseriesResponse | null>(null);
  const [runMetric, setRunMetric] = useState<string>(metric);
  const [loading, setLoading] = useState<boolean>(false);
  const [error, setError] = useState<ModuleErrorState | null>(null);

  const abortRef = useRef<AbortController | null>(null);

  const supportsDeviceFilter = options.filters.includes('devices');

  const deviceOptions = useMemo(
    () =>
      filterOptions?.devices.length ? filterOptions.devices : DEFAULT_DEVICES,
    [filterOptions],
  );

  const activeDevices = filters.devices ?? [];
  const deviceSelectValue =
    activeDevices.length === 0
      ? '__all__'
      : activeDevices.length === 1
        ? activeDevices[0]
        : '__multi__';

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

  const handleDeviceChange = (value: string) => {
    if (value === '__multi__') return;
    if (value === '__all__') {
      setFilterValues('devices', []);
    } else {
      setFilterValues('devices', [value]);
    }
  };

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
    executeRun({
      filters,
      metric,
      freq,
      horizon: parsedHorizon,
    });
  };

  const unit =
    !isNovaCart(dataset) && runMetric === 'rows'
      ? 'count'
      : metricUnit(dataset, runMetric);
  const unitLabel = isNovaCart(dataset) ? unitText(unit) : '';
  const valueAxisTitle = isNovaCart(dataset)
    ? unitLabel
    : timeseriesLabel(dataset, runMetric, options.distribution.metrics);

  const stlPanels = useMemo(() => {
    if (!response || response.stl.length === 0) return null;
    const dates = response.stl.map((pt) => pt.date);
    const xRange: [string, string] = [dates[0], dates[dates.length - 1]];

    const cpShapes: Partial<Shape>[] = response.changepoints.map((cp) => ({
      type: 'line',
      x0: cp.date,
      x1: cp.date,
      y0: 0,
      y1: 1,
      yref: 'paper',
      line: { color: theme.colors.critical, width: 1.75, dash: 'dash' },
    }));

    const labelRows = changepointLabelRows(
      response.changepoints.map((cp) => cp.date),
      xRange,
    );
    const cpAnnotations: NonNullable<Layout['annotations']> =
      response.changepoints.map((cp, i) => ({
        x: cp.date,
        y: 1.04 - labelRows[i].row * 0.2,
        xanchor: labelRows[i].anchor,
        yref: 'paper',
        text: `${cp.date} (${formatMetricValue(cp.magnitude, unit, true)})`,
        showarrow: false,
        font: { size: 10, color: theme.colors.critical },
        bgcolor: theme.colors.criticalSubtle,
        bordercolor: theme.colors.critical,
        borderwidth: 1,
        borderpad: 2,
      }));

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
            line: { color: theme.colors.accent, width: 2 },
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
            line: { color: theme.colors.chartPalette[1], width: 1.4 },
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
            marker: { color: theme.colors.chartPalette[4] },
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
  }, [response, unit, unitLabel]);

  const forecastPlot = useMemo(() => {
    if (!response || response.forecast.length === 0) return null;
    const recentHistory = response.stl.slice(-60);
    const fc = response.forecast;
    const fcDates = fc.map((pt) => pt.date);

    const band95Fill = rgbToRgba(theme.colors.accent, 0.11);
    const band80Fill = rgbToRgba(theme.colors.accent, 0.22);

    const traces: Data[] = [
      {
        type: 'scatter',
        mode: 'lines',
        name: 'Recent Observed',
        x: recentHistory.map((pt) => pt.date),
        y: recentHistory.map((pt) => pt.observed),
        line: { color: theme.colors.textSecondary, width: 1.75 },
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
        line: { color: theme.colors.accent, width: 2.25 },
        customdata: fc.map((pt) => [pt.lo80, pt.hi80, pt.lo95, pt.hi95]),
        hovertemplate:
          `<b>%{x}</b><br>Mean: %{y:.2f} ${unitLabel}<br>80% PI: [%{customdata[0]:.1f}, %{customdata[1]:.1f}]<br>95% PI: [%{customdata[2]:.1f}, %{customdata[3]:.1f}]<extra></extra>`,
      },
    ];

    const boundaryDate = fcDates[0];
    const layout: Partial<Layout> = {
      margin: { l: 58, r: 18, t: 28, b: 44 },
      xaxis: { title: { text: 'Date' } },
      yaxis: { title: { text: valueAxisTitle } },
      shapes: [
        {
          type: 'line',
          x0: boundaryDate,
          x1: boundaryDate,
          y0: 0,
          y1: 1,
          yref: 'paper',
          line: { color: theme.colors.borderStrong, width: 1.5, dash: 'dot' },
        },
      ],
      annotations: [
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
      ],
    };

    return { data: traces, layout };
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
                    className="text-[11px] font-semibold uppercase tracking-wider text-ink-muted"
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

              <div className="w-[140px]">
                <div className="flex items-center gap-1.5">
                  <label
                    htmlFor="timeseries-freq"
                    className="text-[11px] font-semibold uppercase tracking-wider text-ink-muted"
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

              <div className="w-[145px]">
                <div className="flex items-center gap-1.5">
                  <label
                    htmlFor="timeseries-horizon"
                    className="text-[11px] font-semibold uppercase tracking-wider text-ink-muted"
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
                  <p id="timeseries-horizon-error" className="mt-1 text-[11px] text-critical">
                    Enter a whole number, 1–365.
                  </p>
                )}
              </div>

              {supportsDeviceFilter && (
                <div className="w-[175px]">
                  <div className="flex items-center gap-1.5">
                    <label
                      htmlFor="timeseries-device"
                      className="text-[11px] font-semibold uppercase tracking-wider text-ink-muted"
                    >
                      Device Filter
                    </label>
                    <ConceptButton
                      id="input_ts_device"
                      label="Explain Device Filter"
                    />
                  </div>
                  <select
                    id="timeseries-device"
                    data-testid="timeseries-device"
                    value={deviceSelectValue}
                    onChange={(e) => handleDeviceChange(e.target.value)}
                    className="mt-1.5 w-full rounded-md border border-border bg-surface-subtle px-3 py-2 text-xs font-medium text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                  >
                    <option value="__all__">All devices</option>
                    {deviceSelectValue === '__multi__' && (
                      <option value="__multi__">
                        Global ({activeDevices.join(', ')})
                      </option>
                    )}
                    {deviceOptions.map((dev) => (
                      <option key={dev} value={dev}>
                        {dev}
                      </option>
                    ))}
                  </select>
                </div>
              )}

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
              <p className="mt-2.5 text-[11px] text-ink-muted">
                Device selection syncs directly with the global filter bar. Use{' '}
                <span className="font-mono text-ink-secondary">mobile</span> with{' '}
                <span className="font-mono text-ink-secondary">
                  checkout_latency_ms
                </span>{' '}
                to isolate the mobile latency changepoint.
              </p>
            )}
          </>
        )}
      </form>

      {error && <ModuleErrorBanner error={error} onRetry={handleSubmit} />}

      {loading && !response && (
        <div className="rounded-lg border border-border bg-surface p-8 text-center text-xs text-ink-muted shadow-card">
          Running STL decomposition, CUSUM changepoint permutation test, and ETS forecast…
        </div>
      )}

      {hasValidVocabulary && !loading && !error && !response && (
        <div className="rounded-lg border border-dashed border-border-strong bg-surface-subtle p-8 text-center">
          <p className="text-sm font-medium text-ink">
            Select a metric, frequency, and horizon, then click Analyze Series
          </p>
          <p className="mt-1 text-xs text-ink-muted">
            Separates trend and weekly seasonality so structural level shifts stand out clearly.
          </p>
        </div>
      )}

      {response && (
        <div className="space-y-4">
          {/* Changepoint Summary Strip */}
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-border bg-surface px-5 py-3.5 shadow-card">
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-xs font-semibold uppercase tracking-wider text-ink-muted">
                Detected <Term id="changepoint">Changepoints</Term>
              </span>
              {response.changepoints.length === 0 ? (
                <span className="inline-flex items-center gap-1 rounded-sm border border-border-strong bg-noise-subtle px-2 py-0.5 text-xs font-medium text-noise">
                  <span aria-hidden="true">○</span>
                  None detected
                </span>
              ) : (
                response.changepoints.map((cp) => (
                  <span
                    key={cp.date}
                    className="inline-flex items-center gap-1.5 rounded-sm border border-critical/30 bg-critical-subtle px-2.5 py-1 tabular-nums text-xs font-medium text-critical"
                  >
                    <span aria-hidden="true">●</span>
                    <span className="font-mono font-semibold">{cp.date}</span>
                    <span>
                      {formatMetricValue(cp.magnitude, unit, true)}
                    </span>
                    <span className="text-critical/80">
                      (p = {formatPValue(cp.p_value)})
                    </span>
                  </span>
                ))
              )}
            </div>

            <div className="tabular-nums text-xs text-ink-muted">
              {response.stl.length} periods observed · {response.forecast.length} forecast
            </div>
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
              <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h4 className="text-xs font-semibold uppercase tracking-wider text-ink-muted">
                    <Term id="stl">Trend &amp; Seasonality Split (STL)</Term> (Observed ·
                    Trend · Seasonal · Residual)
                  </h4>
                  <p className="mt-0.5 text-xs text-ink-muted">
                    Dashed vertical markers indicate statistically confirmed{' '}
                    <Term id="cusum">running-sum (CUSUM)</Term> level shifts.
                  </p>
                </div>
                {loading && (
                  <span className="rounded-sm bg-accent-subtle px-2 py-0.5 text-[11px] font-medium text-accent-ink">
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

          {/* Forecast with 80/95% Bands */}
          {forecastPlot && (
            <div className="min-w-0 overflow-hidden rounded-lg border border-border bg-surface p-4 shadow-card">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <h4 className="text-xs font-semibold uppercase tracking-wider text-ink-muted">
                    Short-Term Forecast with{' '}
                    <Term id="forecast_interval">80% &amp; 95% Prediction Intervals</Term>
                  </h4>
                  <p className="mt-0.5 text-xs text-ink-muted">
                    Trailing {Math.min(60, response.stl.length)} observed periods followed by{' '}
                    {response.forecast.length}-step <Term id="ets">ETS</Term> forecast.
                  </p>
                </div>

                {lastForecast && (
                  <div className="rounded-md border border-border bg-surface-subtle px-3 py-1.5 text-right text-xs">
                    <div className="text-[11px] text-ink-muted">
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

              <div className="mt-2">
                <ChartFrame
                  data={forecastPlot.data}
                  layout={forecastPlot.layout}
                  heightPx={280}
                />
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
