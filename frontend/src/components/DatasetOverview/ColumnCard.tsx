import { useMemo } from 'react';
import type { Data, Layout, Shape } from 'plotly.js';
import type { components } from '../../api/types';
import { createPlotlyLayout, hexToRgba } from '../../charts/layout';
import { PlotlyChart } from '../../charts/PlotlyChart';
import { theme } from '../../theme';
import { CheckCallout } from './CheckCallout';

type NumericCard = components['schemas']['NumericCard'];
type CategoricalCard = components['schemas']['CategoricalCard'];
type DateCard = components['schemas']['DateCard'];
export type OverviewCard = NumericCard | CategoricalCard | DateCard;

type OverviewCheck = components['schemas']['OverviewCheck'];
type StatLabPreset = components['schemas']['StatLabPreset'];

export interface ColumnCardProps {
  card: OverviewCard;
  nRows: number;
  checks: OverviewCheck[];
  isStatistical: boolean;
  onInvestigate?: (preset: StatLabPreset) => void;
}

function isFiniteNum(value: number | null | undefined): value is number {
  return typeof value === 'number' && Number.isFinite(value);
}

function formatNumber(value: number | null | undefined): string {
  if (!isFiniteNum(value)) return 'n/a';
  const abs = Math.abs(value);
  if (abs >= 1000) {
    return new Intl.NumberFormat('en-US', {
      maximumFractionDigits: 1,
    }).format(value);
  }
  if (abs >= 10) return value.toFixed(1);
  if (abs === 0) return '0';
  return value.toFixed(2);
}

function formatBinEdge(value: number): string {
  const abs = Math.abs(value);
  if (abs >= 1_000_000) return `${(value / 1_000_000).toFixed(2)}M`;
  if (abs >= 10_000) return `${(value / 1000).toFixed(1)}k`;
  if (abs >= 1000) return Math.round(value).toLocaleString();
  if (Number.isInteger(value)) return String(value);
  return value.toFixed(1);
}

function roleBadgeLabel(role: OverviewCard['role']): {
  label: string;
  classes: string;
} {
  switch (role) {
    case 'numeric':
      return {
        label: 'Numeric',
        classes: 'border-accent/25 bg-accent-subtle text-accent-ink',
      };
    case 'categorical':
      return {
        label: 'Categorical',
        classes: 'border-signal/25 bg-signal-subtle text-signal',
      };
    case 'date':
    default:
      return {
        label: 'Date',
        classes: 'border-border-strong bg-surface-muted text-ink-secondary',
      };
  }
}

