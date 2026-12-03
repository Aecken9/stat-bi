import type { ComponentType } from 'react';
import createPlotlyComponent from 'react-plotly.js/factory';
import Plotly from 'plotly.js-dist-min';
import type { PlotParams } from 'react-plotly.js';
import { createPlotlyLayout, defaultPlotlyConfig } from './layout';

// Normalize ESM/CJS interop when Vite bundles plotly.js-dist-min.
const plotlyRuntime =
  (Plotly as unknown as { default?: typeof Plotly }).default ?? Plotly;
const Plot: ComponentType<PlotParams> = createPlotlyComponent(plotlyRuntime);

export interface PlotlyChartProps extends Omit<PlotParams, 'layout' | 'config'> {
  layout?: PlotParams['layout'];
  config?: PlotParams['config'];
  heightPx?: number;
}

export function PlotlyChart({
  data,
  layout,
  config,
  heightPx = 220,
  className = '',
  style,
  ...rest
}: PlotlyChartProps) {
  return (
    <Plot
      data={data}
      layout={createPlotlyLayout(layout)}
      config={{ ...defaultPlotlyConfig, ...config }}
      useResizeHandler
      className={`w-full ${className}`}
      style={{ width: '100%', height: `${heightPx}px`, ...style }}
      {...rest}
    />
  );
}
