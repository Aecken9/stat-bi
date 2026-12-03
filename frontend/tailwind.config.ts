import type { Config } from 'tailwindcss';

const config: Config = {
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  theme: {
    extend: {
      colors: {
        canvas: 'var(--sl-bg-canvas)',
        surface: 'var(--sl-bg-surface)',
        'surface-muted': 'var(--sl-bg-surface-muted)',
        'surface-subtle': 'var(--sl-bg-surface-subtle)',
        border: 'var(--sl-border)',
        'border-strong': 'var(--sl-border-strong)',
        ink: 'var(--sl-text-primary)',
        'ink-secondary': 'var(--sl-text-secondary)',
        'ink-muted': 'var(--sl-text-muted)',
        accent: 'var(--sl-accent)',
        'accent-hover': 'var(--sl-accent-hover)',
        'accent-subtle': 'var(--sl-accent-subtle)',
        'accent-ink': 'var(--sl-accent-text)',
        signal: 'var(--sl-signal)',
        'signal-subtle': 'var(--sl-signal-subtle)',
        noise: 'var(--sl-noise)',
        'noise-subtle': 'var(--sl-noise-subtle)',
        warning: 'var(--sl-warning)',
        'warning-subtle': 'var(--sl-warning-subtle)',
        critical: 'var(--sl-critical)',
        'critical-subtle': 'var(--sl-critical-subtle)',
      },
      fontFamily: {
        sans: ['var(--sl-font-sans)'],
        mono: ['var(--sl-font-mono)'],
      },
      boxShadow: {
        card: 'var(--sl-shadow-card)',
        elevated: 'var(--sl-shadow-elevated)',
      },
    },
  },
  plugins: [],
};

export default config;
