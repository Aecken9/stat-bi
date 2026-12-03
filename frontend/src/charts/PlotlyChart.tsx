import { Suspense, lazy } from 'react';
import type { PlotParams } from 'react-plotly.js';

const LazyPlotlyChartInner = lazy(() => import('./PlotlyChartInner'));

export interface PlotlyChartProps extends Omit<PlotParams, 'layout' | 'config'> {
  layout?: PlotParams['layout'];
  config?: PlotParams['config'];
  heightPx?: number;
}

export function PlotlyChart({ heightPx = 220, ...props }: PlotlyChartProps) {
  return (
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
  );
}
