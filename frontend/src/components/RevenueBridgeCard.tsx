import { useEffect, useMemo, useState } from 'react';
import type { Data, Layout } from 'plotly.js';
import { isUsingMocks } from '../api/client';
import type { components } from '../api/types';
import { PlotlyChart } from '../charts/PlotlyChart';
import { useDashboardStore } from '../state/lens';
import { usePanel, type PanelState } from '../state/usePanel';
import { semanticColors, theme } from '../theme';
import { EvidenceBadge, Term, VerdictPill } from './explain';
import { EmptyPanel, ErrorPanel } from './PanelMessage';
import {
  fmtCount,
  fmtFull,
  fmtPct,
  fmtUsd,
  verdictDetail,
  verdictDirection,
} from './RevenueBridgeFormat';

type ChartResponse = components['schemas']['ChartResponse'];
type SqlTraceEntry = components['schemas']['SqlTraceEntry'];
type BridgeData = components['schemas']['RevenueBridgeData'];
type BridgeStep = components['schemas']['RevenueBridgeStep'];
type BridgeOverlay = components['schemas']['RevenueBridgeOverlay'];
type StepInterval = components['schemas']['RevenueBridgeStepInterval'];
type Target = BridgeData['target'];

export interface RevenueBridgeCardProps {
  onInspectSql: (title: string, traces: SqlTraceEntry[]) => void;
  onRetry?: () => void;
}

const CHART_HEIGHT_PX = 280;

function isBridgeData(data: ChartResponse['data']): data is BridgeData {
  return typeof data === 'object' && data !== null && 'steps' in data && 'target' in data;
}

function isBridgeOverlay(overlay: ChartResponse['lens_overlay']): overlay is BridgeOverlay {
  return (
    typeof overlay === 'object' &&
    overlay !== null &&
    'steps' in overlay &&
    'resamples' in overlay
  );
}

/** A factor in its own unit: days, sessions per day, conversion %, AOV, margin %. */
function fmtFactor(step: BridgeStep, value: number): string {
  if (step.unit === 'pct') return `${value.toFixed(2)}%`;
  if (step.unit === 'usd') return fmtUsd(value);
  return step.id === 'calendar_days' ? `${value.toFixed(0)}` : fmtCount(value);
}

/** "Nov 2026 vs Oct 2026" -> ["Oct 2026", "Nov 2026"]. */
function windowMonths(window: string | null | undefined): [string, string] {
  const parts = (window ?? '').replace(/ · .*$/, '').split(' vs ');
  return parts.length === 2 ? [parts[1], parts[0]] : ['Previous', 'Latest'];
}

/** One plain sentence: the change and how the factors account for it (descriptive). */
function bridgeSummary(data: BridgeData, months: [string, string]): string | null {
  if (data.total_usd == null || data.total_pct == null) return null;
  const noun = data.target === 'net_profit' ? 'Net profit' : 'Revenue';
  const verb = data.total_usd < 0 ? 'fell' : data.total_usd > 0 ? 'rose' : 'held at';
  const ranked = [...data.steps].sort((a, b) => Math.abs(b.effect_usd) - Math.abs(a.effect_usd));
  const parts = ranked.map(
    (step) => `${step.label.toLowerCase()} ${fmtUsd(step.effect_usd, true)}`,
  );
  const list =
    parts.length > 1 ? `${parts.slice(0, -1).join(', ')} and ${parts[parts.length - 1]}` : parts[0];
  return (
    `${noun} ${verb} ${fmtUsd(Math.abs(data.total_usd))} (${fmtPct(data.total_pct)}) from ` +
    `${months[0]} to ${months[1]}. Of that change, ${list}.`
  );
}

