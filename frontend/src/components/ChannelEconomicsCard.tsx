import { useMemo, useState } from 'react';
import type { Data, Layout, PlotMouseEvent } from 'plotly.js';
import type { components } from '../api/types';
import { PlotlyChart } from '../charts/PlotlyChart';
import { hexToRgba } from '../charts/layout';
import { useDashboardStore } from '../state/lens';
import type { Coverage } from '../state/coverage';
import { usePanel } from '../state/usePanel';
import { semanticColors, theme } from '../theme';
import { EvidenceBadge, Term, VerdictPill } from './explain';
import { EmptyPanel, ErrorPanel } from './PanelMessage';
import {
  fmtFull,
  fmtP,
  fmtUsd,
  verdictDetail,
  verdictDirection,
} from './RevenueBridgeFormat';

type ChannelEconomicsRequest = components['schemas']['ChannelEconomicsRequest'];
type ChannelEconomicsResponse = components['schemas']['ChannelEconomicsResponse'];
type ChannelEconomicsRow = components['schemas']['ChannelEconomicsRow'];
type SqlTraceEntry = components['schemas']['SqlTraceEntry'];

type EconomicsLevel = 'channel' | 'campaign';
type EconomicsMetricKey =
  | 'net_contribution_per_session'
  | 'roas'
  | 'cost_per_order'
  | 'margin_per_session';

export interface ChannelEconomicsCardProps {
  /** `ok` (default), or why the date range cannot answer this view (a calm empty state). */
  coverage?: Coverage;
  onInspectSql: (title: string, traces: SqlTraceEntry[]) => void;
  onRetry?: () => void;
}

const CHART_HEIGHT_CHANNEL = 240;
const CHART_HEIGHT_CAMPAIGN = 340;

const METRIC_OPTIONS: {
  id: EconomicsMetricKey;
  label: string;
  axisTitle: string;
  needsSpend: boolean;
  format: (v: number) => string;
}[] = [
  {
    id: 'net_contribution_per_session',
    label: 'Net contrib / session',
    axisTitle: 'Net contribution per session ($)',
    needsSpend: true,
    format: (v) => fmtUsd(v),
  },
  {
    id: 'roas',
    label: 'ROAS',
    axisTitle: 'Return on ad spend (×)',
    needsSpend: true,
    format: (v) => `${v.toFixed(2)}×`,
  },
  {
    id: 'cost_per_order',
    label: 'Cost / order',
    axisTitle: 'Cost per order ($)',
    needsSpend: true,
    format: (v) => fmtUsd(v),
  },
  {
    id: 'margin_per_session',
    label: 'Margin / session',
    axisTitle: 'Gross margin per session ($)',
    needsSpend: false,
    format: (v) => fmtUsd(v),
  },
];

function rowMetricValue(row: ChannelEconomicsRow, metric: EconomicsMetricKey): number | null {
  switch (metric) {
    case 'net_contribution_per_session':
      return row.net_contribution_per_session;
    case 'roas':
      return row.roas;
    case 'cost_per_order':
      return row.cost_per_order;
    case 'margin_per_session':
      return row.margin_per_session;
  }
}

function rowMetricCi(
  row: ChannelEconomicsRow,
  metric: EconomicsMetricKey,
): [number, number] | null {
  if (!row.ci) return null;
  switch (metric) {
    case 'net_contribution_per_session':
      return row.ci.net_contribution_per_session_ci ?? null;
    case 'roas':
      return row.ci.roas_ci ?? null;
    case 'cost_per_order':
      return row.ci.cost_per_order_ci ?? null;
    case 'margin_per_session':
      return row.ci.margin_per_session_ci ?? null;
  }
}

function fmtRoas(value: number): string {
  const abs = Math.abs(value);
  const digits = abs >= 100 ? 0 : abs >= 10 ? 1 : 2;
  return `${value.toFixed(digits)}×`;
}

function fmtOptUsd(value: number | null | undefined): string {
  return value == null ? 'n/a' : fmtUsd(value);
}

