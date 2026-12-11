import type { TermId } from './glossary';

export type ConceptDiagramId =
  | 'hypothesis_test'
  | 'driver_vs_confounder'
  | 'before_after_vs_ab'
  | 'rate_vs_mix'
  | 'changepoint'
  | 'mean_vs_median';

export interface ConceptEntry {
  id: ConceptId;
  title: string;
  /** One plain sentence introducing the concept with zero jargon. */
  summary: string;
  /** Short scannable takeaways for a smart executive. */
  keyPoints: readonly string[];
  /** Concrete NovaCart example matching live app values. */
  example: string;
  /** Optional SVG mini-diagram rendered inside ConceptCard. */
  diagram?: ConceptDiagramId;
  /** Optional interactive pill/badge guide rendered inside ConceptCard. */
  showVerdictGuide?: boolean;
  showEvidenceGuide?: boolean;
  /** Related glossary terms the reader can inspect. */
  relatedTerms?: readonly TermId[];
}

export const CONCEPTS = {
  hypothesis_test: {
    id: 'hypothesis_test',
    title: 'What does a hypothesis test do?',
    summary:
      'It measures whether an observed difference between two groups is too big to dismiss as everyday random fluctuation.',
    keyPoints: [
      'Start by assuming nothing truly changed (the "null" baseline) and ask how noisy samples of this size normally are.',
      'Look at the confidence interval on the difference—not just a single p-value. If the interval excludes zero and extends past the smallest change worth acting on, you have a Clear change.',
      'If the interval straddles zero and extends past a meaningful move, the honest answer is Inconclusive—not proof that nothing happened.',
      'If the whole interval sits inside the smallest change worth acting on (even if it excludes zero), the verdict is No meaningful change.',
    ],
    example:
      'NovaCart conversion moved from 12.99% (Oct, 4,620 sessions) to 12.28% (Nov, 4,480 sessions): −0.71 pp (−5.5%), 95% CI [−2.10 pp, +0.63 pp], p = 0.31. Because the interval crosses zero and still allows a −2 pp drop, this volume cannot distinguish the dip from chance.',
    diagram: 'hypothesis_test',
    showVerdictGuide: true,
    relatedTerms: ['p_value', 'confidence_interval', 'mde', 'tost', 'verdicts'],
  },
  driver_vs_confounder: {
    id: 'driver_vs_confounder',
    title: 'Driver vs. confounder (promo × tier example)',
    summary:
      'A driver is the lever you want to judge, while a confounder is a background trait that skews who got the lever and also moves the outcome.',
    keyPoints: [
      'Put the business lever you are evaluating in Primary Predictors (e.g., SAVE20 promo code).',
      'Put pre-existing customer or context traits that differ between groups in Confounder Controls (e.g., customer tier and tenure).',
      'Never control for something caused after the lever (a mediator or collider)—that blocks or distorts the real pattern.',
      'Even after adding controls, regression shows an adjusted association, not proven cause; run a randomized holdout to settle causality.',
    ],
    example:
      'VIP buyers use SAVE20 on 64.4% of orders versus 6.0% for Standard buyers. Because VIPs already buy high-margin baskets, SAVE20 looks like +$6.47/order raw—but comparing within the same tier and tenure flips the adjusted association to −$41.41/order.',
    diagram: 'driver_vs_confounder',
    showEvidenceGuide: true,
    relatedTerms: ['driver', 'confounder', 'mediator', 'collider', 'adjusted_association'],
  },
  before_after_vs_ab: {
    id: 'before_after_vs_ab',
    title: 'Why a before/after comparison is not an A/B test',
    summary:
      'Comparing last month to this month mixes your change with calendar shifts, seasonality, and marketing swings; an A/B test splits traffic randomly at the exact same time.',
    keyPoints: [
      'In a before/after comparison (such as Oct vs. Nov), outside forces—month length, ad spend, weather, or outages—change alongside your product.',
      'In a randomized A/B test, Group A and Group B experience the same calendar days and traffic mix, so differences isolate the feature itself.',
      'When Group By is a calendar period, treat the result as a descriptive check of whether the metric moved—not proof of what caused it.',
    ],
    example:
      'October has 31 days (4,620 sessions) and November has 30 days (4,480 sessions). Total sessions fell −3.0% largely because November is a day shorter, not because daily traffic collapsed.',
    diagram: 'before_after_vs_ab',
    showEvidenceGuide: true,
    relatedTerms: ['before_after_vs_ab', 'evidence_levels', 'confounder'],
  },
  rate_vs_mix: {
    id: 'rate_vs_mix',
    title: 'Rate vs. mix',
    summary:
      'An overall rate can move for two separate reasons: each channel performed differently (rate), or traffic shifted toward higher- or lower-converting channels (mix).',
    keyPoints: [
      'Rate effect holds traffic shares at the two-period average to isolate how much conversion changed within channels.',
      'Mix effect holds channel conversion rates at the two-period average to isolate how much shifting traffic shares moved the total.',
      'Rate + Mix always equals the total change in percentage points—making Simpson’s paradox immediately transparent.',
    ],
    example:
      'From Q2 to Q3, conversion rose in all 6 NovaCart channels (rate effect +0.59 pp), yet overall conversion moved from 13.06% to 12.67% (−0.39 pp) as Paid Social grew from 11.8% to 25.6% of sessions (mix effect −0.98 pp).',
    diagram: 'rate_vs_mix',
    relatedTerms: ['kitagawa', 'simpsons_paradox', 'pp_vs_pct'],
  },
  changepoint: {
    id: 'changepoint',
    title: 'What is a changepoint?',
    summary:
      'A changepoint is a sharp date when a metric steps onto a new sustained plateau instead of drifting gradually or bouncing for a single day.',
    keyPoints: [
      'First remove repeating weekly seasonality so weekend dips do not masquerade as shifts.',
      'Then track cumulative deviations from the prior average to locate where the series abruptly breaks.',
      'Forecasts after a break should rely on the new post-break level rather than blending old and new regimes together.',
    ],
    example:
      'NovaCart mobile checkout latency stepped up by +170 ms (+20.8%, p = 0.001) on 2026-08-12 and stayed near ~986 ms, while desktop latency showed zero break.',
    diagram: 'changepoint',
    relatedTerms: ['changepoint', 'stl', 'cusum', 'forecast_interval'],
  },
  mean_vs_median: {
    id: 'mean_vs_median',
    title: 'Mean vs. median for money',
    summary:
      'The mean divides total dollars by order count (good for revenue math), while the median is the middle order (good for what a typical customer buys).',
    keyPoints: [
      'Money metrics almost always have a long right tail—a few giant orders pull the mean far above the typical customer.',
      'Never silently delete big orders to compute revenue, and never rely on mean alone to judge everyday customer behavior.',
      'Split distinct segments (such as Retail vs. Wholesale) and read both numbers side by side.',
    ],
    example:
      'Across 7,634 NovaCart orders, mean order value is $131.78 while the median is $92.18. In Q3, 6 wholesale orders up to $12,600 pushed mean AOV up +17.6% while the median actually slipped −4.0%.',
    diagram: 'mean_vs_median',
    relatedTerms: ['median_vs_mean', 'skewness', 'trimmed_mean', 'outlier_fences'],
  },

  /* ---- Stat Lab input-level concept cards ---- */
  input_hypothesis_metric: {
    id: 'input_hypothesis_metric',
    title: 'Metric to compare',
    summary:
      'Choose the outcome you want to test—either a yes/no rate (like conversion) or a numeric amount (like order value).',
    keyPoints: [
      'Binary (0/1) metrics compare conversion rates in percentage points and unlock all-groups scanning.',
      'Continuous metrics (dollars, milliseconds) compare group averages, shown with t intervals, or medians, shown with bootstrap ranges.',
    ],
    example:
      'Selecting Conversion tests sessions that placed an order (12.99% vs. 12.28%); selecting Gross Revenue compares dollar order values across orders.',
    relatedTerms: ['pp_vs_pct', 'bootstrap'],
  },
  input_hypothesis_group_by: {
    id: 'input_hypothesis_group_by',
    title: 'Grouping column',
    summary:
      'Pick the dimension that splits your data into the groups you want to compare.',
    keyPoints: [
      'Calendar columns (Month, Quarter) run a before/after comparison—useful to check if a metric moved, not a randomized A/B test.',
      'Segment or campaign columns compare categories directly and reveal whether apparent winners survive sample-size adjustment.',
    ],
    example:
      'Group by Month (Oct vs. Nov) to check the conversion dip, or Group by Campaign (All groups) to inspect all 18 campaigns at once.',
    diagram: 'before_after_vs_ab',
    relatedTerms: ['before_after_vs_ab', 'bh_fdr'],
  },
  input_comparison_scope: {
    id: 'input_comparison_scope',
    title: 'Two groups vs. all groups',
    summary:
      'Compare one focused pair (A vs. B) or scan every group against the overall average with protection against lucky flukes.',
    keyPoints: [
      'Use Two groups when you have a specific comparison in mind beforehand.',
      'Use All groups when scanning a leaderboard so multiple-comparisons adjustment and small-sample rates guard against chasing noise.',
    ],
    example:
      'Scanning all 18 NovaCart campaigns shows 0 of 18 survive multiple-comparisons adjustment even though Alumni Pilot sits at 22.2% raw.',
    relatedTerms: ['bh_fdr', 'eb_shrinkage', 'funnel_plot'],
  },
  input_alpha: {
    id: 'input_alpha',
    title: 'False-alarm threshold (α)',
    summary:
      'Sets how strict the test is before calling a difference clear—0.05 means accepting a 5% false-alarm rate when nothing truly changed.',
    keyPoints: [
      '0.05 (95% confidence interval) is the standard default for everyday business decisions.',
      'Use 0.01 (99% CI) for costly or irreversible decisions; 0.10 (90% CI) only for early directional screening.',
    ],
    example:
      'Changing α from 0.05 to 0.01 widens the Oct vs. Nov conversion interval further around zero, demanding stronger proof before acting.',
    relatedTerms: ['alpha', 'p_value', 'confidence_interval'],
  },
  input_regression_outcome: {
    id: 'input_regression_outcome',
    title: 'Outcome (Y)',
    summary:
      'The business result you want to understand—each row in the model represents one unit at this metric’s grain (order or session).',
    keyPoints: [
      'Numeric outcomes (like Net Margin per order) fit a linear model reported in dollars per unit change.',
      'Yes/no outcomes (like Converted) fit a logistic model and only allow predictors recorded at the same grain.',
    ],
    example:
      'Choosing Net Margin models all 7,634 NovaCart orders to see how promo usage relates to profit per order.',
    relatedTerms: ['ols', 'adjusted_association'],
  },
  input_model_family: {
    id: 'input_model_family',
    title: 'Model family (Linear vs. Logistic)',
    summary:
      'Automatically matched to your outcome: Linear (OLS) for numbers like dollars, Logistic (Logit) for yes/no events like conversion.',
    keyPoints: [
      'Linear (OLS) coefficients read directly in outcome units (for example, dollars of net margin per order).',
      'Logistic (Logit) models stay bounded between 0% and 100% probability and report log-odds coefficients.',
    ],
    example:
      'Net Margin automatically picks Linear (OLS), giving dollar estimates like −$41.41 per order for SAVE20.',
    relatedTerms: ['ols', 'r_squared', 'breusch_pagan'],
  },
  input_predictors: {
    id: 'input_predictors',
    title: 'Primary predictors (drivers)',
    summary:
      'The factors whose link to the outcome you want to measure—shown both raw (unadjusted) and after adding your confounder controls.',
    keyPoints: [
      'Keep this focused on the lever you care about (such as promo usage or channel) so the Naive vs. Adjusted plot stays easy to read.',
      'Check the overlap score (VIF): predictors that move tightly together inflate uncertainty.',
    ],
    example:
      'Selecting Promo Code alone in Primary Predictors compares the raw +$6.47/order gap directly against the tier-adjusted −$41.41/order estimate.',
    diagram: 'driver_vs_confounder',
    relatedTerms: ['driver', 'confounder', 'vif'],
  },
  input_ts_metric: {
    id: 'input_ts_metric',
    title: 'Time-series metric',
    summary:
      'Choose which operational or revenue metric to track over time for weekly rhythm, sudden breaks, and short-term projections.',
    keyPoints: [
      'Operational metrics like checkout latency often reveal sudden release breaks before revenue moves.',
      'Revenue and conversion series blend customer demand with calendar rhythms.',
    ],
    example:
      'Selecting Checkout Latency (ms) on mobile isolates the +170 ms step on 2026-08-12.',
    diagram: 'changepoint',
    relatedTerms: ['changepoint', 'stl'],
  },
  input_ts_freq: {
    id: 'input_ts_freq',
    title: 'Frequency (Daily vs. Weekly)',
    summary:
      'Daily view pinpoints the exact date of a break and models day-of-week rhythm; weekly view smooths noisy low-volume metrics.',
    keyPoints: [
      'Use Daily when you have enough volume each day and want to match a break to a specific deployment date.',
      'Switch to Weekly when daily counts are sparse so day-to-day noise does not drown out the trend.',
    ],
    example:
      'Daily mobile latency pinpoints 2026-08-12 directly; weekly aggregation smooths the curve into 52 points.',
    relatedTerms: ['stl', 'changepoint'],
  },
  input_ts_horizon: {
    id: 'input_ts_horizon',
    title: 'Forecast horizon',
    summary:
      'How many future days or weeks to project ahead—longer horizons widen the uncertainty band rapidly.',
    keyPoints: [
      'With 12 months of history, short-term forecasts (14–30 days) reflect recent levels and weekly rhythm, not annual holiday cycles.',
      'Watch the 80% and 95% shaded ranges as much as the center line.',
    ],
    example:
      'A 30-day horizon projects NovaCart mobile latency near 986 ms with widening 80% and 95% prediction intervals.',
    relatedTerms: ['forecast_interval', 'ets'],
  },
  input_ts_device: {
    id: 'input_ts_device',
    title: 'Segmenting by device',
    summary:
      'Isolating a single device stops a localized issue (like a mobile regression) from getting diluted by healthy desktop traffic.',
    keyPoints: [
      'A change limited to mobile can look half as large—or disappear—when averaged across all devices.',
      'Comparing an affected segment against an unaffected control (mobile vs. desktop) strengthens the case that an event mattered.',
    ],
    example:
      'Filtering to mobile reveals the +170 ms (+20.8%) latency step on 2026-08-12, whereas desktop shows no shift.',
    diagram: 'changepoint',
    relatedTerms: ['changepoint', 'evidence_levels'],
  },
  input_trim_slider: {
    id: 'input_trim_slider',
    title: 'Tail trim sensitivity',
    summary:
      'Temporarily sets aside an equal percentage from the top and bottom extremes to test how fragile the raw average is.',
    keyPoints: [
      'Use trimming as a stress test—if a 1% trim slashes the mean, a handful of extreme rows are steering your headline.',
      'Do not report a trimmed mean as actual revenue; instead split wholesale and retail segments.',
    ],
    example:
      'Moving the slider from 0% to 5% on NovaCart gross revenue drops the mean from $131.78 to $111.60, showing how strongly 6 wholesale orders pull the raw average.',
    diagram: 'mean_vs_median',
    relatedTerms: ['trimmed_mean', 'median_vs_mean', 'skewness'],
  },
} as const satisfies Record<string, Omit<ConceptEntry, 'id'> & { id: string }>;

export type ConceptId = keyof typeof CONCEPTS;

export const CONCEPT_IDS = Object.keys(CONCEPTS) as ConceptId[];

export function getConceptEntry(id: ConceptId): ConceptEntry {
  return CONCEPTS[id];
}
