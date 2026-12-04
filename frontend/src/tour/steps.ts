import { post } from '../api/client';
import type { components } from '../api/types';
import {
  useDashboardStore,
  type Filters,
  type StatLabPreset,
} from '../state/lens';
import type { TourPlacement } from './positioning';

type BlindspotsRequest = components['schemas']['BlindspotsRequest'];
type BlindspotsResponse = components['schemas']['BlindspotsResponse'];

export type TourStepId =
  | 'phantom-crisis'
  | 'simpson-paradox'
  | 'small-sample-mirage'
  | 'whale-skew'
  | 'confounded-promo';

export interface StepActionTracker {
  campaignsSwitched?: boolean;
  aovQuartersSwitched?: boolean;
  aovExcludedTop1Pct?: boolean;
}

export interface TourStepConfig {
  id: TourStepId;
  stepNumber: number;
  title: string;
  body: string;
  targetCue: string;
  preferredPlacement: TourPlacement;
  setup: (signal: AbortSignal) => Promise<void>;
  isReady: () => boolean;
  applyCardControls?: (tracker: StepActionTracker) => void;
  findTarget: () => HTMLElement | null;
  fallbackTarget: () => HTMLElement | null;
}

export const NOVACART_FILTERS: Filters = { dataset: 'novacart' };

const FALLBACK_CONFOUNDING_PRESET: StatLabPreset = {
  module: 'regression',
  params: {
    outcome: 'net_margin',
    predictors: ['promo'],
    controls: ['tenure_days', 'tier'],
    family: 'ols',
  },
  filters: { dataset: 'novacart' },
};

export const MOBILE_LATENCY_PRESET: StatLabPreset = {
  module: 'timeseries',
  params: {
    metric: 'checkout_latency_ms',
    freq: 'D',
    horizon: 30,
  },
  filters: {
    dataset: 'novacart',
    devices: ['mobile'],
  },
};

function normalizeArr(values?: readonly string[] | null): string {
  if (!values || values.length === 0) return '';
  return [...values].sort().join('\0');
}

export function areFiltersEqual(a: Filters, b: Filters): boolean {
  return (
    a.dataset === b.dataset &&
    (a.date_from ?? '') === (b.date_from ?? '') &&
    (a.date_to ?? '') === (b.date_to ?? '') &&
    normalizeArr(a.channels) === normalizeArr(b.channels) &&
    normalizeArr(a.regions) === normalizeArr(b.regions) &&
    normalizeArr(a.devices) === normalizeArr(b.devices) &&
    normalizeArr(a.tiers) === normalizeArr(b.tiers)
  );
}

function ensureDashboardStatisticalState(): void {
  const store = useDashboardStore.getState();
  if (store.activeNav !== 'dashboard') {
    store.setActiveNav('dashboard');
  }
  if (!areFiltersEqual(store.filters, NOVACART_FILTERS)) {
    store.setFilters({ ...NOVACART_FILTERS });
  }
  if (store.lens !== 'statistical') {
    store.setLens('statistical');
  }
}

function isRegressionConfoundingPresetActive(preset: StatLabPreset | null): boolean {
  if (!preset || preset.module !== 'regression') return false;
  const params = preset.params ?? {};
  const predictors = Array.isArray(params.predictors) ? params.predictors : [];
  return params.outcome === 'net_margin' && predictors.includes('promo');
}

function findButtonByText(
  container: Element | null,
  labelText: string,
): HTMLButtonElement | null {
  if (!container) return null;
  const buttons = container.querySelectorAll<HTMLButtonElement>('button');
  for (const btn of buttons) {
    if (btn.textContent?.trim() === labelText) {
      return btn;
    }
  }
  return null;
}

function findRegressionForestCard(): HTMLElement | null {
  const workbench = document.querySelector('[data-testid="statlab-workbench"]');
  if (!workbench) return null;
  const headings = workbench.querySelectorAll<HTMLElement>('h4');
  for (const heading of headings) {
    if (heading.textContent?.trim() === 'Naive vs. Adjusted Forest Plot') {
      const card = heading.closest<HTMLElement>('.rounded-lg');
      if (card && card.offsetParent !== null) {
        return card;
      }
    }
  }
  return null;
}

