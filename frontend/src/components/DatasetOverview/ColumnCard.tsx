import { useEffect, useMemo, useRef, useState } from 'react';
import type { Data, Layout, Shape } from 'plotly.js';
import type { components } from '../../api/types';
import { createPlotlyLayout, hexToRgba } from '../../charts/layout';
import { PlotlyChart } from '../../charts/PlotlyChart';
import { theme } from '../../theme';
import { Term } from '../explain';
import { CheckCallout } from './CheckCallout';
import { hasSmallValues, SMALL_N, SMALL_N_MAX_UNIQUE } from './smallValues';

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
  /** Draw the chart before it nears the viewport. */
  eagerCharts: boolean;
}

function isFiniteNum(value: number | null | undefined): value is number {
  return typeof value === 'number' && Number.isFinite(value);
}

/** Plain column values: no unit is known for an uploaded column. */
function formatNumber(value: number | null | undefined): string {
  if (!isFiniteNum(value)) return 'n/a';
  const abs = Math.abs(value);
  if (abs >= 1e12 || (abs > 0 && abs < 1e-4)) return value.toExponential(2);
  return new Intl.NumberFormat(
    'en-US',
    abs < 1 ? { maximumSignificantDigits: 3 } : { maximumFractionDigits: 2 },
  ).format(value);
}

/** A reference value past the start of the tail bar has no honest place on the axis. */
function offScale(value: number | null | undefined, tailFrom: number | null): string {
  return tailFrom !== null && isFiniteNum(value) && value > tailFrom ? ' (off scale)' : '';
}

const MAX_TICK_CHARS = 24;

function truncateLabel(label: string): string {
  return label.length > MAX_TICK_CHARS
    ? `${label.slice(0, MAX_TICK_CHARS - 1)}…`
    : label;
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
  /** Lower edge of the bucket drawn narrower than its range, if any. */
  tailFrom: number | null;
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
    mainHover.push([formatNumber(left), formatNumber(right)]);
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
      name: `Tail (≥ ${formatNumber(ovStart)})`,
      x: [ovStart + typicalWidth * 0.65],
      y: [ovCount],
      width: [typicalWidth * 1.1],
      marker: {
        color: theme.colors.warningSubtle,
        line: { color: theme.colors.warning, width: 1.5 },
      },
      customdata: [[formatNumber(ovStart), formatNumber(ovEnd)]],
      hovertemplate:
        '<b>Upper tail bin</b><br>Range: %{customdata[0]} – %{customdata[1]}<br>Rows: %{y:,}<extra></extra>',
    });
  }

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
      const xMaxToScale = hasOverflow ? edges[countLen - 1] : edges[countLen];
      if (isFiniteNum(ref.value) && ref.value <= xMaxToScale) {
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
    showlegend: false,
    margin: { l: 44, r: 14, t: 12, b: 36 },
    xaxis: { title: { text: card.column } },
    yaxis: { title: { text: 'Rows' }, rangemode: 'tozero' },
    shapes,
  });

  return { data: traces, layout, tailFrom: hasOverflow ? edges[countLen - 1] : null };
}