function fmtOptRoas(value: number | null | undefined): string {
  return value == null ? 'n/a' : fmtRoas(value);
}

function buildEconomicsChart(
  rows: ChannelEconomicsRow[],
  metric: EconomicsMetricKey,
  isStatistical: boolean,
  activeChannels: string[],
): { traces: Data[]; layout: Partial<Layout>; orderedRows: ChannelEconomicsRow[] } {
  const cfg = METRIC_OPTIONS.find((m) => m.id === metric) ?? METRIC_OPTIONS[0];
  const validRows = rows.filter((r) => rowMetricValue(r, metric) !== null);
  const ordered = [...validRows].sort((a, b) => {
    const va = rowMetricValue(a, metric) ?? 0;
    const vb = rowMetricValue(b, metric) ?? 0;
    return metric === 'cost_per_order' ? va - vb : vb - va;
  });

  const names = ordered.map((r) => r.name);
  const vals = ordered.map((r) => rowMetricValue(r, metric) ?? 0);
  const colors = ordered.map((r) => {
    const ch = r.channel ?? r.name;
    const isSelected = activeChannels.length === 0 || activeChannels.includes(ch);
    const base = r.small_cell
      ? theme.colors.neutral
      : metric === 'net_contribution_per_session' && (r.net_contribution_per_session ?? 0) < 0
        ? semanticColors.down.fg
        : isStatistical
          ? theme.colors.adjusted
          : theme.colors.chartPalette[0];
    return isSelected ? base : hexToRgba(base, 0.3);
  });

  const customdata = ordered.map((r) => {
    const ci = isStatistical ? rowMetricCi(r, metric) : null;
    const ciStr = ci ? `${cfg.format(ci[0])} to ${cfg.format(ci[1])}` : r.small_cell ? 'small cell (n < 30 or orders < 5)' : 'n/a';
    return [
      r.channel ?? r.name,
      r.sessions.toLocaleString(),
      r.orders.toLocaleString(),
      r.spend == null ? 'hidden' : `$${Math.round(r.spend).toLocaleString()}`,
      ciStr,
    ];
  });

  if (isStatistical) {
    const plus: number[] = [];
    const minus: number[] = [];
    for (const r of ordered) {
      const v = rowMetricValue(r, metric) ?? 0;
      const ci = rowMetricCi(r, metric);
      plus.push(ci ? Math.max(0, ci[1] - v) : 0);
      minus.push(ci ? Math.max(0, v - ci[0]) : 0);
    }
    const traces: Data[] = [
      {
        type: 'bar',
        orientation: 'h',
        name: cfg.label,
        y: names,
        x: vals,
        customdata,
        marker: { color: colors },
        error_x: {
          type: 'data',
          symmetric: false,
          array: plus,
          arrayminus: minus,
          color: theme.colors.textSecondary,
          thickness: 1.4,
          width: 4,
        },
        hovertemplate:
          `<b>%{y}</b> (%{customdata[0]})<br>${cfg.label}: %{x:.2f}<br>95% bootstrap CI: %{customdata[4]}<br>Sessions: %{customdata[1]} · Orders: %{customdata[2]} · Spend: %{customdata[3]}<extra></extra>`,
      },
    ];
    const layout: Partial<Layout> = {
      xaxis: {
        title: { text: cfg.axisTitle },
        tickprefix: metric === 'roas' ? undefined : '$',
        ticksuffix: metric === 'roas' ? '×' : undefined,
        showgrid: true,
        griddash: 'dot',
        zeroline: true,
        zerolinecolor: theme.colors.borderStrong,
      },
      yaxis: {
        autorange: 'reversed',
        showgrid: false,
        automargin: true,
      },
      margin: { l: 118, r: 22, t: 10, b: 40, pad: 4 },
      showlegend: false,
    };
    return { traces, layout, orderedRows: ordered };
  }

  const traces: Data[] = [
    {
      type: 'bar',
      orientation: 'h',
      name: cfg.label,
      y: names,
      x: vals,
      customdata,
      text: vals.map((v) => cfg.format(v)),
      textposition: 'outside',
      cliponaxis: false,
      marker: { color: colors },
      hovertemplate:
        `<b>%{y}</b> (%{customdata[0]})<br>${cfg.label}: %{x:.2f}<br>Sessions: %{customdata[1]} · Orders: %{customdata[2]} · Spend: %{customdata[3]}<extra></extra>`,
    },
  ];
  const layout: Partial<Layout> = {
    xaxis: {
      title: { text: cfg.axisTitle },
      tickprefix: metric === 'roas' ? undefined : '$',
      ticksuffix: metric === 'roas' ? '×' : undefined,
      showgrid: true,
      griddash: 'dot',
      zeroline: true,
      zerolinecolor: theme.colors.borderStrong,
    },
    yaxis: {
      autorange: 'reversed',
      showgrid: false,
      automargin: true,
    },
    margin: { l: 118, r: 44, t: 10, b: 40, pad: 4 },
    showlegend: false,
  };
  return { traces, layout, orderedRows: ordered };
}

