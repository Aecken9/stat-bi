// The five steps and every selector they depend on.
import type { Lens, NavSection } from '../state';
import type { TourAudit } from './audit';
import {
  confoundingBody,
  phantomCrisisBody,
  simpsonBody,
  smallSampleBody,
  whaleSkewBody,
} from './copy';

export interface StepProbe {
  status: 'loading' | 'ready' | 'error';
  /** Possible highlight targets, largest first; each is a group of elements. */
  candidates: Element[][];
}

/** A card control the step wants switched on. */
export interface StepControl {
  element: HTMLButtonElement;
  isOn: boolean;
  /** Read before switching on: the returned call puts the card back as it was. */
  prepareUndo: () => () => void;
}

export interface TourStep {
  id: string;
  title: string;
  cue: string;
  view: Exclude<NavSection, 'data'>;
  /** Set when the target only exists in this lens. */
  requiredLens?: Lens;
  body: (audit: TourAudit) => string;
  probe: (lens: Lens) => StepProbe;
  controls?: () => StepControl[];
  /** True once the user has switched to something that hides the target. */
  hasLeft?: () => boolean;
}

const NOT_MOUNTED: StepProbe = { status: 'loading', candidates: [] };

function isBusy(element: Element): boolean {
  return element.getAttribute('aria-busy') === 'true';
}

function isShown(element: Element): boolean {
  return element.getClientRects().length > 0;
}

function probeConversionKpi(lens: Lens): StepProbe {
  const strip = document.querySelector('section[aria-label="KPI summary strip"]');
  if (!strip) return NOT_MOUNTED;

  const card = strip.querySelector('[data-kpi-id="conversion"]');
  if (!card) {
    const failed = !isBusy(strip) && strip.querySelector('[role="alert"]') !== null;
    return { status: failed ? 'error' : 'loading', candidates: [[strip]] };
  }
  const lensApplied = lens !== 'statistical' || Boolean(card.textContent?.includes('95% CI'));
  return {
    status: !isBusy(strip) && lensApplied ? 'ready' : 'loading',
    candidates: [[card]],
  };
}

function probeChartCard(chartId: 'channel' | 'campaigns' | 'aov'): StepProbe {
  const card = document.querySelector(`[data-chart-card="${chartId}"]`);
  if (!card) return NOT_MOUNTED;

  const overlay = card.querySelector('[data-slot="lens-overlay"]');
  const banner = overlay?.querySelector('[data-lens-banner]');
  // When the whole card cannot fit above the tour bar, fall back to the lens
  // readout plus its chart area, then plus just the plot (the area stretches to
  // match the neighbouring card), then to the readout alone.
  const candidates: Element[][] = [[card]];
  if (overlay && banner) {
    const chartArea = overlay.nextElementSibling;
    if (chartArea) {
      candidates.push([overlay, chartArea]);
      const plot = chartArea.querySelector('.js-plotly-plot');
      if (plot) candidates.push([overlay, plot]);
    }
    candidates.push([overlay]);
  }

  if (isBusy(card)) return { status: 'loading', candidates };
  if (card.querySelector('[role="alert"]')) return { status: 'error', candidates };
  return { status: banner ? 'ready' : 'loading', candidates };
}

function findForestPlotCard(workbench: Element): Element | null {
  const tagged = Array.from(
    workbench.querySelectorAll('[data-testid="regression-forest-plot"]'),
  ).find(isShown);
  if (tagged) return tagged;
  // Fallback for builds without the test id (CCR #11): find the card by its heading.
  for (const heading of workbench.querySelectorAll('h4')) {
    if (heading.textContent?.trim() === 'Naive vs. Adjusted Forest Plot') {
      const card = heading.closest('.rounded-lg');
      if (card && isShown(card)) return card;
    }
  }
  return null;
}