function buildCategoricalPlot(
  card: CategoricalCard,
  isStatistical: boolean,
): { data: Data[]; layout: Partial<Layout> } | null {
  if (!card.top || card.top.length === 0) return null;

  // Reverse so the highest-count category sits at the top of the horizontal bar chart.
  const ordered = [...card.top].reverse();
  // Bars are placed by index: two long values may truncate to the same tick text.
  const positions = ordered.map((_, idx) => idx);
  const flagSmall = isStatistical && card.n_unique <= SMALL_N_MAX_UNIQUE;
  const isSmall = (count: number) => flagSmall && count < SMALL_N;

  const data: Data[] = [
    {
      type: 'bar',
      orientation: 'h',
      x: ordered.map((item) => item.count),
      y: positions,
      marker: {
        color: ordered.map((item) =>
          isSmall(item.count) ? theme.colors.warning : theme.colors.chartPalette[1],
        ),
      },
      customdata: ordered.map((item) => [item.value, item.pct]),
      text: ordered.map(
        (item) =>
          `${item.pct.toFixed(1)}%${isSmall(item.count) ? ` · n=${item.count}` : ''}`,
      ),
      textposition: 'outside',
      cliponaxis: false,
      hovertemplate:
        '<b>%{customdata[0]}</b><br>Rows: %{x:,}<br>Share: %{customdata[1]:.1f}%<extra></extra>',
    },
  ];

  const maxCount = Math.max(...ordered.map((item) => item.count));
  const layout = createPlotlyLayout({
    showlegend: false,
    margin: { l: 110, r: 16, t: 10, b: 34 },
    // Headroom keeps the outside labels inside the plot.
    xaxis: { title: { text: 'Row count' }, range: [0, maxCount * 1.3] },
    yaxis: {
      tickmode: 'array',
      zeroline: false,
      tickvals: positions,
      ticktext: ordered.map((item) => truncateLabel(item.value)),
      automargin: true,
      showgrid: false,
    },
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

/**
 * Unless `eager`, mounts its chart only once it nears the viewport: a wide CSV has
 * hundreds of cards, a typical one few enough to draw at once.
 */
function LazyChart({
  data,
  layout,
  heightPx,
  eager,
}: {
  data: Data[];
  layout: Partial<Layout>;
  heightPx: number;
  eager: boolean;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const [visible, setVisible] = useState(
    () => eager || typeof IntersectionObserver === 'undefined',
  );

  useEffect(() => {
    const el = ref.current;
    if (!el || visible) return;
    const observer = new IntersectionObserver(
      (entries) => {
        if (entries.some((entry) => entry.isIntersecting)) setVisible(true);
      },
      { rootMargin: '400px' },
    );
    observer.observe(el);
    return () => observer.disconnect();
  }, [visible]);

  return (
    <div ref={ref} style={{ minHeight: `${heightPx}px` }}>
      {visible && <PlotlyChart data={data} layout={layout} heightPx={heightPx} />}
    </div>
  );
}

export function ColumnCard({
  card,
  nRows,
  checks,
  isStatistical,
  onInvestigate,
  eagerCharts,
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
                {card.n_unique.toLocaleString()}{' '}
                {card.n_unique === 1 ? 'unique value' : 'unique values'}
                {card.n_unique > card.top.length ? ` · showing top ${card.top.length}` : ''}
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
          <div className="grid grid-cols-3 gap-2 rounded-md border border-border bg-surface-subtle p-2.5 text-xs xl:grid-cols-6">
            <div>
              <div className="text-[10px] uppercase text-ink-muted">
                <Term id="median_vs_mean">Mean</Term>
              </div>
              <div className="tabular-nums font-semibold text-ink">
                {formatNumber(card.summary.mean)}
              </div>
            </div>
            <div>
              <div className="text-[10px] uppercase text-ink-muted">
                <Term id="median_vs_mean">Median</Term>
              </div>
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
              <div className="text-[10px] uppercase text-ink-muted">
                <Term id="skewness">Skew</Term>
              </div>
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

        {/* Chart key: reference lines in the Statistical Lens, tail bucket in both */}
        {card.role === 'numeric' &&
          numericPlot &&
          (isStatistical || numericPlot.tailFrom !== null) && (
            <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-[11px]">
              {isStatistical && (
                <>
                  <span className="inline-flex items-center gap-1.5 tabular-nums font-medium text-signal">
                    <span aria-hidden="true" className="inline-block h-0.5 w-3.5 bg-signal" />
                    Median {formatNumber(card.summary.median)}
                    {offScale(card.summary.median, numericPlot.tailFrom)}
                  </span>
                  <span className="inline-flex items-center gap-1.5 tabular-nums font-medium text-critical">
                    <span
                      aria-hidden="true"
                      className="inline-block w-3.5 border-t-2 border-dashed border-critical"
                    />
                    Mean {formatNumber(card.summary.mean)}
                    {offScale(card.summary.mean, numericPlot.tailFrom)}
                  </span>
                </>
              )}
              {numericPlot.tailFrom !== null && (
                <span className="tabular-nums text-warning">
                  Amber bar = all values from {formatNumber(numericPlot.tailFrom)} up
                  (not to scale)
                </span>
              )}
            </div>
          )}

        {isStatistical && hasSmallValues(card) && (
          <p className="text-[11px] text-warning">Amber bar = fewer than {SMALL_N} rows</p>
        )}

        {/* Chart body */}
        <div className="min-w-0 overflow-hidden">
          {card.role === 'numeric' &&
            (numericPlot ? (
              <LazyChart
                eager={eagerCharts}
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
              <LazyChart
                eager={eagerCharts}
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
              <LazyChart
                eager={eagerCharts}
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
