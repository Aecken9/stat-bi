export interface ThemeColors {
  canvas: string;
  surface: string;
  surfaceMuted: string;
  surfaceSubtle: string;
  border: string;
  borderStrong: string;
  textPrimary: string;
  textSecondary: string;
  textMuted: string;
  accent: string;
  accentHover: string;
  accentSubtle: string;
  accentText: string;
  signal: string;
  signalSubtle: string;
  noise: string;
  noiseSubtle: string;
  warning: string;
  warningSubtle: string;
  critical: string;
  criticalSubtle: string;
  gridLine: string;
  ciRibbonFill: string;
  transparent: string;
  chartPalette: readonly string[];
}

export interface ThemeTypography {
  fontSans: string;
  fontMono: string;
  scale: {
    xs: { size: string; lineHeight: string };
    sm: { size: string; lineHeight: string };
    base: { size: string; lineHeight: string };
    lg: { size: string; lineHeight: string };
    xl: { size: string; lineHeight: string };
    kpi: { size: string; lineHeight: string };
  };
}

export interface ThemeSpacing {
  sidebarWidthPx: number;
  headerHeightPx: number;
  cardPaddingPx: number;
  gridGapPx: number;
  radiusSm: string;
  radiusMd: string;
  radiusLg: string;
}

export interface ThemeShadows {
  card: string;
  elevated: string;
}

export interface ThemeTokens {
  mode: 'light' | 'dark';
  colors: ThemeColors;
  typography: ThemeTypography;
  spacing: ThemeSpacing;
  shadows: ThemeShadows;
}

export const lightTheme: ThemeTokens = {
  mode: 'light',
  colors: {
    canvas: '#f8fafc',
    surface: '#ffffff',
    surfaceMuted: '#f1f5f9',
    surfaceSubtle: '#f8fafc',
    border: '#e2e8f0',
    borderStrong: '#cbd5e1',
    textPrimary: '#0f172a',
    textSecondary: '#475569',
    textMuted: '#5a6a80',
    accent: '#4f46e5',
    accentHover: '#4338ca',
    accentSubtle: '#eef2ff',
    accentText: '#3730a3',
    signal: '#047857',
    signalSubtle: '#ecfdf5',
    noise: '#5a6a80',
    noiseSubtle: '#f1f5f9',
    warning: '#b45309',
    warningSubtle: '#fffbeb',
    critical: '#be123c',
    criticalSubtle: '#fff1f2',
    gridLine: '#e2e8f0',
    ciRibbonFill: 'rgba(79, 70, 229, 0.14)',
    transparent: 'rgba(0, 0, 0, 0)',
    chartPalette: [
      '#4f46e5',
      '#0284c7',
      '#059669',
      '#d97706',
      '#64748b',
      '#e11d48',
    ],
  },
  typography: {
    fontSans:
      'Inter, ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif',
    fontMono:
      'ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, "Liberation Mono", "Courier New", monospace',
    scale: {
      xs: { size: '0.75rem', lineHeight: '1rem' },
      sm: { size: '0.875rem', lineHeight: '1.25rem' },
      base: { size: '1rem', lineHeight: '1.5rem' },
      lg: { size: '1.125rem', lineHeight: '1.75rem' },
      xl: { size: '1.25rem', lineHeight: '1.75rem' },
      kpi: { size: '1.625rem', lineHeight: '2rem' },
    },
  },
  spacing: {
    sidebarWidthPx: 232,
    headerHeightPx: 64,
    cardPaddingPx: 20,
    gridGapPx: 16,
    radiusSm: '0.375rem',
    radiusMd: '0.5rem',
    radiusLg: '0.75rem',
  },
  shadows: {
    card: '0 1px 2px 0 rgba(15, 23, 42, 0.04)',
    elevated: '0 8px 24px -4px rgba(15, 23, 42, 0.08), 0 2px 6px -1px rgba(15, 23, 42, 0.04)',
  },
};

export const theme: ThemeTokens = lightTheme;

/**
 * Convert a 6-digit hex color (e.g. "#ffffff") to space-separated RGB channels
 * ("255 255 255") so Tailwind opacity modifiers (`rgb(var(--x) / <alpha-value>)`) work.
 */
export function hexToRgbChannels(hex: string): string {
  const normalized = hex.trim().replace(/^#/, '');
  if (normalized.length !== 6) {
    throw new Error(`Expected 6-digit hex color, got "${hex}"`);
  }
  const r = Number.parseInt(normalized.slice(0, 2), 16);
  const g = Number.parseInt(normalized.slice(2, 4), 16);
  const b = Number.parseInt(normalized.slice(4, 6), 16);
  return `${r} ${g} ${b}`;
}

/**
 * Sync JS theme tokens into CSS custom properties consumed by Tailwind and components.
 */
export function applyThemeCssVars(tokens: ThemeTokens = theme): void {
  if (typeof document === 'undefined') return;
  const root = document.documentElement;
  const { colors, typography } = tokens;

  const vars: Record<string, string> = {
    '--sl-bg-canvas': hexToRgbChannels(colors.canvas),
    '--sl-bg-surface': hexToRgbChannels(colors.surface),
    '--sl-bg-surface-muted': hexToRgbChannels(colors.surfaceMuted),
    '--sl-bg-surface-subtle': hexToRgbChannels(colors.surfaceSubtle),
    '--sl-border': hexToRgbChannels(colors.border),
    '--sl-border-strong': hexToRgbChannels(colors.borderStrong),
    '--sl-text-primary': hexToRgbChannels(colors.textPrimary),
    '--sl-text-secondary': hexToRgbChannels(colors.textSecondary),
    '--sl-text-muted': hexToRgbChannels(colors.textMuted),
    '--sl-accent': hexToRgbChannels(colors.accent),
    '--sl-accent-hover': hexToRgbChannels(colors.accentHover),
    '--sl-accent-subtle': hexToRgbChannels(colors.accentSubtle),
    '--sl-accent-text': hexToRgbChannels(colors.accentText),
    '--sl-signal': hexToRgbChannels(colors.signal),
    '--sl-signal-subtle': hexToRgbChannels(colors.signalSubtle),
    '--sl-noise': hexToRgbChannels(colors.noise),
    '--sl-noise-subtle': hexToRgbChannels(colors.noiseSubtle),
    '--sl-warning': hexToRgbChannels(colors.warning),
    '--sl-warning-subtle': hexToRgbChannels(colors.warningSubtle),
    '--sl-critical': hexToRgbChannels(colors.critical),
    '--sl-critical-subtle': hexToRgbChannels(colors.criticalSubtle),
    '--sl-font-sans': typography.fontSans,
    '--sl-font-mono': typography.fontMono,
  };

  for (const [key, value] of Object.entries(vars)) {
    root.style.setProperty(key, value);
  }
}
