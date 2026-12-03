import type { Config, Layout } from 'plotly.js';
import { theme } from '../theme';

export const defaultPlotlyConfig: Partial<Config> = {
  displayModeBar: false,
  responsive: true,
  displaylogo: false,
};

/**
 * Shared Plotly layout builder anchored to StatLens theme tokens.
 */
export function createPlotlyLayout(overrides: Partial<Layout> = {}): Partial<Layout> {
  const { colors, typography } = theme;

  const baseAxis = {
    gridcolor: colors.gridLine,
    zerolinecolor: colors.borderStrong,
    zerolinewidth: 1,
    tickfont: {
      family: typography.fontSans,
      size: 11,
      color: colors.textMuted,
    },
    title: {
      font: {
        family: typography.fontSans,
        size: 11,
        color: colors.textSecondary,
      },
    },
    automargin: true,
  };

  return {
    autosize: true,
    paper_bgcolor: 'rgba(0,0,0,0)',
    plot_bgcolor: 'rgba(0,0,0,0)',
    colorway: [...colors.chartPalette],
    font: {
      family: typography.fontSans,
      size: 12,
      color: colors.textPrimary,
    },
    margin: {
      l: 48,
      r: 18,
      t: 16,
      b: 38,
      pad: 4,
    },
    hovermode: 'closest',
    hoverlabel: {
      bgcolor: colors.textPrimary,
      bordercolor: colors.textPrimary,
      font: {
        family: typography.fontSans,
        size: 12,
        color: colors.surface,
      },
    },
    legend: {
      orientation: 'h',
      yanchor: 'bottom',
      y: 1.02,
      xanchor: 'right',
      x: 1,
      font: {
        family: typography.fontSans,
        size: 11,
        color: colors.textSecondary,
      },
    },
    ...overrides,
    xaxis: {
      ...baseAxis,
      showgrid: false,
      linecolor: colors.border,
      ...(overrides.xaxis ?? {}),
    },
    yaxis: {
      ...baseAxis,
      showgrid: true,
      griddash: 'dot',
      ...(overrides.yaxis ?? {}),
    },
  };
}