/** Axis ticks in the card's money format ("−$5k", minus first), at a 1-2-2.5-5 step. */
function moneyTicks(points: number[]): { tickvals: number[]; ticktext: string[] } {
  const lo = Math.min(0, ...points);
  const hi = Math.max(0, ...points);
  const raw = (hi - lo) / 4 || 1;
  const magnitude = 10 ** Math.floor(Math.log10(raw));
  const step = ([1, 2, 2.5, 5, 10].find((m) => m * magnitude >= raw) ?? 10) * magnitude;
  const tickvals: number[] = [];
  for (let v = Math.floor(lo / step) * step; v <= hi + step / 2; v += step) {
    tickvals.push(Math.abs(v) < step / 1e6 ? 0 : v);
  }
  const label = (v: number) => {
    const abs = Math.abs(v);
    const body = abs >= 1e3 ? `${Number((abs / 1e3).toFixed(1))}k` : `${Number(abs.toFixed(0))}`;
    return `${v < 0 ? '−' : ''}$${body}`;
  };
  return { tickvals, ticktext: tickvals.map(label) };
}

function buildWaterfall(
  data: BridgeData,
  overlay: BridgeOverlay | null,
  months: [string, string],
): { traces: Data[]; layout: Partial<Layout> } {
  // Bars start from the previous month (y = 0), so every bar is anchored at the baseline.
  const labels = [...data.steps.map((s) => s.label), 'Net change'];
  const values = [...data.steps.map((s) => s.effect_usd), data.total_usd ?? 0];
  const text = [
    ...data.steps.map((s) => fmtUsd(s.effect_usd, true)),
    fmtUsd(data.total_usd ?? 0, true),
  ];
  const hover = [
    ...data.steps.map(
      (s) =>
        `${s.label}: ${fmtFactor(s, s.previous)} → ${fmtFactor(s, s.current)} ` +
        `(${fmtPct(s.effect_pct)})<br>Share of the change: ${fmtUsd(s.effect_usd, true)}`,
    ),
    `${months[0]} ${fmtUsd(data.previous_total ?? 0)} → ${months[1]} ` +
      `${fmtUsd(data.current_total ?? 0)} (${fmtPct(data.total_pct ?? 0)})`,
  ];
  const waterfall = {
    type: 'waterfall',
    orientation: 'v',
    x: labels,
    y: values,
    measure: [...data.steps.map(() => 'relative'), 'total'],
    text,
    // Inside the bar (outside when it is too short), so the interval whiskers stay clear.
    textposition: 'auto',
    insidetextanchor: 'middle',
    insidetextfont: { size: 11, color: theme.colors.surface },
    outsidetextfont: { size: 11, color: theme.colors.textSecondary },
    hovertext: hover,
    hoverinfo: 'text',
    cliponaxis: false,
    connector: { line: { color: theme.colors.borderStrong, width: 1, dash: 'dot' } },
    increasing: { marker: { color: semanticColors.up.fg } },
    decreasing: { marker: { color: semanticColors.down.fg } },
    totals: { marker: { color: semanticColors.raw.fg } },
    showlegend: false,
  } as unknown as Data;

  const traces: Data[] = [waterfall];
  // Every height the chart draws: running totals, the net change and the whisker ends.
  const extent: number[] = [data.total_usd ?? 0];
  data.steps.reduce((sum, step) => {
    extent.push(sum + step.effect_usd);
    return sum + step.effect_usd;
  }, 0);
  if (overlay) {
    // Each step's interval sits on the end of its bar: where the running total would land.
    const byId = new Map<string, StepInterval>(overlay.steps.map((s) => [s.id, s]));
    let running = 0;
    const x: number[] = [];
    const y: number[] = [];
    const plus: number[] = [];
    const minus: number[] = [];
    const tips: string[] = [];
    data.steps.forEach((step, index) => {
      running += step.effect_usd;
      const interval = byId.get(step.id);
      if (!interval || interval.ci_low_usd == null || interval.ci_high_usd == null) return;
      x.push(index + 0.24); // inside the bar's right half, clear of its centred label
      y.push(running);
      extent.push(
        running - step.effect_usd + interval.ci_low_usd,
        running - step.effect_usd + interval.ci_high_usd,
      );
      plus.push(interval.ci_high_usd - step.effect_usd);
      minus.push(step.effect_usd - interval.ci_low_usd);
      tips.push(
        `${step.label}: ${Math.round(overlay.ci_level * 100)}% CI ` +
          `[${fmtUsd(interval.ci_low_usd, true)}, ${fmtUsd(interval.ci_high_usd, true)}]`,
      );
    });
    traces.push({
      type: 'scatter',
      mode: 'markers',
      x,
      y,
      xaxis: 'x2',
      marker: { size: 1, color: theme.colors.textPrimary, opacity: 0 },
      error_y: {
        type: 'data',
        symmetric: false,
        array: plus,
        arrayminus: minus,
        color: theme.colors.textSecondary,
        thickness: 1.25,
        width: 8,
      },
      hovertext: tips,
      hoverinfo: 'text',
      showlegend: false,
    });
  }

  const layout: Partial<Layout> = {
    margin: { l: 56, r: 16, t: 24, b: 40, pad: 4 },
    showlegend: false,
    xaxis: { type: 'category', automargin: true },
    // A hidden numeric axis over the same slots (category i sits at i) for the whiskers.
    xaxis2: {
      overlaying: 'x',
      range: [-0.5, data.steps.length + 0.5],
      visible: false,
      fixedrange: true,
    },
    yaxis: {
      title: { text: `Change from ${months[0]} ($)` },
      ...moneyTicks(extent),
      tickmode: 'array',
      zeroline: true,
      zerolinecolor: theme.colors.textMuted,
    },
    hovermode: 'closest',
  };
  return { traces, layout };
}

