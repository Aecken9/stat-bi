import type { Config } from 'tailwindcss';
import { lightTheme } from './src/theme.ts';

const { typography, spacing, shadows } = lightTheme;

const config: Config = {
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  theme: {
    extend: {
      colors: {
        canvas: 'rgb(var(--sl-bg-canvas) / <alpha-value>)',
        surface: 'rgb(var(--sl-bg-surface) / <alpha-value>)',
        'surface-muted': 'rgb(var(--sl-bg-surface-muted) / <alpha-value>)',
        'surface-subtle': 'rgb(var(--sl-bg-surface-subtle) / <alpha-value>)',
        border: 'rgb(var(--sl-border) / <alpha-value>)',
        'border-strong': 'rgb(var(--sl-border-strong) / <alpha-value>)',
        ink: 'rgb(var(--sl-text-primary) / <alpha-value>)',
        'ink-secondary': 'rgb(var(--sl-text-secondary) / <alpha-value>)',
        'ink-muted': 'rgb(var(--sl-text-muted) / <alpha-value>)',
        accent: 'rgb(var(--sl-accent) / <alpha-value>)',
        'accent-hover': 'rgb(var(--sl-accent-hover) / <alpha-value>)',
        'accent-subtle': 'rgb(var(--sl-accent-subtle) / <alpha-value>)',
        'accent-ink': 'rgb(var(--sl-accent-text) / <alpha-value>)',
        signal: 'rgb(var(--sl-signal) / <alpha-value>)',
        'signal-subtle': 'rgb(var(--sl-signal-subtle) / <alpha-value>)',
        noise: 'rgb(var(--sl-noise) / <alpha-value>)',
        'noise-subtle': 'rgb(var(--sl-noise-subtle) / <alpha-value>)',
        warning: 'rgb(var(--sl-warning) / <alpha-value>)',
        'warning-subtle': 'rgb(var(--sl-warning-subtle) / <alpha-value>)',
        critical: 'rgb(var(--sl-critical) / <alpha-value>)',
        'critical-subtle': 'rgb(var(--sl-critical-subtle) / <alpha-value>)',
      },
      fontFamily: {
        sans: [typography.fontSans],
        mono: [typography.fontMono],
      },
      fontSize: {
        xs: [typography.scale.xs.size, { lineHeight: typography.scale.xs.lineHeight }],
        sm: [typography.scale.sm.size, { lineHeight: typography.scale.sm.lineHeight }],
        base: [typography.scale.base.size, { lineHeight: typography.scale.base.lineHeight }],
        lg: [typography.scale.lg.size, { lineHeight: typography.scale.lg.lineHeight }],
        xl: [typography.scale.xl.size, { lineHeight: typography.scale.xl.lineHeight }],
        kpi: [typography.scale.kpi.size, { lineHeight: typography.scale.kpi.lineHeight }],
      },
      spacing: {
        sidebar: `${spacing.sidebarWidthPx}px`,
        header: `${spacing.headerHeightPx}px`,
        card: `${spacing.cardPaddingPx}px`,
        'grid-gap': `${spacing.gridGapPx}px`,
      },
      borderRadius: {
        sm: spacing.radiusSm,
        md: spacing.radiusMd,
        lg: spacing.radiusLg,
      },
      boxShadow: {
        card: shadows.card,
        elevated: shadows.elevated,
      },
    },
  },
  plugins: [],
};

export default config;
