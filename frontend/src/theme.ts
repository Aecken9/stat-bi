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
  /** Semantic palette (Wave 5, colourblind-safe, WCAG AA >= 4.5:1 on text) */
  raw: string;
  rawSubtle: string;
  rawBorder: string;
  adjusted: string;
  adjustedSubtle: string;
  adjustedBorder: string;
  caution: string;
  cautionSubtle: string;
  cautionBorder: string;
  up: string;
  upSubtle: string;
  upBorder: string;
  down: string;
  downSubtle: string;
  downBorder: string;
  neutral: string;
  neutralSubtle: string;
  neutralBorder: string;
  /** Colourblind-safe diverging pair for direction: [up (blue), down (orange)]. */
  divergingPair: readonly [string, string];
  gridLine: string;
  ciRibbonFill: string;
  transparent: string;
  chartPalette: readonly string[];
}

export interface SemanticColorRole {
  fg: string;
  bg: string;
  border: string;
  solidBg: string;
  solidFg: string;
}

export interface SemanticPalette {
  /** Slate: raw / unadjusted observations */
  raw: SemanticColorRole;
  /** Indigo: adjusted / model estimates */
  adjusted: SemanticColorRole;
  /** Amber: caution / caveat / insufficient data */
  caution: SemanticColorRole;
  /** Blue (Okabe-Ito-inspired): upward / positive direction */
  up: SemanticColorRole;
  /** Orange (vermilion): downward / negative direction */
  down: SemanticColorRole;
  /** Grey: no meaningful change / neutral */
  neutral: SemanticColorRole;
  /** Diverging pair for charts comparing upward vs downward changes */
  diverging: readonly [string, string];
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
    raw: '#475569',
    rawSubtle: '#f1f5f9',
    rawBorder: '#cbd5e1',
    adjusted: '#4338ca',
    adjustedSubtle: '#eef2ff',
    adjustedBorder: '#c7d2fe',
    caution: '#b45309',
    cautionSubtle: '#fffbeb',
    cautionBorder: '#fcd34d',
    up: '#0369a1',
    upSubtle: '#f0f9ff',
    upBorder: '#bae6fd',
    down: '#c2410c',
    downSubtle: '#fff7ed',
    downBorder: '#fed7aa',
    neutral: '#525e71',
    neutralSubtle: '#f1f5f9',
    neutralBorder: '#cbd5e1',
    divergingPair: ['#0369a1', '#c2410c'],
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
      xs: { size: '0.8125rem', lineHeight: '1.125rem' },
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
 * Structured semantic colour roles (colourblind-safe, WCAG AA >= 4.5:1 for text
 * on white, on subtle tints, and white text on solid fills).
 * Legacy names (`signal`, `noise`, `warning`, `critical`, `accent`) remain on
 * `theme.colors` for backwards compatibility.
 */
export const semanticColors: SemanticPalette = {
  raw: {
    fg: lightTheme.colors.raw,
    bg: lightTheme.colors.rawSubtle,
    border: lightTheme.colors.rawBorder,
    solidBg: lightTheme.colors.raw,
    solidFg: lightTheme.colors.surface,
  },
  adjusted: {
    fg: lightTheme.colors.adjusted,
    bg: lightTheme.colors.adjustedSubtle,
    border: lightTheme.colors.adjustedBorder,
    solidBg: lightTheme.colors.adjusted,
    solidFg: lightTheme.colors.surface,
  },
  caution: {
    fg: lightTheme.colors.caution,
    bg: lightTheme.colors.cautionSubtle,
    border: lightTheme.colors.cautionBorder,
    solidBg: lightTheme.colors.caution,
    solidFg: lightTheme.colors.surface,
  },
  up: {
    fg: lightTheme.colors.up,
    bg: lightTheme.colors.upSubtle,
    border: lightTheme.colors.upBorder,
    solidBg: lightTheme.colors.up,
    solidFg: lightTheme.colors.surface,
  },
  down: {
    fg: lightTheme.colors.down,
    bg: lightTheme.colors.downSubtle,
    border: lightTheme.colors.downBorder,
    solidBg: lightTheme.colors.down,
    solidFg: lightTheme.colors.surface,
  },
  neutral: {
    fg: lightTheme.colors.neutral,
    bg: lightTheme.colors.neutralSubtle,
    border: lightTheme.colors.neutralBorder,
    solidBg: lightTheme.colors.neutral,
    solidFg: lightTheme.colors.surface,
  },
  diverging: lightTheme.colors.divergingPair,
};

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
    '--sl-raw': hexToRgbChannels(colors.raw),
    '--sl-raw-subtle': hexToRgbChannels(colors.rawSubtle),
    '--sl-adjusted': hexToRgbChannels(colors.adjusted),
    '--sl-adjusted-subtle': hexToRgbChannels(colors.adjustedSubtle),
    '--sl-caution': hexToRgbChannels(colors.caution),
    '--sl-caution-subtle': hexToRgbChannels(colors.cautionSubtle),
    '--sl-up': hexToRgbChannels(colors.up),
    '--sl-up-subtle': hexToRgbChannels(colors.upSubtle),
    '--sl-down': hexToRgbChannels(colors.down),
    '--sl-down-subtle': hexToRgbChannels(colors.downSubtle),
    '--sl-neutral': hexToRgbChannels(colors.neutral),
    '--sl-neutral-subtle': hexToRgbChannels(colors.neutralSubtle),
    '--sl-font-sans': typography.fontSans,
    '--sl-font-mono': typography.fontMono,
  };

  for (const [key, value] of Object.entries(vars)) {
    root.style.setProperty(key, value);
  }
}
