export interface GlossaryEntry {
  id: TermId;
  /** Plain-language display label preferred in the UI. */
  label: string;
  /** Exactly one plain sentence with no statistical jargon. */
  plain: string;
  /** Why this concept matters for a business decision here. */
  why: string;
  /** Concrete example anchored to live NovaCart figures. */
  example: string;
  /** Formal statistical name, shown in small print inside the popover. */
  technical?: string;
}

export const GLOSSARY = {
  p_value: {
    id: 'p_value',
    label: 'p-value',
    plain:
      'How often random luck alone would produce a gap at least this big if nothing truly changed.',
    why: 'A high number means the apparent move could easily be everyday noise rather than a real shift in customer behavior.',
    example:
      'NovaCart conversion moved from 12.99% in Oct to 12.28% in Nov (−0.71 pp, −5.5%), with p = 0.31—meaning if nothing had changed, a gap at least this big would appear about 31% of the time.',
    technical: 'Two-sided null-hypothesis p-value',
  },
  confidence_interval: {
    id: 'confidence_interval',
    label: 'Confidence interval',
    plain:
      'The plausible range for the true underlying number given how much data you collected.',
    why: 'Wide ranges warn you that a headline figure is uncertain; narrow ranges tell you the estimate is pinned down.',
    example:
      'Alumni Pilot converted 22.2% of 18 sessions, but its 95% confidence interval spans 9.0% to 45.2%—too wide to declare a winner.',
    technical: '95% confidence interval (CI)',
  },
  interval_change_vs_level: {
    id: 'interval_change_vs_level',
    label: 'Interval on a change vs. a level',
    plain:
      'Measuring uncertainty on the month-to-month difference rather than on a single month’s booked total.',
    why: 'You already observed every dollar booked last month; the decision question is whether the underlying pace actually moved.',
    example:
      'NovaCart booked $66.3k in Nov vs. $74.1k in Oct (−10.5%); putting the interval on the change shows whether the pace truly fell or stayed within normal month-to-month swing.',
    technical: 'Difference-parameter confidence interval vs. level interval',
  },
  pp_vs_pct: {
    id: 'pp_vs_pct',
    label: 'Percentage points vs. percent',
    plain:
      'Percentage points (pp) subtract two rates directly, while percent (%) measures the relative drop or gain.',
    why: 'Saying "conversion fell 5.5%" can sound alarming when the rate moved by less than one percentage point; showing both prevents misreading.',
    example:
      'Moving from 12.99% to 12.28% is a −0.71 pp change, which equals a −5.5% relative drop.',
    technical: 'Absolute rate difference (pp) vs. relative lift (%)',
  },
  mde: {
    id: 'mde',
    label: 'Minimum detectable change (MDE)',
    plain:
      'The smallest real change your current traffic volume can reliably spot without mistaking it for noise.',
    why: 'If a change you care about is smaller than this threshold, a non-significant test does not prove nothing happened—you simply lack enough volume.',
    example:
      'At ~4,500 sessions per month (accounting for repeat customers), NovaCart can reliably detect a conversion shift of 2.08 pp (16.0% relative) or larger, not a 0.71 pp wobble.',
    technical: 'Minimum Detectable Effect (80% power, α = 0.05)',
  },
  power: {
    id: 'power',
    label: 'Statistical power',
    plain:
      'The chance that a test will catch a real change of a chosen target size instead of missing it.',
    why: 'Planning for 80% power before you run a comparison tells you how many sessions or orders you need before expecting a clear answer. The figure shown is power at your action threshold.',
    example:
      'Comparing Oct (4,620 sessions) and Nov (4,480 sessions) gives about 80% power at a 2 pp shift, but very low power to spot a 0.7 pp dip.',
    technical: 'Statistical power (1 − β) at a target effect size',
  },
  tost: {
    id: 'tost',
    label: 'Smallest change worth acting on',
    plain:
      'A practical boundary you set so a test can prove a move is too tiny to matter, not just "not proven."',
    why: 'A high p-value only says "we cannot tell"; testing against your action threshold lets you confirm when a metric is genuinely flat.',
    example:
      'With a 0.50 pp action threshold on conversion, a 95% interval of [−0.20 pp, +0.15 pp] proves no meaningful change, whereas [−2.10 pp, +0.63 pp] stays inconclusive.',
    technical: 'Two One-Sided Tests (TOST) equivalence bound',
  },
  verdicts: {
    id: 'verdicts',
    label: 'Three-state verdict',
    plain:
      'Separating results into Clear change, Inconclusive, or No meaningful change instead of a blunt pass/fail.',
    why: 'Calling an inconclusive result "noise" hides real risks when traffic is small; separating "too noisy to tell" from "proven small" keeps decisions honest.',
    example:
      'NovaCart’s −0.71 pp Nov conversion dip has a 95% CI of [−2.10 pp, +0.63 pp], which spans both zero and a meaningful drop—so it is Inconclusive, not proof that nothing changed.',
    technical: 'Interval-based equivalence & superiority verdict',
  },
  wilson_interval: {
    id: 'wilson_interval',
    label: 'Rate confidence interval',
    plain:
      'A reliable way to put a plausible range around a percentage even when sample sizes are small or rates are near 0% or 100%.',
    why: 'Textbook symmetric error bars can dip below 0% or look artificially narrow on small campaigns; this interval stays honest at every sample size.',
    example:
      'Alumni Pilot’s 4 of 18 conversions (22.2%) gets an asymmetric 95% Wilson interval of [9.0%, 45.2%], showing how wide the uncertainty really is.',
    technical: 'Wilson score confidence interval',
  },
  bootstrap: {
    id: 'bootstrap',
    label: 'Bootstrap resampling',
    plain:
      'Estimating uncertainty by repeatedly re-drawing random samples from your own data instead of assuming a textbook bell curve.',
    why: 'Business metrics like revenue and order value are heavily skewed, so resampling gives a much more trustworthy range than formulas built for bell curves.',
    example:
      'Resampling NovaCart’s Oct and Nov sessions 5,000 times produces the [−2.10 pp, +0.63 pp] interval around the −0.71 pp conversion difference.',
    technical: 'Non-parametric bootstrap confidence interval',
  },
  bh_fdr: {
    id: 'bh_fdr',
    label: 'Multiple-comparisons adjustment',
    plain:
      'Raising the bar when you scan many groups at once so lucky flukes do not get promoted as real winners.',
    why: 'If you test 18 campaigns at a 5% false-alarm rate, pure luck will usually hand you one "winner" even when every campaign is identical.',
    example:
      'Across all 18 NovaCart campaigns, 0 of 18 survive multiple-comparisons adjustment at q < 0.05 (the smallest adjusted q-value is 0.265 for Win-Back Series).',
    technical: 'Benjamini–Hochberg False Discovery Rate (BH-FDR / q-value)',
  },
  eb_shrinkage: {
    id: 'eb_shrinkage',
    label: 'Small-sample adjusted rate',
    plain:
      'Pulling a noisy low-volume rate toward the typical rate until it earns enough volume to stand on its own.',
    why: 'A campaign with 18 clicks can jump to #1 on a single lucky afternoon; adjusting for sample size stops you from shifting budget into a fluke.',
    example:
      'Alumni Pilot converted 4 of 18 sessions (22.2%, raw rank #1). Pulling it toward the 13.85% typical rate moves it to 14.2% (rank #7), while 205-session Win-Back Series barely budges.',
    technical: 'Empirical-Bayes (Beta-Binomial) shrinkage',
  },
  kitagawa: {
    id: 'kitagawa',
    label: 'Rate vs. mix breakdown',
    plain:
      'Splitting a change in an overall rate into "each group got better or worse" versus "traffic shifted between groups."',
    why: 'An overall metric can drop even when every single team or channel improved, simply because more traffic arrived from a lower-converting source.',
    example:
      'NovaCart overall conversion moved −0.39 pp from Q2 (13.06%) to Q3 (12.67%): conversion rose in all 6 channels (rate effect +0.59 pp), while a surge in Paid Social traffic shifted the total down (mix effect −0.98 pp).',
    technical: 'Kitagawa rate–mix decomposition',
  },
  simpsons_paradox: {
    id: 'simpsons_paradox',
    label: "Simpson's paradox",
    plain:
      'A reversal where every subgroup moves in one direction, yet the combined total moves in the opposite direction.',
    why: 'Looking only at the rollup KPI makes a healthy channel portfolio look broken when the mix of traffic shifts.',
    example:
      'In Q3, conversion rose in all 6 NovaCart channels, yet overall conversion fell from 13.06% to 12.67% because Paid Social grew from 11.8% to 25.6% of sessions.',
    technical: "Simpson's paradox (aggregation reversal)",
  },
  confounder: {
    id: 'confounder',
    label: 'Confounder',
    plain:
      'A background factor that influences both who gets the lever and the outcome (a common cause), so comparisons are skewed unless you hold it steady.',
    why: 'If you do not account for who used a feature or promo, you can credit the feature for value those customers already brought.',
    example:
      'Customer tier confounds SAVE20: VIP buyers use the code on 64.4% of orders vs. 6.0% for Standard buyers, so SAVE20 orders show +$6.47/order before adjustment but are associated with lower margin within the same tier.',
    technical: 'Confounding variable',
  },
  driver: {
    id: 'driver',
    label: 'Driver',
    plain:
      'A lever or factor you suspect actually moves the business metric you care about.',
    why: 'Separating the lever you want to evaluate (driver) from background customer traits (confounders) keeps your model focused on an actionable question.',
    example:
      'In the promo model, SAVE20 usage is the driver under review, while customer tier and tenure are background controls.',
    technical: 'Primary predictor / exposure variable',
  },
  mediator: {
    id: 'mediator',
    label: 'Mediator',
    plain:
      'An intermediate step that sits along the chain between your action and the final outcome.',
    why: 'Controlling for a step caused by your action blocks part of the very effect you are trying to measure.',
    example:
      'If a faster checkout boosts order value because shoppers add a second item, controlling for items-per-order would hide the checkout speed benefit.',
    technical: 'Post-treatment mediating variable',
  },
  collider: {
    id: 'collider',
    label: 'Collider',
    plain:
      'A result affected by both your action and the outcome (or something that drives the outcome); filtering or controlling on it creates fake patterns.',
    why: 'Restricting an analysis to a downstream milestone (such as "completed orders only") can distort comparisons between groups.',
    example:
      'Modeling net margin only among buyers conditions on having purchased; a promo can change who buys in the first place.',
    technical: 'Collider variable (selection / conditioning bias)',
  },
  adjusted_association: {
    id: 'adjusted_association',
    label: 'Adjusted association vs. causal effect',
    plain:
      'The link that remains after holding known background factors steady—still observational, not proof of cause and effect.',
    why: 'Adjusting removes known bias like customer tier, but unmeasured factors can still lurk; only a randomized test proves a causal effect.',
    example:
      'After holding tier and tenure constant, SAVE20 is associated with $41.41 lower net margin per order (vs. +$6.47 raw)—strong reason to run a randomized holdout.',
    technical: 'Covariate-adjusted regression association',
  },
  vif: {
    id: 'vif',
    label: 'Overlap warning (VIF)',
    plain:
      'A score showing whether two predictors move so tightly together that the model cannot separate their individual roles.',
    why: 'Values of 5 or higher mean overlapping predictors are making individual estimates shaky and wide.',
    example:
      'In NovaCart’s promo model, all VIFs stay below 5 (promo = 1.51, tenure = 2.31, tier[VIP] = 3.49), so the controls do not destabilize the promo estimate.',
    technical: 'Variance Inflation Factor (VIF)',
  },
  cooks_distance: {
    id: 'cooks_distance',
    label: 'Influential-row check',
    plain:
      'A check for whether a handful of extreme rows are single-handedly steering the model’s slope.',
    why: 'If six huge orders can swing a regression estimate by tens of dollars, the average pattern does not describe typical customers.',
    example:
      'NovaCart’s 6 wholesale orders (up to $12,600 each) have far more leverage on dollar models than typical ~$92 retail orders.',
    technical: "Cook's distance (regression influence)",
  },
  r_squared: {
    id: 'r_squared',
    label: 'Share of variation explained (R²)',
    plain:
      'What fraction of the up-and-down spread in the outcome is captured by the variables in your model.',
    why: 'Low values are normal in customer-level data—they mean individual orders vary a lot, not that an association is fake—while high values mean tight prediction.',
    example:
      'NovaCart’s promo + tenure + tier model explains 11.4% (R² = 0.114) of order-to-order net margin variation across 7,634 orders.',
    technical: 'Coefficient of determination (R²)',
  },
  roc_auc: {
    id: 'roc_auc',
    label: 'Classification ranking score (ROC AUC)',
    plain:
      'The chance the model ranks a random converter above a random non-converter; 0.50 equals a coin flip.',
    why: 'For yes/no outcomes like conversion, it measures how well the model separates the two outcomes without choosing an arbitrary cutoff.',
    example:
      'When modeling NovaCart session conversion (0/1) with logistic regression, ROC AUC replaces R² to show how cleanly the predictors separate buyers from non-buyers.',
    technical: 'Area Under the Receiver Operating Characteristic Curve (ROC AUC)',
  },
  median_vs_mean: {
    id: 'median_vs_mean',
    label: 'Median vs. mean',
    plain:
      'The median is the typical middle order, while the mean divides total dollars by order count and gets pulled by rare giants.',
    why: 'For skewed money metrics, the mean tracks total revenue per order while the median tracks what a normal customer actually spends.',
    example:
      'In Q3, NovaCart’s mean order value jumped +17.6% ($127.77 → $150.31) from 6 wholesale orders, while the median fell −4.0% ($93.30 → $89.60).',
    technical: '50th percentile (median) vs. arithmetic mean',
  },
  skewness: {
    id: 'skewness',
    label: 'Skewness',
    plain:
      'How lopsided a distribution is when a long tail of big numbers stretches out to one side.',
    why: 'Heavy positive skew (above ~2) means averages can move dramatically on just a few huge rows while typical customers barely change.',
    example:
      'Q3 order values have skewness γ₁ = 18.4 (full-year 31.5) because 6 wholesale orders up to $12,600 sit far above typical ~$92 retail baskets.',
    technical: 'Fisher sample skewness (γ₁)',
  },
  outlier_fences: {
    id: 'outlier_fences',
    label: 'Outlier fences',
    plain:
      'Cutoff lines used to flag unusually high or low rows compared with the middle half of the data.',
    why: 'Classic symmetric fences over-flag normal high-end orders on skewed money data, so flagged rows should be inspected as segments rather than blindly deleted.',
    example:
      'On full-year NovaCart revenue, the classic 1.5×IQR fence flags 533 orders—far more than the 6 true wholesale whale orders.',
    technical: 'Tukey 1.5×IQR fence / skew-adjusted boxplot fence',
  },
  qq_plot: {
    id: 'qq_plot',
    label: 'Normal Q-Q plot',
    plain:
      'A visual check comparing your actual data against a textbook bell curve—straight dots mean bell-shaped, curved dots mean heavy tails.',
    why: 'Seeing a sharp upward bend warns you not to trust bell-curve averages or standard-deviation rules of thumb.',
    example:
      'NovaCart gross revenue bends sharply upward at the right edge of its Q-Q plot, revealing the extreme wholesale tail.',
    technical: 'Quantile–Quantile (Q-Q) diagnostic plot',
  },
  stl: {
    id: 'stl',
    label: 'Trend & seasonality split',
    plain:
      'Peeling a time series into its slow direction, repeating calendar rhythm, and leftover day-to-day noise.',
    why: "Removing predictable weekly swings lets sudden breaks stand out cleanly instead of hiding behind weekend dips. STL's trend spreads a sudden step over several weeks; the break date comes from the changepoint test.",
    example:
      'Splitting NovaCart’s 365 days of mobile checkout latency removes a strong weekly pattern (seasonal strength 0.76) so the August jump stands out.',
    technical: 'STL (Seasonal-Trend decomposition using Loess)',
  },
  changepoint: {
    id: 'changepoint',
    label: 'Changepoint',
    plain:
      'A specific date when a metric abruptly shifts to a new sustained level rather than drifting gradually.',
    why: 'Pinpointing the exact date lets teams match a metric break to a release, outage, or policy change.',
    example:
      'Mobile checkout latency jumped +170 ms (+20.8%, p = 0.001) on 2026-08-12 and stayed elevated afterward, while desktop stayed flat.',
    technical: 'Structural level-shift changepoint',
  },
  cusum: {
    id: 'cusum',
    label: 'Running-sum shift detector',
    plain:
      'Tracking the cumulative pile-up of above- or below-average days to catch the exact moment a metric steps to a new level.',
    why: 'A single noisy day averages out, but a sustained step causes the running total to peak sharply right at the break date.',
    example:
      'The running-sum test flags 2026-08-12 on mobile checkout latency (p = 0.001) with zero false alarms on desktop.',
    technical: 'CUSUM (Cumulative Sum) changepoint test',
  },
  forecast_interval: {
    id: 'forecast_interval',
    label: 'Forecast range (80% / 95% PI)',
    plain:
      'The shaded corridor where future daily or weekly readings are expected to land if recent patterns hold.',
    why: 'A single forecast line creates false precision; wider bands further out remind you how quickly uncertainty grows.',
    example:
      'NovaCart’s 30-day mobile latency forecast centers near 986 ms with widening 80% and 95% prediction bands—and assumes no new unmodeled outage.',
    technical: '80% and 95% prediction intervals (PI)',
  },
  before_after_vs_ab: {
    id: 'before_after_vs_ab',
    label: 'Before/after vs. randomized A/B test',
    plain:
      'Comparing two calendar periods mixes your change with seasonality and outside events, whereas a randomized A/B split isolates the change at the same time.',
    why: 'Treating October vs. November like an A/B experiment can blame a release for a calendar-length or traffic-mix shift.',
    example:
      'Oct vs. Nov conversion (12.99% vs. 12.28%) is a before/after comparison across a 31-day and 30-day month—not a randomized split.',
    technical: 'Observational pre/post comparison vs. randomized controlled experiment',
  },
  evidence_levels: {
    id: 'evidence_levels',
    label: 'Evidence level',
    plain:
      'A tag telling you how strongly the data design supports cause-and-effect, from a simple snapshot up to a randomized test.',
    why: 'Not all numbers carry the same weight: a descriptive pattern invites investigation, while a randomized test justifies rolling out a change.',
    example:
      'NovaCart’s SAVE20 regression carries an Adjusted association badge (controls for tier and tenure, not randomized), so it recommends a holdout test.',
    technical: 'Causal evidence hierarchy (Descriptive → Adjusted → Quasi-experimental → Randomized)',
  },
  alpha: {
    id: 'alpha',
    label: 'False-alarm threshold (α)',
    plain:
      'The maximum risk you accept of crying wolf when nothing actually changed (commonly 5%, or 0.05).',
    why: 'Lower values like 0.01 require stronger proof before acting, reducing false alarms at the cost of needing more data.',
    example:
      'At α = 0.05, NovaCart’s Oct vs. Nov p = 0.308 is well above the cutoff, so the test does not call the dip a clear change.',
    technical: 'Type I error rate / significance level (α)',
  },
  effect_size: {
    id: 'effect_size',
    label: 'Standardized effect size',
    plain:
      'A unit-free score measuring how big a gap is relative to the typical spread in the data.',
    why: 'With huge traffic, a tiny difference can be statistically clear yet commercially irrelevant; checking practical size prevents chasing pennies.',
    example:
      'NovaCart’s Oct vs. Nov conversion gap has Cohen’s h = −0.021, far below the 0.20 "small" benchmark.',
    technical: "Cohen's h (rates), Cohen's d (means), or rank-biserial r",
  },
  trimmed_mean: {
    id: 'trimmed_mean',
    label: 'Trimmed mean',
    plain:
      'An average computed after slicing off an equal sliver of the smallest and largest values as a sensitivity check.',
    why: 'If removing 1%–5% of extremes moves the average sharply, you know a handful of outliers are driving the headline number.',
    example:
      'Trimming 5% from each tail of NovaCart order values pulls the mean from $131.78 down to $111.60—closer to the $92.18 median.',
    technical: 'Symmetric α-trimmed mean',
  },
  kurtosis: {
    id: 'kurtosis',
    label: 'Tail heaviness (kurtosis)',
    plain:
      'How often extreme spikes happen compared with a normal bell curve (0 matches a bell curve; large positive numbers mean extreme spikes).',
    why: 'Heavy tails make standard averages and textbook confidence intervals unreliable unless you use robust methods.',
    example:
      'NovaCart gross revenue has excess kurtosis above 1,100 because 6 wholesale orders sit over 100× above the typical basket.',
    technical: 'Fisher excess kurtosis',
  },
  kde: {
    id: 'kde',
    label: 'Smoothed density curve (KDE)',
    plain:
      'A smooth curve tracing the shape of a histogram so you can spot peaks and long tails without depending on bar widths.',
    why: 'It makes multi-modal or skewed shapes easier to read alongside raw histogram counts.',
    example:
      'The smoothed curve on NovaCart order values peaks sharply below $100 and trails off into a long right tail.',
    technical: 'Kernel Density Estimate (KDE)',
  },
  funnel_plot: {
    id: 'funnel_plot',
    label: 'Funnel plot',
    plain:
      'A scatter chart plotting each group’s rate against its sample size, with funnel-shaped bands showing normal chance spread.',
    why: 'Small groups naturally bounce widely on the left while large groups tighten on the right—points inside the funnel are consistent with chance.',
    example:
      'On NovaCart’s campaign funnel plot, Alumni Pilot (n = 18, 22.2%) sits squarely inside the 95% funnel band, showing it is not an outlier.',
    technical: 'Binomial control-limit funnel plot (95% & 99.8% limits)',
  },
  ols: {
    id: 'ols',
    label: 'Controlled regression (OLS / Logit)',
    plain:
      'A model that estimates how one factor relates to an outcome while holding other chosen variables steady.',
    why: 'It lets you compare apples to apples—such as VIP promo buyers against VIP non-promo buyers—rather than lumping everyone together.',
    example:
      'Ordinary least squares (OLS) predicts dollar net margin per order; logistic regression (Logit) predicts 0/1 outcomes like conversion.',
    technical: 'Ordinary Least Squares (OLS) / Logistic regression',
  },
  breusch_pagan: {
    id: 'breusch_pagan',
    label: 'Unequal-spread check',
    plain:
      'A check for whether prediction errors bounce more wildly for high values than low values, triggering safer error bars when they do.',
    why: 'Dollar metrics almost always vary more on large orders; switching to robust error bars keeps confidence intervals honest.',
    example:
      'When NovaCart’s order-margin model detects unequal spread, Stat Lab automatically uses heteroskedasticity-robust (HC3) standard errors.',
    technical: 'Breusch–Pagan test & HC3 robust standard errors',
  },
  ets: {
    id: 'ets',
    label: 'Exponential smoothing forecast (ETS)',
    plain:
      'A short-term forecasting method that weights recent days more heavily than older days while carrying forward weekly patterns.',
    why: 'It adapts quickly to recent level shifts without needing years of history, though it cannot capture annual seasonality from 12 months of data.',
    example:
      'Forecasting NovaCart’s daily mobile latency 30 days ahead projects the post-August ~986 ms level forward.',
    technical: 'Error–Trend–Seasonal (ETS) state-space model',
  },
  residuals: {
    id: 'residuals',
    label: 'Residuals',
    plain:
      'The leftover gaps between what actually happened and what the model predicted.',
    why: 'If leftovers show a clear curve, fan shape, or sudden jump, the model is missing something important in the data.',
    example:
      'Checking residuals against fitted values in the promo model shows whether spread grows with order size or a few huge orders dominate.',
    technical: 'Model residuals (observed − fitted)',
  },
  lorenz_curve: {
    id: 'lorenz_curve',
    label: 'Lorenz curve',
    plain:
      'A cumulative curve showing what share of total revenue or volume is held by the smallest X% of orders or customers.',
    why: 'The farther the curve bows below the 45° equality line, the more your totals depend on a thin slice of top accounts—warning you not to rely on a single average.',
    example:
      'On NovaCart gross revenue, the curve bows sharply at the top right: the top 0.1% of orders (8 orders) hold 6.02% of revenue, and the top 1% (77 orders) hold 10.3%.',
    technical: 'Lorenz concentration curve',
  },
  gini_coefficient: {
    id: 'gini_coefficient',
    label: 'Gini coefficient',
    plain:
      'A 0-to-1 concentration score summarizing how unevenly total value is spread across orders or customers.',
    why: '0 means every order is identical and 1 means a single order holds everything; higher values warn that a few big accounts carry disproportionate weight.',
    example:
      'NovaCart full-year gross revenue has a Gini coefficient of 0.445 across 7,634 orders, reflecting everyday retail spread plus 6 large wholesale orders.',
    technical: 'Gini index of concentration',
  },
  medcouple: {
    id: 'medcouple',
    label: 'Skew-aware outlier fences (medcouple)',
    plain:
      'Outlier cutoffs that automatically widen the upper fence when data is naturally lopsided instead of assuming a symmetric bell curve.',
    why: 'Classic symmetric 1.5×IQR fences over-flag hundreds of normal high-end orders on skewed money data; skew-aware fences keep flags focused on genuinely extreme rows.',
    example:
      'On NovaCart gross revenue (medcouple 0.31), the skew-aware fence flags 86 orders above $541 instead of 533 under the classic 1.5×IQR rule.',
    technical: 'Medcouple (MC) skew-adjusted boxplot fence (Hubert & Vandervieren)',
  },
  lognormal_qq_plot: {
    id: 'lognormal_qq_plot',
    label: 'Log-normal Q-Q plot',
    plain:
      'A visual check comparing the logarithm of positive values against a bell curve so extreme orders stay on screen without clipping.',
    why: 'Money metrics naturally multiply rather than add; checking them on a log scale reveals whether typical orders follow a smooth pattern while keeping rare whales visible.',
    example:
      'NovaCart’s log-normal Q-Q plot shows all 7,634 orders with 0 clipped points, whereas the linear normal Q-Q plot must clip the 6 wholesale orders above its y-axis.',
    technical: 'Log-normal Quantile–Quantile (Q-Q) diagnostic plot',
  },
  top_tail_trimming: {
    id: 'top_tail_trimming',
    label: 'Top-tail trimming',
    plain:
      'Temporarily setting aside only the largest 0.1%–5% of values (never small orders) to test how heavily the upper tail pulls the mean.',
    why: 'It is a robustness check, not an alternative revenue metric: if removing 0.1% of rows moves the average sharply, split that segment instead of reporting a trimmed revenue figure.',
    example:
      'Removing the top 0.1% (8 orders) of NovaCart gross revenue drops the mean from $131.78 to $123.98 while the median stays at $92.18, confirming the 6 wholesale orders steer the mean.',
    technical: 'One-sided upper-tail trimming sensitivity check',
  },
  level_shift: {
    id: 'level_shift',
    label: 'Level shift',
    plain:
      'A sustained step up or down in a metric’s baseline starting on a specific date, measured after holding weekly rhythm and gradual trend steady.',
    why: 'Estimating and removing the step before smoothing stops a sharp release break from smearing backward into earlier weeks and puts a confidence interval on the jump.',
    example:
      'NovaCart mobile checkout latency stepped up by +169 ms (95% CI [+164 ms, +173 ms]) on 2026-08-12 after controlling for day-of-week and trend.',
    technical: 'Step-intervention level shift (OLS with Newey–West HAC standard errors)',
  },
  rolling_origin_backtest: {
    id: 'rolling_origin_backtest',
    label: 'Rolling-origin backtest',
    plain:
      'Testing a forecast on past history by repeatedly pretending it is an earlier date, forecasting ahead, and counting how often actuals land inside the bands.',
    why: 'If a "95%" prediction band only catches 70% of real future days in backtests, the live forecast range is too narrow and should be read cautiously.',
    example:
      'Across 6 rolling 30-day origins on NovaCart mobile latency, the 80% prediction band covered 71.7% of held-out days and the 95% band covered 90.6%.',
    technical: 'Out-of-sample rolling-origin empirical prediction-interval coverage',
  },
  residual_spread: {
    id: 'residual_spread',
    label: 'Residual spread',
    plain:
      'How widely day-to-day leftovers bounce around the trend and weekly pattern, and whether that noisiness grew or shrank after a shift.',
    why: 'Even if the average looks calm, rising spread means customer experience became more erratic and forecast intervals need to widen.',
    example:
      'NovaCart mobile latency residuals stayed stable after the August step (SD ratio 1.10×, p = 0.71), showing a clean upward shift without extra day-to-day jitter.',
    technical: 'Residual dispersion / variance-change check (Brown–Forsythe block bootstrap)',
  },
  p75_p95: {
    id: 'p75_p95',
    label: 'Tail percentiles (p75 / p95)',
    plain:
      'The value that 75% (p75) or 95% (p95) of observations fall below, showing what slower or heavier-tail experiences look like.',
    why: 'Averages can mask painful slowdowns for the slowest 5% of shoppers; tracking p75 and p95 checks whether a regression hit typical visits, tail visits, or both.',
    example:
      'After 2026-08-12, NovaCart mobile checkout latency stepped up by ~+169 ms across the mean, p75, and p95 (with p95 forecasting near 1,062 ms), showing a broad slowdown rather than isolated spikes.',
    technical: '75th and 95th empirical percentiles',
  },
  sign_test: {
    id: 'sign_test',
    label: 'Sign test',
    plain:
      'A count of how many groups moved in the same direction, asking how often pure coin-flip luck would produce a streak that one-sided.',
    why: 'Even when no single channel clears sampling noise on its own, seeing every channel move together flags a broad pattern unlikely by chance.',
    example:
      'All 6 NovaCart channels rose from Q2 to Q3; the two-sided sign test gives p = 0.031 (a 3.1% chance of 6-for-6 in one direction by luck alone).',
    technical: 'Exact two-sided binomial sign test',
  },
  cmh_test: {
    id: 'cmh_test',
    label: 'Stratified rate test (CMH)',
    plain:
      'A test that combines conversion changes inside every channel into one overall check while holding channel traffic mix fixed.',
    why: 'Unlike the sign test (which only counts up vs. down), this test weighs how large each channel’s change and traffic volume are—removing Simpson’s mix distortion.',
    example:
      'Across NovaCart’s 6 channels from Q2 to Q3, the stratified CMH test gives p = 0.127 (common odds ratio 1.05): rates nudged up across channels, but the combined size is not yet clear of noise.',
    technical: 'Cochran–Mantel–Haenszel (CMH) stratified 2×2 test',
  },
  credible_interval: {
    id: 'credible_interval',
    label: 'Credible interval',
    plain:
      'The plausible range for a group’s true underlying rate or value after blending its own data with the typical performance of its peer group.',
    why: 'When comparing campaigns with uneven traffic, less data means an estimate is pulled harder toward its group—and usually carries a wider range—so a lucky small sample is not mistaken for a proven winner.',
    example:
      'Alumni Pilot converted 4 of 18 sessions (22.2% raw), but the model pulls it to 14.8%, 95% credible interval 12.0–18.0% — the same as its Referral siblings; rank range 2–13 means it cannot be separated from its peers.',
    technical: '95% empirical-Bayes / hierarchical posterior credible interval',
  },
  difference_in_differences: {
    id: 'difference_in_differences',
    label: 'Difference-in-differences',
    plain:
      'How much one segment changed after a dated event, minus how much a comparable segment changed over the same weeks.',
    why: 'Subtracting the comparison segment’s change removes seasonality and shocks that hit both segments, so the remaining gap is the part tied to the event—provided the two segments were moving together beforehand.',
    example:
      'After Aug 12, NovaCart mobile checkout latency rose 170 ms while desktop moved −1.2 ms, a difference-in-differences of +172 ms (95% CI +165 to +178 ms).',
    technical: 'Difference-in-differences (DiD) on weekly treated-minus-control gaps',
  },
  parallel_trends: {
    id: 'parallel_trends',
    label: 'Parallel trends',
    plain:
      'The assumption that, without the event, the treated and comparison segments would have kept moving together.',
    why: 'If the segments were already drifting apart before the event, the before/after gap mixes the event with that drift, and the estimate cannot be read as the event’s impact.',
    example:
      'In the 8 weeks before Aug 12, the mobile-minus-desktop latency gap moved +0.01 ms per week (p = 0.99): no sign the two devices were drifting apart.',
    technical: 'Parallel-trends assumption; pre-period slope t-test on the gap',
  },
  event_study: {
    id: 'event_study',
    label: 'Event study',
    plain:
      'A week-by-week view of the gap between the two segments, compared with the last week before the event.',
    why: 'Weeks before the event should sit near zero; a pattern there is an early warning that the comparison is not fair, and weeks after show whether the impact appeared at once and lasted.',
    example:
      'For NovaCart mobile vs desktop latency, the 7 pre-event weeks stay within ±9.2 ms of week −1, then the gap jumps by about +164 ms in the first week after Aug 12 and stays there.',
    technical: 'Event-study leads and lags relative to period −1',
  },
  cluster_robust_se: {
    id: 'cluster_robust_se',
    label: 'Week-clustered standard error',
    plain:
      'An uncertainty estimate that treats each week, not each visit, as one independent piece of evidence.',
    why: 'Visits in the same week share outages, promotions and traffic swings, so counting every visit separately makes the result look far more certain than it is.',
    example:
      'The Aug 12 latency estimate uses 16 weekly gaps (15 degrees of freedom), giving a standard error of 3.03 ms instead of treating about 16,700 sessions as independent.',
    technical: 'Cluster-robust standard error across relative-week bins, t(G − 1)',
  },
} as const satisfies Record<string, Omit<GlossaryEntry, 'id'> & { id: string }>;

export type TermId = keyof typeof GLOSSARY;

export const GLOSSARY_IDS = Object.keys(GLOSSARY) as TermId[];

export function getGlossaryEntry(id: TermId): GlossaryEntry {
  return GLOSSARY[id];
}