function buildNumericPlot(
  card: NumericCard,
  isStatistical: boolean,
): {
  data: Data[];
  layout: Partial<Layout>;
  hasOverflow: boolean;
} | null {
  const { bin_edges: edges, counts } = card.histogram;
  const countLen = Math.min(counts.length, edges.length - 1);
  if (countLen <= 0) return null;

  const widths: number[] = [];
  for (let i = 0; i < countLen; i += 1) {
    widths.push(Math.max(edges[i + 1] - edges[i], 1e-6));
  }

  const regularWidths = widths
    .slice(0, Math.max(1, countLen - 1))
    .sort((a, b) => a - b);
  const typicalWidth =
    regularWidths[Math.floor(regularWidths.length / 2)] || widths[0];
  const hasOverflow =
    countLen >= 2 && widths[countLen - 1] > typicalWidth * 2.0;

  const mainEnd = hasOverflow ? countLen - 1 : countLen;
  const mainCenters: number[] = [];
  const mainWidths: number[] = [];
  const mainCounts: number[] = [];
  const mainHover: [string, string][] = [];

  for (let i = 0; i < mainEnd; i += 1) {
    const left = edges[i];
    const right = edges[i + 1];
    mainCenters.push((left + right) / 2);
    mainWidths.push(Math.max(right - left, 1e-6));
    mainCounts.push(counts[i]);
    mainHover.push([formatBinEdge(left), formatBinEdge(right)]);
  }

  const traces: Data[] = [
    {
      type: 'bar',
      name: hasOverflow ? 'Main bins' : 'Count',
      x: mainCenters,
      y: mainCounts,
      width: mainWidths,
      marker: {
        color: hexToRgba(theme.colors.accent, 0.25),
        line: { color: theme.colors.accent, width: 1 },
      },
      customdata: mainHover,
      hovertemplate:
        'Range: %{customdata[0]} – %{customdata[1]}<br>Rows: %{y:,}<extra></extra>',
    },
  ];

  if (hasOverflow) {
    const ovStart = edges[countLen - 1];
    const ovEnd = edges[countLen];
    const ovCount = counts[countLen - 1];
    traces.push({
      type: 'bar',
      name: `Tail (≥ ${formatBinEdge(ovStart)})`,
      x: [ovStart + typicalWidth * 0.65],
      y: [ovCount],
      width: [typicalWidth * 1.1],
      marker: {
        color: theme.colors.warningSubtle,
        line: { color: theme.colors.warning, width: 1.5 },
      },
      customdata: [[formatBinEdge(ovStart), formatBinEdge(ovEnd)]],
      hovertemplate:
        '<b>Upper tail bin</b><br>Range: %{customdata[0]} – %{customdata[1]}<br>Rows: %{y:,}<extra></extra>',
    });
  }

  const xMaxVisible = hasOverflow
    ? edges[countLen - 1] + typicalWidth * 1.4
    : edges[countLen];

  const shapes: Partial<Shape>[] = [];
  if (isStatistical) {
    const refLines = [
      {
        value: card.summary.median,
        color: theme.colors.signal,
        dash: 'solid' as const,
      },
      {
        value: card.summary.mean,
        color: theme.colors.critical,
        dash: 'dash' as const,
      },
    ];
    for (const ref of refLines) {
      if (isFiniteNum(ref.value) && ref.value <= xMaxVisible) {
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
  }

  const layout = createPlotlyLayout({
    barmode: 'overlay',
    showlegend: hasOverflow,
    margin: { l: 44, r: 14, t: hasOverflow ? 28 : 12, b: 36 },
    xaxis: { title: { text: card.column } },
    yaxis: { title: { text: 'Rows' }, rangemode: 'tozero' },
    shapes,
  });

  return { data: traces, layout, hasOverflow };
}

function buildCategoricalPlot(
  card: CategoricalCard,
  isStatistical: boolean,
): { data: Data[]; layout: Partial<Layout> } | null {
  if (!card.top || card.top.length === 0) return null;

  // Reverse so the highest-count category sits at the top of the horizontal bar chart.
  const ordered = [...card.top].reverse();
  const labels = ordered.map((item) => item.value);
  const counts = ordered.map((item) => item.count);
  const pcts = ordered.map((item) => item.pct);

  const colors = ordered.map((item) =>
    isStatistical && item.count < 30
      ? theme.colors.warning
      : theme.colors.chartPalette[1],
  );

  const data: Data[] = [
    {
      type: 'bar',
      orientation: 'h',
      x: counts,
      y: labels,
      marker: { color: colors },
      customdata: pcts,
      text: ordered.map((item) => `${item.pct.toFixed(1)}%`),
      textposition: 'outside',
      cliponaxis: false,
      hovertemplate:
        '<b>%{y}</b><br>Rows: %{x:,}<br>Share: %{customdata:.1f}%<extra></extra>',
    },
  ];

  const layout = createPlotlyLayout({
    showlegend: false,
    margin: { l: 110, r: 44, t: 10, b: 34 },
    xaxis: { title: { text: 'Row count' }, rangemode: 'tozero' },
    yaxis: { type: 'category', automargin: true },
  });

  return { data, layout };
}

function buildDatePlot(
  card: DateCard,
): { data: Data[]; layout: Partial<Layout> } | null {
  if (!card.series || card.series.length === 0) return null;

  const periods = card.series.map((pt) => pt.period);
  const counts = card.series.map((pt) => pt.count);

  const data: Data[] = [
    {
      type: 'scatter',
      mode: 'lines+markers',
      name: 'Rows',
      x: periods,
      y: counts,
      line: { color: theme.colors.accent, width: 2.25 },
      marker: { size: 5, color: theme.colors.accent },
      fill: 'tozeroy',
      fillcolor: hexToRgba(theme.colors.accent, 0.12),
      hovertemplate: '<b>%{x}</b><br>Rows: %{y:,}<extra></extra>',
    },
  ];

  const layout = createPlotlyLayout({
    showlegend: false,
    margin: { l: 46, r: 14, t: 12, b: 36 },
    xaxis: { title: { text: `${card.column} (${card.granularity})` } },
    yaxis: { title: { text: 'Rows' }, rangemode: 'tozero' },
  });

  return { data, layout };
}

export function ColumnCard({
  card,
  nRows,
  checks,
  isStatistical,
  onInvestigate,
}: ColumnCardProps) {
  const roleMeta = roleBadgeLabel(card.role);

  const numericPlot = useMemo(() => {
    if (card.role !== 'numeric') return null;
    return buildNumericPlot(card, isStatistical);
  }, [card, isStatistical]);

  const categoricalPlot = useMemo(() => {
    if (card.role !== 'categorical') return null;
    return buildCategoricalPlot(card, isStatistical);
  }, [card, isStatistical]);

  const datePlot = useMemo(() => {
    if (card.role !== 'date') return null;
    return buildDatePlot(card);
  }, [card]);

  const catHeightPx =
    card.role === 'categorical'
      ? Math.max(190, Math.min(300, card.top.length * 26 + 56))
      : 220;

  return (
    <article
      data-testid={`overview-card-${card.column}`}
      className="flex min-w-0 flex-col justify-between rounded-lg border border-border bg-surface p-5 shadow-card"
    >
      <div className="space-y-3">
        {/* Card Header */}
        <div className="flex flex-wrap items-start justify-between gap-2">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <h3 className="truncate font-mono text-sm font-semibold text-ink">
                {card.column}
              </h3>
              <span
                className={`rounded-sm border px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wide ${roleMeta.classes}`}
              >
                {roleMeta.label}
              </span>
            </div>

            {card.role === 'numeric' && (
              <p className="mt-1 tabular-nums text-xs text-ink-muted">
                n = {card.summary.n.toLocaleString()}
                {card.summary.n_missing > 0 && nRows > 0
                  ? ` · ${card.summary.n_missing.toLocaleString()} missing (${((card.summary.n_missing / nRows) * 100).toFixed(1)}%)`
                  : ' · 0 missing'}
              </p>
            )}

            {card.role === 'categorical' && (
              <p className="mt-1 tabular-nums text-xs text-ink-muted">
                {card.n_unique.toLocaleString()} unique values · showing top{' '}
                {card.top.length}
              </p>
            )}

            {card.role === 'date' && (
              <p className="mt-1 tabular-nums text-xs text-ink-muted">
                {card.min ?? 'n/a'} → {card.max ?? 'n/a'} · {card.granularity}{' '}
                granularity ({card.series.length} periods)
              </p>
            )}
          </div>

          {isStatistical && checks.length > 0 && (
            <span className="tabular-nums rounded-full bg-accent-subtle px-2 py-0.5 text-[11px] font-semibold text-accent-ink">
              {checks.length} {checks.length === 1 ? 'check' : 'checks'}
            </span>
          )}
        </div>

        {/* Numeric summary grid */}
        {card.role === 'numeric' && (
          <div className="grid grid-cols-3 gap-2 rounded-md border border-border bg-surface-subtle p-2.5 text-xs sm:grid-cols-6">
            <div>
              <div className="text-[10px] uppercase text-ink-muted">Mean</div>
              <div className="tabular-nums font-semibold text-ink">
                {formatNumber(card.summary.mean)}
              </div>
            </div>
            <div>
              <div className="text-[10px] uppercase text-ink-muted">Median</div>
              <div className="tabular-nums font-semibold text-signal">
                {formatNumber(card.summary.median)}
              </div>
            </div>
            <div>
              <div className="text-[10px] uppercase text-ink-muted">SD</div>
              <div className="tabular-nums font-medium text-ink-secondary">
                {formatNumber(card.summary.sd)}
              </div>
            </div>
            <div>
              <div className="text-[10px] uppercase text-ink-muted">Min</div>
              <div className="tabular-nums font-medium text-ink-secondary">
                {formatNumber(card.summary.min)}
              </div>
            </div>
            <div>
              <div className="text-[10px] uppercase text-ink-muted">Max</div>
              <div className="tabular-nums font-medium text-ink-secondary">
                {formatNumber(card.summary.max)}
              </div>
            </div>
            <div>
              <div className="text-[10px] uppercase text-ink-muted">Skew</div>
              <div
                className={`tabular-nums font-semibold ${
                  isStatistical &&
                  isFiniteNum(card.summary.skew) &&
                  Math.abs(card.summary.skew) > 1
                    ? 'text-warning'
                    : 'text-ink-secondary'
                }`}
              >
                {formatNumber(card.summary.skew)}
              </div>
            </div>
          </div>
        )}

        {/* Statistical Lens mean/median legend on numeric cards */}
        {card.role === 'numeric' && isStatistical && numericPlot && (
          <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-[11px]">
            <span className="inline-flex items-center gap-1.5 tabular-nums font-medium text-signal">
              <span
                aria-hidden="true"
                className="inline-block h-0.5 w-3.5 bg-signal"
              />
              Median {formatNumber(card.summary.median)}
            </span>
            <span className="inline-flex items-center gap-1.5 tabular-nums font-medium text-critical">
              <span
                aria-hidden="true"
                className="inline-block w-3.5 border-t-2 border-dashed border-critical"
              />
              Mean {formatNumber(card.summary.mean)}
            </span>
            {numericPlot.hasOverflow && (
              <span className="text-warning">
                Amber bar = upper tail bucket
              </span>
            )}
          </div>
        )}

        {/* Chart body */}
        <div className="min-w-0 overflow-hidden">
          {card.role === 'numeric' &&
            (numericPlot ? (
              <PlotlyChart
                data={numericPlot.data}
                layout={numericPlot.layout}
                heightPx={220}
              />
            ) : (
              <div className="flex h-[180px] items-center justify-center rounded-md border border-dashed border-border text-xs text-ink-muted">
                No non-null values to plot.
              </div>
            ))}

          {card.role === 'categorical' &&
            (categoricalPlot ? (
              <PlotlyChart
                data={categoricalPlot.data}
                layout={categoricalPlot.layout}
                heightPx={catHeightPx}
              />
            ) : (
              <div className="flex h-[180px] items-center justify-center rounded-md border border-dashed border-border text-xs text-ink-muted">
                No categorical values available.
              </div>
            ))}

          {card.role === 'date' &&
            (datePlot ? (
              <PlotlyChart
                data={datePlot.data}
                layout={datePlot.layout}
                heightPx={220}
              />
            ) : (
              <div className="flex h-[180px] items-center justify-center rounded-md border border-dashed border-border text-xs text-ink-muted">
                No date series available.
              </div>
            ))}
        </div>
      </div>

      {/* Statistical Lens checks for this column */}
      {isStatistical && checks.length > 0 && (
        <div className="mt-4 space-y-2 border-t border-border pt-3">
          {checks.map((check) => (
            <CheckCallout
              key={`${check.kind}-${check.column}`}
              check={check}
              onInvestigate={onInvestigate}
            />
          ))}
        </div>
      )}
    </article>
  );
}
