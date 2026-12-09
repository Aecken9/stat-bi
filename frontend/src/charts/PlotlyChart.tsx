import { Suspense, lazy, useId, useMemo, useState } from 'react';
import type { PlotParams } from 'react-plotly.js';
import { axisTitle, describeChart, type ChartText } from './chartText';

const LazyPlotlyChartInner = lazy(() => import('./PlotlyChartInner'));

export interface PlotlyChartProps extends Omit<PlotParams, 'layout' | 'config'> {
  layout?: PlotParams['layout'];
  config?: PlotParams['config'];
  heightPx?: number;
  /** Overrides the spoken summary generated from the traces. */
  textAlternative?: string;
  /** Offer the values as a table. Defaults to charts tall enough to carry the extra line. */
  dataTable?: boolean;
}

/** Charts shorter than this are small multiples and panels: summary only, no table toggle. */
const MIN_TABLE_HEIGHT_PX = 200;

function ChartDataTable({ id, text }: { id: string; text: ChartText }) {
  const listed = text.series.filter((s) => s.rows);
  const summarised = text.series.filter((s) => !s.rows);
  return (
    <div
      id={id}
      role="region"
      aria-label="Chart data table"
      tabIndex={0}
      className="mt-1 max-h-56 overflow-auto rounded-md border border-border bg-surface"
    >
      <table className="w-full border-collapse text-left text-[13px] text-ink">
        <caption className="sr-only">{text.summary}</caption>
        <thead className="sticky top-0 bg-surface-subtle text-ink-secondary">
          <tr>
            <th scope="col" className="px-2 py-1 font-semibold">
              Series
            </th>
            <th scope="col" className="px-2 py-1 font-semibold">
              {text.xTitle || 'x'}
            </th>
            <th scope="col" className="px-2 py-1 font-semibold">
              {text.yTitle || 'y'}
            </th>
          </tr>
        </thead>
        <tbody className="tabular-nums">
          {summarised.map((s) => (
            <tr key={`summary-${s.name}`} className="border-t border-border bg-surface-subtle/60">
              <th scope="row" className="px-2 py-1 font-medium">
                {s.name}
              </th>
              <td className="px-2 py-1">{s.xRange ?? ''}</td>
              <td className="px-2 py-1">
                {s.yRange ?? ''} <span className="text-ink-muted">({s.points} points)</span>
              </td>
            </tr>
          ))}
          {listed.flatMap((s) =>
            (s.rows ?? []).map((row, i) => (
              <tr key={`${s.name}-${i}`} className="border-t border-border">
                <th scope="row" className="px-2 py-1 font-medium">
                  {s.name}
                </th>
                <td className="px-2 py-1">{row.x}</td>
                <td className="px-2 py-1">{row.y}</td>
              </tr>
            )),
          )}
        </tbody>
      </table>
    </div>
  );
}

export function PlotlyChart({
  heightPx = 220,
  textAlternative,
  dataTable,
  ...props
}: PlotlyChartProps) {
  const tableId = useId();
  const [tableOpen, setTableOpen] = useState(false);
  // Keyed on the data and the axis titles, not the layout object: layouts are rebuilt on every
  // render, and the titles are all the summary reads from them.
  const xTitle = axisTitle(props.layout?.xaxis);
  const yTitle = axisTitle(props.layout?.yaxis);
  const text = useMemo(
    () => describeChart(props.data, props.layout),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [props.data, xTitle, yTitle],
  );
  const showToggle = (dataTable ?? heightPx >= MIN_TABLE_HEIGHT_PX) && text.series.length > 0;

  return (
    <>
      <div role="img" aria-label={textAlternative ?? text.summary}>
        <Suspense
          fallback={
            <div
              className="flex w-full items-center justify-center rounded bg-surface-muted/50 text-xs text-ink-muted"
              style={{ height: `${heightPx}px` }}
            >
              Loading chart…
            </div>
          }
        >
          <LazyPlotlyChartInner heightPx={heightPx} {...props} />
        </Suspense>
      </div>
      {showToggle && (
        <div className="mt-0.5 text-right">
          <button
            type="button"
            aria-expanded={tableOpen}
            aria-controls={tableOpen ? tableId : undefined}
            onClick={() => setTableOpen((open) => !open)}
            className="rounded-sm px-1.5 py-0.5 text-[13px] font-medium text-accent-ink underline decoration-accent/40 underline-offset-2 hover:bg-accent-subtle focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
          >
            {tableOpen ? 'Hide data table' : 'Show data table'}
          </button>
        </div>
      )}
      {showToggle && tableOpen && <ChartDataTable id={tableId} text={text} />}
    </>
  );
}