function useBridge(target: Target, attempt: number): PanelState<ChartResponse> {
  const lens = useDashboardStore((s) => s.lens);
  const filters = useDashboardStore((s) => s.returnFilters ?? s.filters);
  const comparisonMode = useDashboardStore((s) => s.comparisonMode);
  const comparisonWindow = useDashboardStore((s) => s.comparisonWindow);
  const mocks = isUsingMocks();
  const options = {
    target,
    ...(comparisonMode ? { comparison_mode: comparisonMode } : {}),
    ...(comparisonMode === 'custom' && comparisonWindow
      ? { comparison_window: comparisonWindow }
      : {}),
  };
  const live = usePanel<ChartResponse>({
    enabled: !mocks,
    path: '/api/dashboard/chart/revenue_bridge',
    body: JSON.stringify({ filters, lens, options }),
    attempt,
  });
  // The mock fixture list (API.md) has no bridge entry yet: mock mode reads the Wave 5 example.
  const [mock, setMock] = useState<ChartResponse | null>(null);
  useEffect(() => {
    if (!mocks) return;
    let cancelled = false;
    void import('../mocks/w5/dashboard-chart-revenue_bridge.json').then((mod) => {
      if (!cancelled) setMock(mod.default as unknown as ChartResponse);
    });
    return () => {
      cancelled = true;
    };
  }, [mocks]);
  if (!mocks) return live;
  return { data: mock, loading: mock === null, error: null, notice: null };
}