export function ChannelEconomicsCard({
  coverage = 'ok',
  onInspectSql,
  onRetry,
}: ChannelEconomicsCardProps) {
  const lens = useDashboardStore((s) => s.lens);
  const filters = useDashboardStore((s) => s.returnFilters ?? s.filters);
  const comparisonMode = useDashboardStore((s) => s.comparisonMode);
  const comparisonWindow = useDashboardStore((s) => s.comparisonWindow);
  const toggleChartFilter = useDashboardStore((s) => s.toggleChartFilter);
  const isStatistical = lens === 'statistical';

  const [level, setLevel] = useState<EconomicsLevel>('channel');
  const [metric, setMetric] = useState<EconomicsMetricKey>('net_contribution_per_session');
  const [attempt, setAttempt] = useState(0);

  const requestBody: ChannelEconomicsRequest = useMemo(
    () => ({
      filters,
      lens,
      level,
      ...(comparisonMode ? { comparison_mode: comparisonMode } : {}),
      ...(comparisonMode === 'custom' && comparisonWindow
        ? { comparison_window: comparisonWindow }
        : {}),
    }),
    [filters, lens, level, comparisonMode, comparisonWindow],
  );

  const slot = usePanel<ChannelEconomicsResponse>({
    enabled: true,
    path: '/api/dashboard/channel-economics',
    body: JSON.stringify(requestBody),
    coverage,
    attempt,
  });

  const data = slot.data;
  const rows = useMemo(() => data?.rows ?? [], [data]);
  const spendHidden = Boolean(
    data && data.overall.spend === null,
  );
  const effectiveMetric: EconomicsMetricKey =
    spendHidden && metric !== 'margin_per_session' ? 'margin_per_session' : metric;

  const activeChannels = useMemo(() => filters.channels ?? [], [filters.channels]);
  const plot = useMemo(
    () =>
      rows.length > 0
        ? buildEconomicsChart(rows, effectiveMetric, isStatistical, activeChannels)
        : null,
    [rows, effectiveMetric, isStatistical, activeChannels],
  );

  const chartHeightPx =
    level === 'campaign' ? CHART_HEIGHT_CAMPAIGN : CHART_HEIGHT_CHANNEL;
  const sql = data?.sql ?? [];
  const verdict = isStatistical ? (data?.verdict ?? null) : null;

  const handleBarClick = (event: Readonly<PlotMouseEvent>) => {
    const pt = event.points?.[0];
    if (!pt) return;
    const cd = pt.customdata as unknown;
    const channel = Array.isArray(cd) && typeof cd[0] === 'string' ? cd[0] : null;
    if (channel) {
      toggleChartFilter('channels', channel);
    }
  };

  const retry = () => {
    setAttempt((n) => n + 1);
    onRetry?.();
  };

  return (
    <article
      data-chart-card="channel_economics"
      data-testid="channel-economics-card"
      aria-busy={slot.loading}
      className={`flex flex-col rounded-lg border bg-surface p-card shadow-card transition-colors ${
        isStatistical ? 'border-accent/25' : 'border-border'
      }`}
    >
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="text-sm font-semibold text-ink">Channel Economics</h3>
            {data?.overall.cost_per_order != null && data.overall.roas != null && (
              <span
                data-testid="economics-paid-summary"
                className="tabular-nums rounded-sm bg-surface-muted px-2 py-0.5 text-[13px] font-medium text-ink-secondary"
              >
                Paid CPO {fmtUsd(data.overall.cost_per_order)} · ROAS{' '}
                {fmtRoas(data.overall.roas)}
              </span>
            )}
            {slot.loading && data && (
              <span className="rounded-sm bg-accent-subtle px-2 py-0.5 text-[13px] font-medium text-accent-ink">
                Updating…
              </span>
            )}
          </div>
          <p className="mt-0.5 text-[13px] text-ink-muted">
            Cost per order, ROAS, and net contribution per session — click any bar or row to filter
          </p>
          {data && (
            <div className="mt-1.5 flex flex-wrap items-center gap-2 text-[13px] text-ink-muted">
              {data.comparison_window && (
                <span
                  data-testid="economics-window"
                  className="tabular-nums rounded-sm bg-surface-muted px-2 py-0.5 font-medium text-ink-secondary"
                >
                  {data.comparison_window}
                </span>
              )}
              {verdict && (
                <VerdictPill
                  state={verdict.state}
                  direction={verdictDirection(verdict)}
                  detail={`Unit economics: ${verdictDetail(verdict, false)}`}
                />
              )}
              {verdict && verdict.threshold != null && (
                <span
                  data-testid="economics-verdict-threshold"
                  className="tabular-nums rounded-sm bg-surface-muted px-2 py-0.5 font-medium text-ink-secondary"
                >
                  No-change band ±{fmtUsd(verdict.threshold)} per session (5% of the previous
                  period)
                </span>
              )}
              {isStatistical && (
                <EvidenceBadge
                  level={data.evidence_level}
                  detail="Session-level channel economics; ad spend is attributed by date and channel."
                />
              )}
            </div>
          )}
        </div>

        <div className="flex shrink-0 flex-wrap items-center gap-2">
          <div
            role="group"
            aria-label="Economics granularity"
            className="inline-flex rounded-sm border border-border bg-surface-muted p-0.5 text-[13px]"
          >
            {(['channel', 'campaign'] as const).map((lvl) => (
              <button
                key={lvl}
                type="button"
                data-testid={`economics-level-${lvl}`}
                aria-pressed={level === lvl}
                onClick={() => setLevel(lvl)}
                className={`rounded-sm px-2 py-0.5 font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent ${
                  level === lvl
                    ? 'bg-surface text-ink shadow-card'
                    : 'text-ink-secondary hover:text-ink'
                }`}
              >
                {lvl === 'channel' ? 'Channels' : 'Campaigns'}
              </button>
            ))}
          </div>

          <button
            type="button"
            disabled={slot.loading || sql.length === 0}
            onClick={() => onInspectSql('Channel Economics', sql)}
            className="inline-flex items-center gap-1 rounded-sm border border-border bg-surface-subtle px-2.5 py-1 text-[13px] font-medium text-ink-secondary transition-colors hover:border-border-strong hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:cursor-not-allowed disabled:opacity-50"
          >
            View SQL
          </button>
        </div>
      </div>

      {/* Metric selector pills */}
      <div className="mt-3 flex flex-wrap items-center gap-1.5" role="group" aria-label="Economics metric">
        {METRIC_OPTIONS.map((opt) => {
          const disabled = spendHidden && opt.needsSpend;
          const active = effectiveMetric === opt.id;
          return (
            <button
              key={opt.id}
              type="button"
              data-testid={`economics-metric-${opt.id}`}
              disabled={disabled}
              aria-pressed={active}
              onClick={() => setMetric(opt.id)}
              className={`rounded-sm border px-2 py-0.5 text-[13px] font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:cursor-not-allowed disabled:opacity-45 ${
                active
                  ? 'border-accent/40 bg-accent-subtle text-accent-ink'
                  : 'border-border bg-surface text-ink-secondary hover:border-border-strong hover:text-ink'
              }`}
            >
              {opt.label}
            </button>
          );
        })}
      </div>

      {data?.spend_note && (
        <div
          data-testid="economics-spend-note"
          className={`mt-2.5 rounded-md border px-3 py-2 text-[13px] leading-snug ${
            spendHidden
              ? 'border-warning/35 bg-warning-subtle text-warning'
              : 'border-border bg-surface-subtle text-ink-secondary'
          }`}
        >
          {data.spend_note}
        </div>
      )}

      <div className="mt-3 flex-1">
        {slot.error ? (
          <ErrorPanel
            title="Unable to load Channel Economics"
            message={slot.error}
            heightPx={chartHeightPx}
            onRetry={retry}
          />
        ) : slot.notice ? (
          <EmptyPanel notice={slot.notice} heightPx={chartHeightPx} />
        ) : !data || !plot ? (
          <div
            style={{ height: `${chartHeightPx}px` }}
            className="flex animate-pulse items-center justify-center rounded-md bg-surface-muted/60 text-[13px] text-ink-muted"
          >
            Loading channel economics…
          </div>
        ) : (
          <div className={`space-y-3 transition-opacity ${slot.loading ? 'opacity-60' : 'opacity-100'}`}>
            {plot.orderedRows.length > 0 ? (
              <PlotlyChart
                key={`econ-${level}-${effectiveMetric}-${isStatistical ? 'stat' : 'trad'}`}
                data={plot.traces}
                layout={plot.layout}
                heightPx={chartHeightPx}
                onClick={handleBarClick}
              />
            ) : (
              <div className="rounded-md border border-dashed border-border bg-surface-subtle p-4 text-center text-[13px] text-ink-muted">
                No paid rows match this metric under the active filters.
              </div>
            )}

            {/* Compact interactive table with click-to-filter */}
            <div className="overflow-x-auto">
              <table
                data-testid="economics-table"
                className="w-full tabular-nums text-[13px]"
              >
                <thead>
                  <tr className="border-b border-border text-left text-ink-muted">
                    <th scope="col" className="py-1.5 pr-2 font-medium">
                      {level === 'channel' ? 'Channel' : 'Campaign'}
                    </th>
                    <th scope="col" className="py-1.5 px-2 text-right font-medium">
                      Spend
                    </th>
                    <th scope="col" className="py-1.5 px-2 text-right font-medium">
                      CPO
                    </th>
                    <th scope="col" className="py-1.5 px-2 text-right font-medium">
                      ROAS
                    </th>
                    <th scope="col" className="py-1.5 px-2 text-right font-medium">
                      Margin / sess
                    </th>
                    <th scope="col" className="py-1.5 pl-2 text-right font-medium">
                      Net / sess
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {rows.slice(0, level === 'campaign' ? 10 : rows.length).map((row) => {
                    const targetChannel = row.channel ?? row.name;
                    const isSelected = activeChannels.includes(targetChannel);
                    const ci = isStatistical ? row.ci : null;
                    return (
                      <tr
                        key={row.campaign_id ?? row.name}
                        data-testid={`economics-row-${row.name}`}
                        onClick={() => toggleChartFilter('channels', targetChannel)}
                        className={`cursor-pointer border-b border-border/60 transition-colors hover:bg-surface-muted/70 ${
                          isSelected ? 'bg-accent-subtle/50 font-medium' : ''
                        } ${row.small_cell ? 'opacity-65' : ''}`}
                      >
                        <th scope="row" className="py-1.5 pr-2 text-left font-medium text-ink">
                          <div className="flex items-center gap-1.5">
                            <span className="truncate">{row.name}</span>
                            {row.small_cell && (
                              <span
                                title="Fewer than 30 sessions or 5 orders; bootstrap CI suppressed"
                                className="rounded-sm border border-border bg-surface-muted px-1 py-0.5 text-[13px] font-medium text-ink-muted"
                              >
                                Small cell
                              </span>
                            )}
                          </div>
                          {level === 'campaign' && row.channel && (
                            <div className="text-[13px] font-normal text-ink-muted">
                              {row.channel} · {row.sessions.toLocaleString()} sess
                            </div>
                          )}
                        </th>
                        <td className="py-1.5 px-2 text-right text-ink-secondary">
                          {row.spend == null ? '—' : `$${Math.round(row.spend).toLocaleString()}`}
                        </td>
                        <td className="py-1.5 px-2 text-right text-ink">
                          <div>{fmtOptUsd(row.cost_per_order)}</div>
                          {ci?.cost_per_order_ci && (
                            <div className="text-[13px] text-ink-muted">
                              [{fmtUsd(ci.cost_per_order_ci[0])}, {fmtUsd(ci.cost_per_order_ci[1])}]
                            </div>
                          )}
                        </td>
                        <td className="py-1.5 px-2 text-right text-ink">
                          <div>{fmtOptRoas(row.roas)}</div>
                          {ci?.roas_ci && (
                            <div className="text-[13px] text-ink-muted">
                              [{ci.roas_ci[0].toFixed(1)}×, {ci.roas_ci[1].toFixed(1)}×]
                            </div>
                          )}
                        </td>
                        <td className="py-1.5 px-2 text-right text-ink-secondary">
                          <div>{fmtOptUsd(row.margin_per_session)}</div>
                          {ci?.margin_per_session_ci && (
                            <div className="text-[13px] text-ink-muted">
                              [{fmtUsd(ci.margin_per_session_ci[0])},{' '}
                              {fmtUsd(ci.margin_per_session_ci[1])}]
                            </div>
                          )}
                        </td>
                        <td className="py-1.5 pl-2 text-right font-medium text-ink">
                          <div>{fmtOptUsd(row.net_contribution_per_session)}</div>
                          {ci?.net_contribution_per_session_ci && (
                            <div className="text-[13px] font-normal text-ink-muted">
                              [{fmtUsd(ci.net_contribution_per_session_ci[0])},{' '}
                              {fmtUsd(ci.net_contribution_per_session_ci[1])}]
                            </div>
                          )}
                        </td>
                      </tr>
                    );
                  })}
                  <tr className="border-t border-border font-semibold text-ink">
                    <th scope="row" className="py-1.5 pr-2 text-left">
                      Overall{data.overall.paid_only_ratios ? ' (paid CPO/ROAS)' : ''}
                    </th>
                    <td className="py-1.5 px-2 text-right">
                      {data.overall.spend == null
                        ? '—'
                        : `$${Math.round(data.overall.spend).toLocaleString()}`}
                    </td>
                    <td className="py-1.5 px-2 text-right">
                      {fmtOptUsd(data.overall.cost_per_order)}
                    </td>
                    <td className="py-1.5 px-2 text-right">
                      {fmtOptRoas(data.overall.roas)}
                    </td>
                    <td className="py-1.5 px-2 text-right">
                      {fmtOptUsd(data.overall.margin_per_session)}
                    </td>
                    <td className="py-1.5 pl-2 text-right">
                      {fmtOptUsd(data.overall.net_contribution_per_session)}
                    </td>
                  </tr>
                </tbody>
              </table>
            </div>

            {isStatistical && (
              <details className="text-[13px] text-ink-muted" data-testid="economics-details">
                <summary className="cursor-pointer select-none font-medium text-ink-secondary hover:text-ink">
                  Statistical details
                </summary>
                <p className="mt-1 leading-snug">
                  95% <Term id="bootstrap">bootstrap</Term> intervals resample sessions within each{' '}
                  {level} (1,000 resamples, seed 20261203). Cells with fewer than 30 sessions or 5
                  orders are flagged and do not report intervals.
                  {verdict && (
                    <>
                      {' '}
                      Period verdict: {fmtFull(verdict.estimate)} USD ({fmtP(verdict.p_value)}),{' '}
                      {verdict.method}.
                    </>
                  )}
                </p>
              </details>
            )}
          </div>
        )}
      </div>
    </article>
  );
}
