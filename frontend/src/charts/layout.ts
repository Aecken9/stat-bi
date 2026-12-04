import type { Config, Layout, LayoutAxis } from 'plotly.js';
import { hexToRgbChannels, theme } from '../theme';

export const defaultPlotlyConfig: Partial<Config> = {
  displayModeBar: false,
  responsive: true,
  displaylogo: false,
};

/**
 * Convert a 6-digit hex theme token into a Plotly-compatible rgba(...) string.
 */
export function hexToRgba(hex: string, alpha: number): string {
  const [r, g, b] = hexToRgbChannels(hex).split(' ');
  return `rgba(${r}, ${g}, ${b}, ${alpha})`;
}

function mergeAxis(
  baseAxis: Partial<LayoutAxis>,
  overrideAxis?: Partial<LayoutAxis>,
): Partial<LayoutAxis> {
  if (!overrideAxis) return baseAxis;

  const baseTitle =
    typeof baseAxis.title === 'string'
      ? { text: baseAxis.title }
      : (baseAxis.title ?? {});
  const overrideTitle =
    typeof overrideAxis.title === 'string'
      ? { text: overrideAxis.title }
      : overrideAxis.title;

  return {
    ...baseAxis,
    ...overrideAxis,
    tickfont: {
      ...(baseAxis.tickfont ?? {}),
      ...(overrideAxis.tickfont ?? {}),
    },
    title: overrideTitle
      ? {
          ...baseTitle,
          ...overrideTitle,
          font: {
            ...(baseTitle.font ?? {}),
            ...(overrideTitle.font ?? {}),
          },
        }
      : baseTitle,
  };
}

/**
 * Shared Plotly layout builder anchored to StatLens theme tokens.
 */
export function createPlotlyLayout(overrides: Partial<Layout> = {}): Partial<Layout> {
  const { colors, typography } = theme;

  const baseAxis: Partial<LayoutAxis> = {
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
    paper_bgcolor: colors.transparent,
    plot_bgcolor: colors.transparent,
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
    shapes: [],
    annotations: [],
    ...overrides,
    xaxis: mergeAxis(
      { ...baseAxis, showgrid: false, linecolor: colors.border },
      overrides.xaxis,
    ),
    yaxis: mergeAxis(
      { ...baseAxis, showgrid: true, griddash: 'dot' },
      overrides.yaxis,
    ),
    ...(overrides.yaxis2
      ? {
          yaxis2: mergeAxis(
            { ...baseAxis, showgrid: false, overlaying: 'y', side: 'right' },
            overrides.yaxis2,
          ),
        }
      : {}),
  };
}