function probeForestPlot(): StepProbe {
  const workbench = document.querySelector('[data-testid="statlab-workbench"]');
  if (!workbench) return NOT_MOUNTED;

  const failure = Array.from(
    workbench.querySelectorAll('[data-testid="statlab-error-banner"]'),
  ).find(isShown);
  if (failure) return { status: 'error', candidates: [[failure]] };

  const card = findForestPlotCard(workbench);
  if (!card) return NOT_MOUNTED;
  const run = workbench.querySelector<HTMLButtonElement>('[data-testid="regression-run"]');
  // The button is also disabled with no predictor selected, when nothing is loading.
  const fitting = Boolean(run?.disabled && run.textContent?.includes('Fitting'));
  return { status: fitting ? 'loading' : 'ready', candidates: [[card]] };
}

function cardButton(chartId: string, testId: string): HTMLButtonElement | null {
  return document.querySelector<HTMLButtonElement>(
    `[data-chart-card="${chartId}"] [data-testid="${testId}"]`,
  );
}

type StateAttribute = 'aria-pressed' | 'aria-checked' | 'aria-selected';

/** A switch is undone by pressing it again, a choice in a group by the one it replaced. */
function undoFor(element: HTMLButtonElement, attribute: StateAttribute): () => void {
  const previous =
    attribute === 'aria-checked'
      ? element
      : element.closest('[role="group"]')?.querySelector<HTMLButtonElement>('[aria-pressed="true"]');
  return () => {
    if (element.isConnected && element.getAttribute(attribute) === 'true') previous?.click();
  };
}

function control(element: HTMLButtonElement | null, attribute: StateAttribute): StepControl[] {
  if (!element) return [];
  return [
    {
      element,
      isOn: element.getAttribute(attribute) === 'true',
      prepareUndo: () => undoFor(element, attribute),
    },
  ];
}

function campaignControls(): StepControl[] {
  return control(cardButton('campaigns', 'campaigns-view-funnel'), 'aria-pressed');
}

function aovControls(): StepControl[] {
  const trim = document.querySelector<HTMLButtonElement>(
    '[data-chart-card="aov"] [data-toggle="exclude-top-1pct"]',
  );
  return [
    ...control(cardButton('aov', 'aov-view-quarters'), 'aria-pressed'),
    ...control(trim, 'aria-checked'),
  ];
}

function regressionControls(): StepControl[] {
  return control(
    document.querySelector<HTMLButtonElement>('[data-testid="statlab-tab-regression"]'),
    'aria-selected',
  );
}

function hasLeftRegressionTab(): boolean {
  return regressionControls().some((tab) => !tab.isOn);
}

export const TOUR_STEPS: readonly TourStep[] = [
  {
    id: 'phantom-crisis',
    title: 'Phantom crisis: signal or noise?',
    cue: 'Conversion rate card: 95% interval on the change and its verdict.',
    view: 'dashboard',
    body: phantomCrisisBody,
    probe: probeConversionKpi,
  },
  {
    id: 'simpson-paradox',
    title: "Simpson's paradox: rate vs. mix",
    cue: "Channel card: the Simpson's Paradox Alert splits the change into rate and mix.",
    view: 'dashboard',
    requiredLens: 'statistical',
    body: simpsonBody,
    probe: () => probeChartCard('channel'),
  },
  {
    id: 'small-sample-mirage',
    title: 'Small-sample mirage: shrinkage and funnel',
    cue: 'Campaigns card: Funnel Plot shows the limits, EB Shrinkage the rank changes.',
    view: 'dashboard',
    requiredLens: 'statistical',
    body: smallSampleBody,
    probe: () => probeChartCard('campaigns'),
    controls: campaignControls,
  },
  {
    id: 'whale-skew',
    title: 'Whale skew: a few orders move the average',
    cue: 'Order value card: flip “Exclude Top 1% Outliers” to compare.',
    view: 'dashboard',
    requiredLens: 'statistical',
    body: whaleSkewBody,
    probe: () => probeChartCard('aov'),
    controls: aovControls,
  },
  {
    id: 'confounded-promo',
    title: 'Confounded promo: naive vs. adjusted',
    cue: 'Forest plot: compare the naive (open circle) and adjusted (diamond) promo estimates.',
    view: 'statlab',
    body: confoundingBody,
    probe: probeForestPlot,
    controls: regressionControls,
    hasLeft: hasLeftRegressionTab,
  },
];
