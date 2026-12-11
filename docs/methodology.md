# Statistical methodology

How the statistics in StatLens BI are computed, as shipped. The statistics live in `backend/app/services/` as pure
functions (arrays or DataFrames in, dataclasses or dicts out; no FastAPI imports), and every random step uses a seeded
`numpy.random.Generator` (`SEED = 20261203`).

**How often is each method wrong?** The [validation harness](validation/README.md) simulates data with a known truth,
runs the production functions on it and counts the errors. Each section below lists its rows from the committed full run
([`validation/results.json`](validation/results.json), also shown on the app's **Methods** page):
**84 of 95 guarantees within target, 7 borderline, 4 outside**, plus 10 contrast cases (10 showed the problem). Run of 2026-12-10 at `3b015e769e`.

A **guarantee** row must land in its target band; **borderline** means it does so only with the Monte Carlo allowance
(2 standard errors); a **contrast** row is a deliberately naive variant that is *expected* to miss.

Contents: [Verdicts](#1-verdicts-did-it-change) · [Rates](#2-rates-wilson-and-newcombe-intervals) ·
[Means](#3-means-welch-and-cluster-robust-t) · [Medians and ranks](#4-medians-and-ranks) ·
[Power and MDE](#5-power-and-minimum-detectable-effect) · [BH-FDR](#6-multiple-testing-benjamini-hochberg) ·
[Explore](#7-explore-scan-and-insights) · [Shrinkage](#8-small-sample-shrinkage) ·
[Rate vs mix](#9-kitagawa-rate-vs-mix-decomposition) · [Regression](#10-naive-vs-adjusted-regression) ·
[Event Impact](#11-event-impact-difference-in-differences) · [Changepoints](#12-stl-and-cusum-changepoints) ·
[Forecast and expected range](#13-forecast-and-expected-range-band) · [Distributions](#14-distribution-diagnostics) ·
[Dashboard rules](#15-dashboard-kpi-tiles-economics-and-blindspot-rules)

---

## 1. Verdicts: "did it change?"

**Code:** `services/inference.py` (`verdict()`, `tost_proportions()`, `tost_means()`, `tost_normal()`)

Every comparison answers about the **change** with one of four states, read from the reported 95% interval and the
smallest change worth acting on (the threshold, $\delta$):

| State | Rule |
|---|---|
| No meaningful change | the interval lies strictly inside $\pm\delta$ (TOST at 2.5% per side) |
| Clear change | otherwise, the interval excludes 0 |
| Inconclusive | neither: the data cannot separate "nothing" from "something that matters" |
| Insufficient data | too little data to test |

When an interval both excludes 0 and fits inside $\pm\delta$, *no meaningful change* wins: a real change smaller than
the one worth acting on is not worth acting on. Default thresholds: conversion 0.5 pp; sessions, revenue and net profit
5% per day; average order value and Stat Lab gross revenue per order $5; checkout latency 25 ms (Event Impact). Other
Stat Lab metrics, such as net margin, have no default. Without a threshold
there is no TOST and the state is never *no meaningful change*.

Each answer also carries an **evidence level** (descriptive, adjusted association, quasi-experimental, randomized), and
the wording follows it: only a randomized assignment may use causal verbs.

<details>
<summary><b>Verdict rows</b>: 6 pass, 0 borderline, 0 fail</summary>

| Row | Scenario | Metric | Measured | Target | Result |
|---|---|---|---|---|---|
| `verdict-null-nmc` | Rates, threshold 2 pp, n = 7,200 per group, no true change: share called 'No meaningful change' | detection | 96.4% | ≥ 90.0% | pass |
| `verdict-null-false-clear` | Rates, threshold 2 pp, n = 7,200 per group, no true change: share wrongly called 'Clear change' | false positives | 3.6% | ≤ 5.0% | pass |
| `verdict-edge-false-equivalence` | Rates, threshold 2 pp, n = 7,200 per group, change exactly at the threshold: share wrongly called 'No meaningful change' | false positives | 3.0% | ≤ 5.0% | pass |
| `verdict-big-clear` | Rates, threshold 2 pp, n = 7,200 per group, true change twice the threshold: share called 'Clear change' | detection | 100.0% | ≥ 95.0% | pass |
| `verdict-mean-null-nmc` | Means (Welch t), threshold 0.5 SD, n = 128 per group, no true change: share called 'No meaningful change' | detection | 96.2% | ≥ 90.0% | pass |
| `verdict-mean-big-clear` | Means (Welch t), threshold 0.5 SD, n = 128 per group, true change 1 SD: share called 'Clear change' | detection | 100.0% | ≥ 95.0% | pass |

</details>

## 2. Rates: Wilson and Newcombe intervals

**Code:** `services/hypothesis.py` (`wilson_bounds()`, `run_hypothesis_test()`); `services/inference.py`
(`proportion_difference()`, `cluster_ratio_difference()`)

**One rate** gets a Wilson (1927) score interval, which neither overshoots $[0, 1]$ nor collapses at small $n$:

$$\frac{\hat p + \frac{z^2}{2n} \pm z\sqrt{\frac{\hat p(1-\hat p)}{n} + \frac{z^2}{4n^2}}}{1 + \frac{z^2}{n}}$$

**A difference of two rates** gets Newcombe's (1998) hybrid score interval, built from the two Wilson intervals
$(l_A, u_A)$ and $(l_B, u_B)$:

$$d - \sqrt{(\hat p_B - l_B)^2 + (u_A - \hat p_A)^2} \;\le\; p_B - p_A \;\le\; d + \sqrt{(u_B - \hat p_B)^2 + (\hat p_A - l_A)^2}$$

The p-value and TOST invert that same interval, so $p < 0.05$ exactly when the 95% interval excludes 0.

**Repeat customers** are not independent sessions. The Stat Lab clusters NovaCart by `customer_id` (anonymous sessions
count alone; uploads can name an id column) and switches to a delta-method (linearized) cluster-robust standard error
over the union of clusters, referred to $t_{G-1}$. The KPI tile keeps the Newcombe interval and shrinks both months'
counts by the clustering design effect (floored at 1). Fewer than 30 clusters is flagged as approximate.

<details>
<summary><b>Rate rows</b>: 13 pass, 0 borderline, 0 fail, 2 contrast</summary>

| Row | Scenario | Metric | Measured | Target | Result |
|---|---|---|---|---|---|
| `prop-null-fpr` | No true difference: 8% vs 8%, n = 2,000 per group | false positives | 5.1% | 4.0% to 6.0% | pass |
| `prop-null-cov` | No true difference: 8% vs 8%, n = 2,000 per group | coverage | 94.9% | 94.0% to 96.0% | pass |
| `prop-null-rare-fpr` | No true difference, rare event: 3% vs 3%, n = 300 per group | false positives | 4.0% | 4.0% to 6.0% | pass |
| `prop-null-rare-cov` | No true difference, rare event: 3% vs 3%, n = 300 per group | coverage | 96.0% | 94.0% to 96.0% | pass |
| `prop-alt-cov` | True difference +2 pp: 8% vs 10%, n = 2,000 per group | coverage | 95.1% | 93.0% to 97.0% | pass |
| `prop-power-1` | Power curve: 10% baseline, +1 pp, n = 3,000 per group | power | 23.4% | 19.4% to 29.4% | pass |
| `prop-power-1.5` | Power curve: 10% baseline, +1.5 pp, n = 3,000 per group | power | 45.3% | 41.7% to 51.7% | pass |
| `prop-power-2` | Power curve: 10% baseline, +2 pp, n = 3,000 per group | power | 70.3% | 64.8% to 74.8% | pass |
| `prop-power-2.5` | Power curve: 10% baseline, +2.5 pp, n = 3,000 per group | power | 86.8% | 81.6% to 91.6% | pass |
| `clus-prop-fpr` | Customers assigned whole to one group, ICC 0.2, no true difference (cluster-robust) | false positives | 5.3% | 4.0% to 6.0% | pass |
| `clus-prop-cov` | Customers assigned whole to one group, ICC 0.2, no true difference (cluster-robust) | coverage | 94.7% | 94.0% to 96.0% | pass |
| `clus-prop-naive-fpr` | Customers assigned whole to one group, ICC 0.2, no true difference (clusters ignored) | false positives | 10.0% | ≥ 8.0% | contrast |
| `clus-prop-naive-cov` | Customers assigned whole to one group, ICC 0.2, no true difference (clusters ignored) | coverage | 90.0% | ≤ 92.0% | contrast |
| `clus-prop-crossed-fpr` | Same 200 customers in both periods, ICC 0.2, no true difference | false positives | 4.5% | 4.0% to 6.0% | pass |
| `clus-prop-crossed-cov` | Same 200 customers in both periods, ICC 0.2, no true difference | coverage | 95.5% | 94.0% to 96.0% | pass |

</details>

## 3. Means: Welch and cluster-robust t

**Code:** `services/inference.py` (`welch_mean_difference()`, `cluster_ratio_difference()`, `bca_mean()`)

Continuous metrics compare means with **Welch's t** (unequal variances, Satterthwaite df), or with the cluster-robust
$t_{G-1}$ above when rows cluster. No pre-test picks the method; median and rank comparisons are explicit choices.

An earlier version used a BCa bootstrap interval for money differences. The harness showed it rejected a true null too
often on skewed order values (7.4% lognormal, 9.1% Pareto): a bootstrap of a heavy-tailed mean is too narrow in exactly
the samples whose mean is far from the truth. Welch divides by the standard error of the same sample, which offsets
that. So: **differences of means use t intervals**. Each group's own mean gets a BCa interval when rows are
independent, and a cluster-robust one when they cluster (NovaCart's two-group tests always do). The histogram of
resampled differences is an illustration, not the source of the interval or p-value.

**Known miss:** with very unequal groups of skewed values (40 vs 400, 50 vs 1,000) the small group's skew no longer
cancels, and the false-positive rate is 9-11%. Skewness corrections were tried and rejected (they damaged balanced
groups). The app adds a caution when the larger group is at least 3 times the smaller, skewness exceeds 2 and the
smaller group is under both 25 × skewness² and 200.

<details>
<summary><b>Mean rows</b>: 17 pass, 1 borderline, 4 fail, 2 contrast</summary>

| Row | Scenario | Metric | Measured | Target | Result |
|---|---|---|---|---|---|
| `welch-normal-fpr` | Normal data, no true difference, n = 100 per group | false positives | 4.9% | 4.0% to 6.0% | pass |
| `welch-normal-cov` | Normal data, no true difference, n = 100 per group | coverage | 95.1% | 94.0% to 96.0% | pass |
| `welch-lognormal-fpr` | Order-value-like lognormal (sigma 1.0, skew 6), no true difference, n = 200 per group | false positives | 4.7% | 4.0% to 6.0% | pass |
| `welch-lognormal-cov` | Order-value-like lognormal (sigma 1.0, skew 6), no true difference, n = 200 per group | coverage | 95.3% | 94.0% to 96.0% | pass |
| `welch-lognormal-alt-cov` | Lognormal, true mean difference +$7.33 (22% higher), n = 300 per group | coverage | 94.8% | 93.0% to 97.0% | pass |
| `welch-pareto-fpr` | Pareto tail (index 2.5, infinite 3rd moment), no true difference, n = 500 per group | false positives | 4.2% | 4.0% to 6.0% | pass |
| `welch-pareto-cov` | Pareto tail (index 2.5, infinite 3rd moment), no true difference, n = 500 per group | coverage | 95.8% | 94.0% to 96.0% | pass |
| `welch-pareto-alt-cov` | Pareto tail (index 2.5), true mean difference +25%, n = 500 per group | coverage | 95.3% | 93.0% to 97.0% | pass |
| `welch-power-0.15` | Power curve: normal data, shift 0.15 SD, n = 150 per group | power | 25.2% | 20.4% to 30.4% | pass |
| `welch-power-0.25` | Power curve: normal data, shift 0.25 SD, n = 150 per group | power | 57.2% | 52.9% to 62.9% | pass |
| `welch-power-0.35` | Power curve: normal data, shift 0.35 SD, n = 150 per group | power | 84.9% | 80.6% to 90.6% | pass |
| `welch-power-0.45` | Power curve: normal data, shift 0.45 SD, n = 150 per group | power | 96.9% | ≥ 92.3% | pass |
| `welch-pareto-large-fpr` | Pareto tail (index 2.5), no true difference, n = 2,000 per group | false positives | 4.7% | 4.0% to 6.0% | pass |
| `welch-pareto-large-cov` | Pareto tail (index 2.5), no true difference, n = 2,000 per group | coverage | 95.3% | 94.0% to 96.0% | pass |
| `welch-lognormal-unbal-fpr` | Order-value-like lognormal (sigma 1.0), no true difference, n = 40 vs 400 | false positives | 8.6% | 4.0% to 6.0% | **fail** |
| `welch-lognormal-unbal-cov` | Order-value-like lognormal (sigma 1.0), no true difference, n = 40 vs 400 | coverage | 91.4% | 94.0% to 96.0% | **fail** |
| `welch-pareto-unbal-fpr` | Pareto tail (index 2.5), no true difference, n = 50 vs 1,000 | false positives | 11.2% | 4.0% to 6.0% | **fail** |
| `welch-pareto-unbal-cov` | Pareto tail (index 2.5), no true difference, n = 50 vs 1,000 | coverage | 88.8% | 94.0% to 96.0% | **fail** |
| `bcamean-lognormal` | Lognormal order values (sigma 0.9), n = 300 | coverage | 92.9% | 93.0% to 97.0% | **borderline** |
| `bcamean-pareto` | Pareto-tailed order values (index 3), n = 500 | coverage | 93.5% | 93.0% to 97.0% | pass |
| `clus-mean-fpr` | Customers assigned whole to one group, ICC 0.3, no true difference (cluster-robust) | false positives | 5.3% | 4.0% to 6.0% | pass |
| `clus-mean-cov` | Customers assigned whole to one group, ICC 0.3, no true difference (cluster-robust) | coverage | 94.7% | 94.0% to 96.0% | pass |
| `clus-mean-naive-fpr` | Customers assigned whole to one group, ICC 0.3, no true difference (clusters ignored) | false positives | 13.7% | ≥ 8.0% | contrast |
| `clus-mean-naive-cov` | Customers assigned whole to one group, ICC 0.3, no true difference (clusters ignored) | coverage | 86.3% | ≤ 92.0% | contrast |

</details>

## 4. Medians and ranks

**Code:** `services/inference.py` (`quantile_difference()`); `services/hypothesis.py` (`_rank_biserial_inference()`)

- **Median difference:** seeded percentile bootstrap (5,000 resamples in the app); p-value and TOST invert the same
  distribution. Group medians use distribution-free order-statistic intervals. The bootstrap treats rows as independent
  and says so.
- **Mann-Whitney:** asks whether one group tends to be larger, not whether medians differ. The effect is the
  rank-biserial correlation, with a Brunner-Munzel / DeLong interval and p-value that do not assume equal spreads.

<details>
<summary><b>Median and rank rows</b>: 12 pass, 0 borderline, 0 fail</summary>

| Row | Scenario | Metric | Measured | Target | Result |
|---|---|---|---|---|---|
| `median-lognormal-fpr` | Lognormal, no true difference, n = 200 per group | false positives | 4.7% | 4.0% to 6.0% | pass |
| `median-lognormal-cov` | Lognormal, no true difference, n = 200 per group | coverage | 95.2% | 94.0% to 96.0% | pass |
| `median-lognormal-alt-cov` | Lognormal, true median difference +$4.45, n = 300 per group | coverage | 95.2% | 93.0% to 97.0% | pass |
| `mw-null-fpr` | Identical lognormal groups, n = 100 per group | false positives | 5.1% | 4.0% to 6.0% | pass |
| `mw-null-cov` | Identical lognormal groups, n = 100 per group | coverage | 94.9% | 94.0% to 96.0% | pass |
| `mw-unequal-spread-fpr` | Same center, spread 1 vs 3 (P(B > A) = 0.5), n = 60 per group | false positives | 4.6% | 4.0% to 6.0% | pass |
| `mw-unequal-spread-cov` | Same center, spread 1 vs 3 (P(B > A) = 0.5), n = 60 per group | coverage | 95.4% | 94.0% to 96.0% | pass |
| `mw-alt-cov` | Lognormal shift, true rank-biserial r = 0.168, n = 150 per group | coverage | 94.3% | 93.0% to 97.0% | pass |
| `mw-power-0.15` | Power curve: normal data, shift 0.15 SD, n = 150 per group | power | 25.7% | ≥ 13.4% | pass |
| `mw-power-0.25` | Power curve: normal data, shift 0.25 SD, n = 150 per group | power | 57.5% | ≥ 45.9% | pass |
| `mw-power-0.35` | Power curve: normal data, shift 0.35 SD, n = 150 per group | power | 84.2% | ≥ 73.6% | pass |
| `mw-power-0.45` | Power curve: normal data, shift 0.45 SD, n = 150 per group | power | 96.5% | ≥ 85.3% | pass |

</details>

## 5. Power and minimum detectable effect

**Code:** `services/inference.py` (`proportion_mde()`, `mean_mde()`, `proportion_power()`, `mean_power()`,
`sample_size()`)

The app reports **no observed power** (it only restates the p-value). It reports:

- the **minimum detectable effect** at 80% power, two-sided, for this volume;
- **power to detect the threshold**, and the sample size per group needed for 80%.

Rates use the Fleiss normal approximation, means the Welch normal approximation. With clustering, each group's size is
divided by its design effect (never less than 1). Measured power against theory appears in the *power* rows of sections
2 to 4.

## 6. Multiple testing: Benjamini-Hochberg

**Code:** `services/hypothesis.py` (`bh_fdr()`)

With $m$ tests and ordered p-values $p_{(i)}$,

$$q_{(i)} = \min_{j \ge i}\; \min\!\left(\frac{m}{j}\,p_{(j)},\, 1\right)$$

A finding is significant when $q < 0.05$. This controls the expected share of false discoveries for independent or
positively dependent tests. It is used by the campaign comparison (each campaign against the pooled rate, exact binomial
test), the all-groups Stat Lab scan, Explore, What changed and the session budget.

<details>
<summary><b>FDR rows</b>: 2 pass, 0 borderline, 0 fail</summary>

| Row | Scenario | Metric | Measured | Target | Result |
|---|---|---|---|---|---|
| `bh-independent` | 100 independent z-tests, 70 null / 30 shifted by 3 | false discoveries | 3.5% | ≤ 5.0% | pass |
| `bh-correlated` | 100 equicorrelated z-tests (rho = 0.5), 70 null / 30 shifted by 3 | false discoveries | 3.0% | ≤ 5.0% | pass |

</details>

## 7. Explore scan and insights

**Code:** `services/insights_explore.py`, `insights_what_changed.py`, `insights_root_cause.py`; `routers/insights.py`

**Explore** tests a list of candidates in four families (rate vs mix, segment difference, level shift, adjusted
association), then applies **one BH-FDR pass over all of them**. On NovaCart the list is chosen by hand: rate vs mix
by dimension, order value and margin across the window, each campaign's conversion against the other campaigns'
(customer-clustered standard error, since customers return through several campaigns), level shifts in latency and
daily metrics, and the promo association. On uploads it is built from the eligible columns. A raw "clear change" that does not
survive the pass is reported as inconclusive. Slices under 30 rows are greyed out, shown with a shrunk estimate and
never counted as significant. Findings are ordered by significance, then dollars per month at stake (only some
findings can be priced; campaign findings cannot), then standardized effect. The `explore-fdr-*` rows below exercise
the segment-against-rest scan that uploads use, not NovaCart's candidate list.

**Level-shift scan** (sup-t). For every split date at least 30 days from either edge, fit

$$y_t = a + b\,t + \text{day-of-week} + d\cdot\mathbb 1[t \ge k] + e_t$$

and take the largest $|t|$ for $d$ over all $k$. The p-value comes from running the identical scan on 999 seeded AR(1)
noise series (coefficient estimated from the step model's residuals), so it pays for the search over dates, for trend and
for autocorrelation. The effect and interval come from the same regression with Newey-West errors; that interval ignores
the search.

**What changed** ranks the movements inside one comparison window only. **Root cause** runs the decomposition of section 9
over every eligible dimension. The **session budget** applies BH-FDR across everything you tested in a browser session;
it is an advisory guard against p-hacking, not an access control.

<details>
<summary><b>Scan rows</b>: 7 pass, 1 borderline, 0 fail</summary>

| Row | Scenario | Metric | Measured | Target | Result |
|---|---|---|---|---|---|
| `cp-scan-flat-fa` | No break: flat level, weekly pattern, independent noise, 180 days | false positives | 3.0% | ≤ 6.0% | pass |
| `cp-scan-trend-fa` | No break: steady upward drift of 2 SD in total, 180 days | false positives | 3.8% | ≤ 6.0% | pass |
| `cp-scan-ar1-fa` | No break: autocorrelated noise (AR(1), phi = 0.5), 180 days | false positives | 3.6% | ≤ 6.0% | pass |
| `cp-scan-step1.5-det` | Planted step of 1.5 SD at day 100 of 180, dated within 7 days | detection | 95.5% | ≥ 80.0% | pass |
| `cp-scan-step3-det` | Planted step of 3 SD at day 100 of 180, dated within 7 days | detection | 100.0% | ≥ 80.0% | pass |
| `explore-fdr-rate` | 40 segments of 800 sessions; 8 differ by +/-4 pp (10% base rate) | false discoveries | 4.0% | ≤ 5.0% | pass |
| `explore-fdr-mean` | 40 segments of 800 rows; 8 differ by +/-0.17 SD (numeric metric) | false discoveries | 3.9% | ≤ 5.0% | pass |
| `explore-fdr-global-null` | Pure noise: 40 identical segments, share of scans that report anything | false positives | 5.3% | ≤ 5.0% | **borderline** |

</details>

## 8. Small-sample shrinkage

**Code:** `services/modeling.py` (`eb_beta_binomial_shrink()`); `services/inference.py` (`hierarchical_shrinkage()`)

Small campaigns top raw leaderboards by luck. Two estimators pull them back:

1. **Portfolio-wide Beta-Binomial** (the Blindspot card and the headline "rank 1 → 7"): $k_i \sim \text{Bin}(n_i, p_i)$,
   $p_i \sim \text{Beta}(\alpha, \beta)$ fitted by marginal maximum likelihood; the shrunk rate is
   $(k_i + \hat\alpha)/(n_i + \hat\alpha + \hat\beta)$. Funnel limits are drawn at 95% and 99.8% around the pooled rate.
2. **Two-level, campaigns within channels** (the campaigns card): on $y_i = \text{logit}\frac{k_i + 0.5}{n_i + 1}$,
   $y_i = \mu + u_{\text{channel}} + v_i + e_i$ with $u \sim N(0, \omega^2)$, $v \sim N(0, \tau^2)$. $\omega$ is the REML
   estimate; $\tau$ maximizes the **penalized REML** $\ell_{\text{REML}} + \log\tau$ (Chung et al. 2013), because plain
   REML puts $\tau$ on 0 whenever campaigns vary no more than their noise, which would erase every campaign's own signal.
   Intervals are credible intervals; rank intervals come from 4,000 joint posterior draws. Uncertainty in $\tau$ and
   $\omega$ is not propagated, so intervals are slightly narrow.

Revenue per session multiplies the adjusted conversion rate by an order value shrunk toward the channel's. The harness
has no rows for the shrinkage estimators; they are covered by unit tests (`tests/test_stats_modeling.py`,
`tests/test_stats_inference.py`).

## 9. Kitagawa rate-vs-mix decomposition

**Code:** `services/modeling.py` (`kitagawa_decomposition()`); `services/inference.py` (`rate_mix_breakdown()`,
`sign_test()`, `cochran_mantel_haenszel()`)

With segment shares $s_i$ and rates $r_i$ in periods $A$ and $B$ (Kitagawa 1955):

$$R_B - R_A = \underbrace{\sum_i (r_{iB} - r_{iA})\,\tfrac{s_{iA} + s_{iB}}{2}}_{\text{rate effect}} + \underbrace{\sum_i (s_{iB} - s_{iA})\,\tfrac{r_{iA} + r_{iB}}{2}}_{\text{mix effect}}$$

**Simpson's paradox** is flagged when every segment present in both periods moved the same way and the total moved the
opposite way. The identity itself has no uncertainty, so the card adds percentile bootstrap intervals (2,000 resamples,
sessions independent) for each effect, a sign test on how many channels rose and a Cochran-Mantel-Haenszel test on the
pooled within-channel change. "All six rose" and "by how much" are different claims.

<details>
<summary><b>Simpson detector rows</b>: 4 pass, 0 borderline, 0 fail</summary>

| Row | Scenario | Metric | Measured | Target | Result |
|---|---|---|---|---|---|
| `simpson-planted` | Planted: all 6 channels +25% while traffic moves to weak channels (overall 5.09% to 4.55%), 60,000 sessions per quarter | detection | 94.8% | ≥ 80.0% | pass |
| `simpson-none-mix` | Not planted: no channel changed, only the traffic mix moved | false positives | 1.5% | ≤ 5.0% | pass |
| `simpson-none-rise` | Not planted: all 6 channels +25% and the mix unchanged (the total rises too) | false positives | 0.0% | ≤ 5.0% | pass |
| `simpson-none-mixed` | Not planted: 3 channels up 25%, 3 down 20%, mix shifted | false positives | 0.0% | ≤ 5.0% | pass |

</details>

## 10. Naive vs. adjusted regression

**Code:** `services/modeling.py` (`naive_vs_adjusted()`)

Fits `outcome ~ predictors` and `outcome ~ predictors + controls` on the same complete rows (OLS or logit). Categorical
inputs are dummy-coded by hand, never through formula strings, so uploaded column names are safe.

- **Standard errors (OLS):** customer-clustered (CR1) for NovaCart's per-order outcomes; otherwise HC3 when
  Breusch-Pagan rejects constant variance. Session-level outcomes are not clustered. Logit uses classical errors.
- **Diagnostics:** VIF (limit 5, GVIF for factors), the treatment's own VIF, E-value (VanderWeele & Ding), Cook's
  distance, and refits (Huber, without wholesale, per exposed customer) as sensitivity rows.
- **Warnings:** a control measured after the treatment (mediator or collider), and effects too large to be plausible.

The result is worded as an **adjusted association**: it holds the listed controls equal and nothing else.

<details>
<summary><b>Driver rows</b>: 4 pass, 0 borderline, 0 fail, 3 contrast</summary>

| Row | Scenario | Metric | Measured | Target | Result |
|---|---|---|---|---|---|
| `driver-confounded-adj-cov` | Confounded: true effect -2, x drives treatment and outcome, n = 1,500 (adjusted) | coverage | 95.2% | 93.0% to 97.0% | pass |
| `driver-confounded-naive-cov` | Confounded: true effect -2, x drives treatment and outcome, n = 1,500 (naive) | coverage | 0.0% | ≤ 50.0% | contrast |
| `driver-null-adj-fpr` | Confounded, true effect 0, n = 1,500 (adjusted) | false positives | 4.5% | 4.0% to 6.0% | pass |
| `driver-null-naive-fpr` | Confounded, true effect 0, n = 1,500 (naive) | false positives | 100.0% | ≥ 50.0% | contrast |
| `driver-hetero-adj-cov` | Confounded, true effect -2, noise grows with \|x\| (non-constant variance) | coverage | 96.7% | 93.0% to 97.0% | pass |
| `driver-clustered-adj-cov` | Customer-level treatment, repeat orders, ICC 0.3, true effect -2 (clustered by customer) | coverage | 94.7% | 93.0% to 97.0% | pass |
| `driver-clustered-ignored-cov` | Customer-level treatment, repeat orders, ICC 0.3, true effect -2 (clusters ignored) | coverage | 82.1% | ≤ 92.0% | contrast |

</details>

## 11. Event Impact: difference-in-differences

**Code:** `services/did.py` (`weekly_cells()`, `estimate_did()`)

For a dated event, a treated and a control segment. Days are binned into weeks counted from the event date (so no week
straddles it), each week gives a treated-minus-control gap, and the effect is the mean gap after minus the mean gap
before. Weeks are the clusters ($G$ of them), so a shock both groups share within a week cancels.

$$\widehat{\text{ATT}} = \bar g_{\text{post}} - \bar g_{\text{pre}}, \qquad \text{SE} = \sqrt{\frac{s^2_{\text{pre}}}{n_{\text{pre}}} + \frac{s^2_{\text{post}}}{n_{\text{post}}}}$$

| Window | Degrees of freedom | Serial correlation |
|---|---|---|
| $G \ge 12$ weeks | $G - 1$ | SE widened by an AR(1) factor, $\rho = \text{clip}(r_1 + 1.5/G,\ 0,\ 0.8)$; never narrows |
| $G < 12$, equal weeks before and after | $G - 2$ | none: too few weeks to estimate it |
| $G < 12$, unequal | Welch-Satterthwaite | none |

Shown with it: an event study (each week against the last pre-event week), a pre-trend slope test, the control group's
own change, and dollars per month at stake where revenue is computable (never an invented latency-to-revenue
elasticity).

**Improved, target not met.** When AR(1) noise (φ = 0.5) is part of the weekly gaps, widening cuts false positives from
8.7% to about 6.5% at 8 + 8 weeks, still above the 4-6% band. If the *whole* gap series is AR(1), it only goes from 23%
to 14%. Windows under 12 weeks have no correction (about 18% at 4 + 4 in that extreme case), and very lopsided windows
over-reject. A non-parallel trend breaks the method outright (see the contrast rows); the pre-trend check catches large
drifts more reliably than small ones.

<details>
<summary><b>Event Impact rows</b>: 7 pass, 4 borderline, 0 fail, 2 contrast</summary>

| Row | Scenario | Metric | Measured | Target | Result |
|---|---|---|---|---|---|
| `did-null-fpr` | No event effect, parallel trends, 8 weeks before and after | false positives | 3.4% | 4.0% to 6.0% | **borderline** |
| `did-null-cov` | No event effect, parallel trends, 8 weeks before and after | coverage | 96.6% | 94.0% to 96.0% | **borderline** |
| `did-null-ar1-fpr` | No event effect, parallel trends, weekly noise autocorrelated (AR(1), phi = 0.5), 8 + 8 weeks | false positives | 6.5% | 4.0% to 6.0% | **borderline** |
| `did-null-ar1-cov` | No event effect, parallel trends, weekly noise autocorrelated (AR(1), phi = 0.5), 8 + 8 weeks | coverage | 93.5% | 94.0% to 96.0% | **borderline** |
| `did-null-short-fpr` | No event effect, parallel trends, only 3 weeks before and after | false positives | 4.0% | 4.0% to 6.0% | pass |
| `did-null-short-cov` | No event effect, parallel trends, only 3 weeks before and after | coverage | 96.0% | 94.0% to 96.0% | pass |
| `did-effect-cov` | Planted event effect +10 (10% of baseline), parallel trends, 8 + 8 weeks | coverage | 96.0% | 93.0% to 97.0% | pass |
| `did-effect-power` | Planted event effect +10, parallel trends, 8 + 8 weeks | power | 81.5% | 80.1% to 94.1% | pass |
| `did-trend-1-fpr` | No event effect, but the treated arm drifts 1 per week (1% of baseline) against control, 8 + 8 weeks | false positives | 54.6% | ≥ 50.0% | contrast |
| `did-trend-1-pretest` | Treated arm drifts 1 per week against control, 8 weeks before the event: share where the pre-trend check fails | power | 16.2% | 7.9% to 21.9% | pass |
| `did-trend-3-fpr` | No event effect, but the treated arm drifts 3 per week (3% of baseline) against control, 8 + 8 weeks | false positives | 96.9% | ≥ 50.0% | contrast |
| `did-trend-3-pretest` | Treated arm drifts 3 per week against control, 8 weeks before the event: share where the pre-trend check fails | power | 75.3% | 69.4% to 83.4% | pass |
| `did-parallel-pretest-fpr` | Parallel trends, 8 weeks before the event: share where the pre-trend check fails | false positives | 5.0% | 4.0% to 6.0% | pass |

</details>

## 12. STL and CUSUM changepoints

**Code:** `services/timeseries.py` (`stl_decompose()`, `cusum_changepoints()`, `_step_beats_line()`, `_trend_step()`,
`analyze_timeseries()`); `services/blindspots.py` (`latency_shifts()`)

1. **STL** (Cleveland et al. 1990), additive, non-robust: robust weighting would let the trend bend around an abrupt
   step and hide it. Daily data use period 7, weekly data period 4.
2. **CUSUM with binary segmentation** on the deseasonalized series, $S_k = \sum_{i \le k}(x_i - \bar x)$, up to three
   shifts. Each tested split lies at least 14 days (6 weeks) from its segment's ends and is checked by a **block
   permutation test** (999 permutations, blocks of 7 days or 4 weeks); acceptance needs $p \le 0.01$, a shift of at
   least one noise standard deviation, and step 3.
3. **Is it a step, or a slope?** A candidate is accepted if either test passes:
   - a two-level step alone beats a straight line: $n \log(\text{SSE}_{\text{line}} / \text{SSE}_{\text{step}}) > 1.5\log n$;
   - **nested line + step test**, for a step riding on a trend: $y = a + bt + d\,\mathbb 1[t \ge k]$ must beat
     $y = a + bt$ by more than $3.5 \log n$ (supremum over $k$, after dividing out positive residual autocorrelation) and
     beat a quadratic by $3 \log n$, so a bend is less likely to read as a step.
4. Shifts accepted by the first of those tests are re-dated by least squares between their neighbours (which can move
   one to within 3 periods of an end or another shift). Shifts only the nested test found keep their date.
5. **Whole-series check:** a **moving-block bootstrap** (999 resamples, block length from the AR(1) coefficient) must
   also give $p \le 0.01$, or every shift is dropped. Its p-value is the one reported for the first shift. Fewer than
   8 blocks is reported as tentative.

**Magnitude:** the difference of the two segment means, except for a step only the nested test found, which is sized
**net of the slope**.

**The size shown on the Time Series tab** comes from one further regression with a trend, seasonal indicators and a
step at each detected date (Newey-West errors). The headline gives the first step and its 95% interval, which
ignores that the date was searched for; the steps are then removed and STL is rerun, so the trend line does not smear
the jump. **Change in spread** is tested separately: a moving-block bootstrap CUSUM of the residuals' absolute
deviations from their median, flagged at $p \le 0.01$ unless too few blocks fit. Neither has a harness row.

**Limits:** the worst case found is autocorrelation and trend *together*: AR(1) noise (φ = 0.5) on a straight drift of
2 SD over 180 days, with no break, raises a false alarm on about **24-29%** of series, although either alone is within
target (rows below). This is not a harness row. The [validation notes](validation/README.md#known-limits-of-the-simulations)
record 24-27%; rerunning the harness's own series generator (`detector_checks._series(trend_sd=2.0, phi=0.5)` with
`_stl_cusum_shifts`, seeded by `rep_rng("adhoc-cp-stl-trend-ar1", r)`, 2,000 replicates) gave 29.1%. Thresholds were
also calibrated on 180 days only. Curved drifts and short straight drifts can raise false alarms above
6%, steps running against the drift are mostly missed, and a shift accepted by the first test on a drifting series still
includes the drift. See [known limits of the simulations](validation/README.md#known-limits-of-the-simulations).

<details>
<summary><b>Changepoint rows (STL + CUSUM)</b>: 7 pass, 0 borderline, 0 fail</summary>

| Row | Scenario | Metric | Measured | Target | Result |
|---|---|---|---|---|---|
| `cp-stl-flat-fa` | No break: flat level, weekly pattern, independent noise, 180 days | false positives | 0.0% | ≤ 6.0% | pass |
| `cp-stl-trend-fa` | No break: steady upward drift of 2 SD in total, 180 days | false positives | 4.4% | ≤ 6.0% | pass |
| `cp-stl-ar1-fa` | No break: autocorrelated noise (AR(1), phi = 0.5), 180 days | false positives | 0.6% | ≤ 6.0% | pass |
| `cp-stl-step1.5-det` | Planted step of 1.5 SD at day 100 of 180, dated within 7 days | detection | 97.6% | ≥ 80.0% | pass |
| `cp-stl-step3-det` | Planted step of 3 SD at day 100 of 180, dated within 7 days | detection | 100.0% | ≥ 80.0% | pass |
| `cp-stl-trend-step1.5-det` | Planted step of 1.5 SD at day 100 of 180 on a steady drift of 2 SD, dated within 7 days | detection | 86.4% | ≥ 70.0% | pass |
| `cp-stl-trend-step3-det` | Planted step of 3 SD at day 100 of 180 on a steady drift of 4 SD, dated within 7 days | detection | 100.0% | ≥ 87.0% | pass |

</details>

## 13. Forecast and expected-range band

**Code:** `services/timeseries.py` (`forecast()`); `services/viz_trend.py` (`compute_expected_range()`)

**Forecast:** exponential smoothing (statsmodels ETS, additive error), choosing damped trend or none by AICc, weekly
seasonality on daily data, fitted on the segment after the last changepoint, with analytic 80% and 95% prediction
intervals and a rolling-origin backtest that reports how often they actually held. Twelve months of data cannot model
annual or holiday seasonality.

**Expected range** (trend card): a 95% t prediction interval from the trailing months; money and counts are compared
per calendar day. It assumes a steady level, so a trending metric falls outside it more often than 5% (contrast row).

<details>
<summary><b>Forecast and band rows</b>: 5 pass, 1 borderline, 0 fail, 1 contrast</summary>

| Row | Scenario | Metric | Measured | Target | Result |
|---|---|---|---|---|---|
| `band-rate` | Monthly conversion %, steady level with random month-to-month noise (30 months) | coverage | 94.9% | 93.0% to 97.0% | pass |
| `band-flow` | Monthly revenue, steady daily rate x days in the month (28-31), noisy (30 months) | coverage | 95.0% | 93.0% to 97.0% | pass |
| `band-trend` | Monthly conversion %, climbing 0.06 points a month with the same noise | coverage | 90.0% | ≤ 92.0% | contrast |
| `fc-iid-95` | Weekly pattern + independent noise, 120 training days, 14 days ahead (95% interval) | coverage | 93.2% | 93.0% to 97.0% | pass |
| `fc-iid-80` | Weekly pattern + independent noise, 120 training days, 14 days ahead (80% interval) | coverage | 77.0% | 77.0% to 83.0% | pass |
| `fc-ar1-95` | Weekly pattern + autocorrelated noise (AR(1), phi = 0.5), 120 days, 14 ahead (95% interval) | coverage | 95.8% | 93.0% to 97.0% | pass |
| `fc-ar1-80` | Weekly pattern + autocorrelated noise (AR(1), phi = 0.5), 120 days, 14 ahead (80% interval) | coverage | 83.4% | 77.0% to 83.0% | **borderline** |

</details>

## 14. Distribution diagnostics

**Code:** `services/distributions.py`

Mean, median, skewness and excess kurtosis (also without the extreme tail); histogram with a p99 overflow bin;
Silverman-bandwidth KDE; Q-Q plot (log scale for positive money); outlier fences adjusted for skew by the medcouple
(Hubert & Vandervieren 2008) with classic and log-IQR counts alongside; Lorenz curve and top-share concentration; and a
top-tail sensitivity table. Trimming is a **robustness check**, not a better answer: the mean is what adds up to revenue,
the median is the typical order. These are descriptive; the harness has no rows for them.

## 15. Dashboard: KPI tiles, economics and blindspot rules

**Code:** `services/kpi_stats.py`, `services/viz_economics.py`, `services/blindspots.py`,
`services/inference.py` (`revenue_bridge()`). The harness has no rows for the rules in this section; the interval
methods behind the tiles are the ones measured in sections 2 and 3.

**KPI tiles** compare the last two full calendar months in the filtered range by default (month-over-month,
quarter-over-quarter and custom windows can be chosen):

| Tile | Method |
|---|---|
| Sessions, revenue, net profit | change in the **per-day** average (31 vs 30 days), Welch t on daily values, delta-method percent interval |
| Conversion | Newcombe interval on design-effect-adjusted counts (section 2) |
| Average order value | Welch t on retail orders (wholesale excluded), with the medians alongside |

**Revenue bridge:** revenue = days × sessions per day × conversion × order value, so the log of the change splits
into those parts exactly (net profit adds a margin step). Intervals are percentiles over 2,000 resamples of days
within each period, treating days as independent; dollar effects use log-mean (LMDI) weights.

**Channel economics** judges the change in net contribution per session with a seeded session bootstrap. The change
worth acting on is 5% of the previous value, **but never less than $0.25 per session**, so a channel near break-even
does not get a vanishing threshold.

**Blindspot rules** (α = 0.05, at least 30 rows per cell):

| Rule | Fires when |
|---|---|
| Phantom crisis | conversion falls at least 3% month on month, two-proportion test $p \ge 0.05$ and its interval includes 0 |
| Simpson | every channel moved one way and the total the other, quarter on quarter |
| Small sample | the raw leader is tiny, loses first place once shrunk and does not survive BH-FDR |
| Multiple testing | at least 5 campaigns, one looks 20% better than the pool, none survives BH-FDR |
| Whale skew | mean order value rises at least 10%, skewness above 3, and without the top 1% under half the rise remains |
| Confounding | `SAVE20` raises net margin unadjusted and lowers it at equal tenure and tier, both significant |
| Latency changepoint | a device's checkout latency steps up at least 10% and has not come back |