export const TOUR_STEPS: readonly TourStepConfig[] = [
  {
    id: 'phantom-crisis',
    stepNumber: 1,
    title: 'Phantom Crisis: Signal vs. Noise',
    body: 'Traditional BI flags a red drop in Conversion Rate from October to November. Turning on the Statistical Lens adds 95% confidence intervals and a significance badge, showing this dip is normal sampling noise (p > 0.30).',
    targetCue: 'Highlighted: Conversion rate KPI card · 95% CI & Noise badge',
    preferredPlacement: 'bottom',
    setup: async () => {
      ensureDashboardStatisticalState();
    },
    isReady: () => {
      const strip = document.querySelector('section[aria-label="KPI summary strip"]');
      if (!strip || strip.getAttribute('aria-busy') === 'true') return false;
      const card = strip.querySelector<HTMLElement>('[data-kpi-id="conversion"]');
      if (!card) {
        return Boolean(strip.querySelector('[role="alert"]'));
      }
      return card.textContent?.includes('95% CI') ?? false;
    },
    findTarget: () =>
      document.querySelector<HTMLElement>('[data-kpi-id="conversion"]'),
    fallbackTarget: () =>
      document.querySelector<HTMLElement>(
        'section[aria-label="KPI summary strip"]',
      ),
  },
  {
    id: 'simpson-paradox',
    stepNumber: 2,
    title: "Simpson's Paradox: Rate vs. Mix",
    body: 'Overall conversion fell from Q2 to Q3, yet every single acquisition channel actually improved. Kitagawa decomposition exposes the cause: traffic mix shifted toward lower-converting Paid Social, pulling the blended total down.',
    targetCue: "Highlighted: Channel card's Simpson's Paradox Alert (Rate vs. Mix)",
    preferredPlacement: 'top',
    setup: async () => {
      ensureDashboardStatisticalState();
    },
    isReady: () => {
      const card = document.querySelector('[data-chart-card="channel"]');
      if (!card || card.getAttribute('aria-busy') === 'true') return false;
      if (card.querySelector('[data-lens-skeleton="channel"]')) return false;
      return Boolean(
        card.querySelector('[data-lens-banner]') ||
          card.querySelector('[role="alert"]'),
      );
    },
    findTarget: () =>
      document.querySelector<HTMLElement>(
        '[data-chart-card="channel"] [data-lens-banner="simpson"]',
      ) ??
      document.querySelector<HTMLElement>(
        '[data-chart-card="channel"] [data-lens-banner]',
      ),
    fallbackTarget: () =>
      document.querySelector<HTMLElement>('[data-chart-card="channel"]'),
  },
  {
    id: 'small-sample-mirage',
    stepNumber: 3,
    title: 'Small-Sample Mirage: Shrinkage & Funnel',
    body: 'Alumni Pilot tops the raw leaderboard on just 18 sessions. Empirical Bayes shrinkage pulls it toward the portfolio average (#1 → #7), and the Funnel Plot places it inside normal 95% control limits with 0 of 18 campaigns significant after BH FDR.',
    targetCue: 'Highlighted: Campaign Leaderboard · Funnel Plot & EB Shrinkage',
    preferredPlacement: 'right',
    setup: async () => {
      ensureDashboardStatisticalState();
    },
    isReady: () => {
      const card = document.querySelector('[data-chart-card="campaigns"]');
      if (!card || card.getAttribute('aria-busy') === 'true') return false;
      if (card.querySelector('[data-lens-skeleton="campaigns"]')) return false;
      return Boolean(
        card.querySelector('[data-lens-banner="campaigns"]') ||
          card.querySelector('[role="alert"]'),
      );
    },
    applyCardControls: (tracker) => {
      if (tracker.campaignsSwitched) return;
      const group = document.querySelector(
        '[data-chart-card="campaigns"] [role="group"][aria-label="Campaign statistical view"]',
      );
      const funnelBtn = findButtonByText(group, 'Funnel Plot');
      if (funnelBtn) {
        tracker.campaignsSwitched = true;
        if (!funnelBtn.disabled && funnelBtn.getAttribute('aria-pressed') !== 'true') {
          funnelBtn.click();
        }
      }
    },
    findTarget: () =>
      document.querySelector<HTMLElement>('[data-chart-card="campaigns"]'),
    fallbackTarget: () =>
      document.querySelector<HTMLElement>('[data-chart-card="campaigns"]'),
  },
  {
    id: 'whale-skew',
    stepNumber: 4,
    title: 'Whale Skew: Outliers Distort Mean AOV',
    body: 'Mean order value surges in Q3 even as the median order falls. Enabling "Exclude Top 1% Outliers" removes 6 large B2B wholesale orders—collapsing the illusory mean spike and extreme right-tail skewness.',
    targetCue: 'Highlighted: Order Value card · Exclude Top 1% Outliers enabled',
    preferredPlacement: 'left',
    setup: async () => {
      ensureDashboardStatisticalState();
    },
    isReady: () => {
      const card = document.querySelector('[data-chart-card="aov"]');
      if (!card || card.getAttribute('aria-busy') === 'true') return false;
      if (card.querySelector('[data-lens-skeleton="aov"]')) return false;
      return Boolean(
        card.querySelector('[data-lens-banner]') ||
          card.querySelector('[role="alert"]'),
      );
    },
    applyCardControls: (tracker) => {
      const card = document.querySelector('[data-chart-card="aov"]');
      if (!card) return;

      if (!tracker.aovQuartersSwitched) {
        const viewGroup = card.querySelector(
          '[role="group"][aria-label="Order value view"]',
        );
        const quartersBtn = findButtonByText(viewGroup, 'Quarterly AOV');
        if (quartersBtn) {
          tracker.aovQuartersSwitched = true;
          if (quartersBtn.getAttribute('aria-pressed') !== 'true') {
            quartersBtn.click();
            return;
          }
        }
      }

      if (!tracker.aovExcludedTop1Pct) {
        const excludeSwitch = card.querySelector<HTMLButtonElement>(
          '[data-toggle="exclude-top-1pct"]',
        );
        if (excludeSwitch) {
          tracker.aovExcludedTop1Pct = true;
          if (excludeSwitch.getAttribute('aria-checked') !== 'true') {
            excludeSwitch.click();
          }
        }
      }
    },
    findTarget: () =>
      document.querySelector<HTMLElement>('[data-chart-card="aov"]'),
    fallbackTarget: () =>
      document.querySelector<HTMLElement>('[data-chart-card="aov"]'),
  },
  {
    id: 'confounded-promo',
    stepNumber: 5,
    title: 'Confounded Promo: Naive vs. Adjusted',
    body: 'SAVE20 looks profitable in aggregate only because VIPs use it disproportionately. Opening the blindspot preset in Stat Lab controls for tier and tenure—flipping the promo effect from positive to a net-margin loss per order.',
    targetCue: 'Highlighted: Naive vs. Adjusted Forest Plot in Stat Lab',
    preferredPlacement: 'top',
    setup: async (signal) => {
      const store = useDashboardStore.getState();
      if (store.lens !== 'statistical') {
        store.setLens('statistical');
      }
      if (
        store.activeNav === 'statlab' &&
        isRegressionConfoundingPresetActive(store.statLabPreset)
      ) {
        return;
      }

      let preset: StatLabPreset = FALLBACK_CONFOUNDING_PRESET;
      try {
        const response = await post<BlindspotsResponse, BlindspotsRequest>(
          '/api/dashboard/blindspots',
          { filters: NOVACART_FILTERS },
          { signal },
        );
        if (signal.aborted) return;
        const confounding = response.blindspots.find(
          (item) => item.kind === 'confounding',
        );
        if (confounding?.investigate) {
          preset = confounding.investigate;
        }
      } catch (err) {
        if (err instanceof DOMException && err.name === 'AbortError') {
          return;
        }
        // Use fallback canonical preset if blindspot fetch fails.
      }

      if (signal.aborted) return;
      useDashboardStore.getState().openStatLabWithPreset(preset);
    },
    isReady: () => {
      const workbench = document.querySelector('[data-testid="statlab-workbench"]');
      if (!workbench) return false;
      if (findRegressionForestCard()) return true;
      // Stop waiting if regression module surfaced a fatal error alert.
      const errorRetryBtn = findButtonByText(workbench, 'Retry');
      return Boolean(errorRetryBtn);
    },
    findTarget: findRegressionForestCard,
    fallbackTarget: () =>
      document.querySelector<HTMLElement>('[data-testid="statlab-workbench"]'),
  },
];