/** The revenue bridge (API.md Wave 5 pin 3): why revenue moved between the KPI months. */
export function RevenueBridgeCard({ onInspectSql, onRetry }: RevenueBridgeCardProps) {
  const lens = useDashboardStore((s) => s.lens);
  const isStatistical = lens === 'statistical';
  const [target, setTarget] = useState<Target>('revenue');
  const [attempt, setAttempt] = useState(0);
  const slot = useBridge(target, attempt);
  const response = slot.data;
  const data = response && isBridgeData(response.data) ? response.data : null;
  const overlay =
    isStatistical && response && isBridgeOverlay(response.lens_overlay)
      ? response.lens_overlay
      : null;
  const verdict = isStatistical ? (response?.verdict ?? null) : null;
  const months = windowMonths(response?.comparison_window);
  const plot = useMemo(
    () => (data && data.steps.length ? buildWaterfall(data, overlay, months) : null),
    // months is derived from the response, which `data` already tracks.
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [data, overlay],
  );
  const intervals = new Map<string, StepInterval>((overlay?.steps ?? []).map((s) => [s.id, s]));
  // Mock mode has one example (the revenue bridge), so it offers no net profit toggle.
  const canSwitchTarget = !isUsingMocks();
  const title = target === 'net_profit' ? 'Net profit bridge' : 'Revenue bridge';
  const sql = response?.sql ?? [];
  const summary = data ? bridgeSummary(data, months) : null;
  const retry = () => {
    setAttempt((n) => n + 1);
    onRetry?.();
  };

  return (
    <article
      data-chart-card="revenue_bridge"
      aria-busy={slot.loading}
      className={`flex flex-col rounded-lg border bg-surface p-card shadow-card ${
        isStatistical ? 'border-accent/25' : 'border-border'
      }`}
    >
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="text-sm font-semibold text-ink">{title}</h3>
            {response?.comparison_window && (
              <span
                data-testid="bridge-window"
                className="tabular-nums rounded-sm bg-surface-muted px-2 py-0.5 text-[11px] font-medium text-ink-secondary"
              >
                {response.comparison_window}
              </span>
            )}
            {verdict && (
              <VerdictPill
                state={verdict.state}
                direction={verdictDirection(verdict)}
                detail={`${target === 'net_profit' ? 'Net profit' : 'Revenue'} per day: ${verdictDetail(verdict, true)}`}
              />
            )}
            {isStatistical && response?.evidence_level && (
              <EvidenceBadge
                level={response.evidence_level}
                detail="Months are compared before and after; nothing was randomized."
              />
            )}
            {slot.loading && response && (
              <span className="rounded-sm bg-accent-subtle px-2 py-0.5 text-[11px] font-medium text-accent-ink">
                Updating…
              </span>
            )}
          </div>
          <p className="mt-0.5 text-xs text-ink-muted">
            Why {target === 'net_profit' ? 'net profit' : 'revenue'} moved: calendar days ×
            traffic per day × conversion × average order value
            {target === 'net_profit' ? ' × net margin %' : ''}
          </p>
        </div>
        <div className="flex shrink-0 items-center gap-2">
          {canSwitchTarget && (
            <div
              role="group"
              aria-label="Bridge target"
              className="inline-flex rounded-sm border border-border bg-surface-muted p-0.5 text-[11px]"
            >
              {(['revenue', 'net_profit'] as const).map((value) => (
                <button
                  key={value}
                  type="button"
                  data-testid={`bridge-target-${value}`}
                  aria-pressed={target === value}
                  onClick={() => setTarget(value)}
                  className={`rounded-sm px-2 py-0.5 font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent ${
                    target === value
                      ? 'bg-surface text-ink shadow-card'
                      : 'text-ink-secondary hover:text-ink'
                  }`}
                >
                  {value === 'revenue' ? 'Revenue' : 'Net profit'}
                </button>
              ))}
            </div>
          )}
          <button
            type="button"
            disabled={slot.loading || sql.length === 0}
            onClick={() => onInspectSql(title, sql)}
            className="inline-flex items-center gap-1 rounded-sm border border-border bg-surface-subtle px-2.5 py-1 text-xs font-medium text-ink-secondary transition-colors hover:border-border-strong hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:cursor-not-allowed disabled:opacity-50"
          >
            View SQL
          </button>
        </div>
      </div>

      <div className="mt-3">
        {slot.error ? (
          <ErrorPanel
            title={`Unable to load the ${title.toLowerCase()}`}
            message={slot.error}
            heightPx={CHART_HEIGHT_PX}
            onRetry={retry}
          />
        ) : slot.notice ? (
          <EmptyPanel notice={slot.notice} heightPx={CHART_HEIGHT_PX} />
        ) : !data || !plot ? (
          <div
            style={{ height: `${CHART_HEIGHT_PX}px` }}
            className="flex animate-pulse items-center justify-center rounded-md bg-surface-muted/60 text-xs text-ink-muted"
          >
            Loading the bridge…
          </div>
        ) : (
          <div
            className={`grid grid-cols-1 gap-4 transition-opacity xl:grid-cols-[3fr_2fr] ${
              slot.loading ? 'opacity-60' : 'opacity-100'
            }`}
          >
            <div className="min-w-0">
              <PlotlyChart
                key={overlay ? 'bridge-stat' : 'bridge-trad'}
                data={plot.traces}
                layout={plot.layout}
                heightPx={CHART_HEIGHT_PX}
              />
            </div>
            <div className="min-w-0 space-y-2">
              {summary && (
                <p data-testid="bridge-summary" className="text-xs leading-relaxed text-ink">
                  {summary}
                </p>
              )}
              <table className="w-full tabular-nums text-[11px]" data-testid="bridge-table">
                <thead>
                  <tr className="border-b border-border text-left text-ink-muted">
                    <th scope="col" className="py-1 pr-2 font-medium">
                      Factor
                    </th>
                    <th scope="col" className="py-1 pr-2 text-right font-medium">
                      {months[0]} → {months[1]}
                    </th>
                    <th scope="col" className="py-1 text-right font-medium">
                      Share of change
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {data.steps.map((step) => {
                    const interval = intervals.get(step.id);
                    return (
                      <tr
                        key={step.id}
                        data-bridge-step={step.id}
                        className="border-b border-border/60 align-top"
                      >
                        <th scope="row" className="py-1 pr-2 text-left font-medium text-ink-secondary">
                          {step.label}
                        </th>
                        <td className="py-1 pr-2 text-right text-ink-secondary">
                          {fmtFactor(step, step.previous)} → {fmtFactor(step, step.current)}
                        </td>
                        <td className="py-1 text-right text-ink">
                          {fmtUsd(step.effect_usd, true)}{' '}
                          <span className="text-ink-muted">({fmtPct(step.effect_pct)})</span>
                          {overlay && (
                            <div className="text-[10px] text-ink-muted">
                              {interval?.ci_low_usd != null && interval.ci_high_usd != null
                                ? `[${fmtUsd(interval.ci_low_usd, true)}, ${fmtUsd(interval.ci_high_usd, true)}]`
                                : 'exact'}
                            </div>
                          )}
                        </td>
                      </tr>
                    );
                  })}
                  <tr className="font-medium">
                    <th scope="row" className="py-1 pr-2 text-left text-ink">
                      Total
                    </th>
                    <td className="py-1 pr-2 text-right text-ink-secondary">
                      {fmtUsd(data.previous_total ?? 0)} → {fmtUsd(data.current_total ?? 0)}
                    </td>
                    <td className="py-1 text-right text-ink">
                      {fmtUsd(data.total_usd ?? 0, true)}{' '}
                      <span className="text-ink-muted">({fmtPct(data.total_pct ?? 0)})</span>
                    </td>
                  </tr>
                </tbody>
              </table>
              {overlay && (
                <p className="text-[11px] leading-snug text-ink-muted">
                  Brackets: <Term id="confidence_interval">
                    {Math.round(overlay.ci_level * 100)}% intervals
                  </Term> from{' '}
                  <Term id="bootstrap">resampling days</Term> ({overlay.resamples.toLocaleString()}{' '}
                  resamples). Calendar days are exact.
                </p>
              )}
              <p className="text-[11px] leading-snug text-ink-muted">
                The factors multiply to {target === 'net_profit' ? 'net profit' : 'revenue'}, and
                their shares add up to the total change.
                {data.segment_note ? ` The bridge ${data.segment_note}.` : ''}
              </p>
              {overlay && (
                <details className="text-[11px] text-ink-muted" data-testid="bridge-details">
                  <summary className="cursor-pointer select-none font-medium text-ink-secondary hover:text-ink">
                    Statistical details
                  </summary>
                  <p className="mt-1 leading-snug">
                    Shares: each factor&apos;s log change times the logarithmic mean of the two
                    totals (LMDI), so they add up exactly. {overlay.method}
                  </p>
                  <ul className="mt-1 space-y-0.5 tabular-nums">
                    <li>Total log change {fmtFull(data.total_log_change)}</li>
                    {data.steps.map((step) => (
                      <li key={step.id}>
                        {step.label}: log change {fmtFull(step.log_change)}, effect{' '}
                        {fmtFull(step.effect_usd)} USD
                      </li>
                    ))}
                  </ul>
                </details>
              )}
            </div>
          </div>
        )}
      </div>
    </article>
  );
}
