# Statistical Methodology

StatLens BI enforces statistical rigor across two surfaces over the same governed DuckDB SQL layer:

1. **Statistical Lens** (`backend/app/services/blindspots.py`, `backend/app/routers/kpis.py`, `backend/app/routers/charts.py`) — augments the executive dashboard in place with confidence intervals, rank shrinkage, rate-mix decomposition, distribution overlays, and automated blindspot detection.
2. **Integrated Stat Lab** (`backend/app/services/{hypothesis,modeling,timeseries,distributions}.py`) — four interactive modeling studios exposing test selection, diagnostic assumption checks, dual-audience interpretations (`backend/app/services/interpret.py`), and the underlying SQL traces.

All statistical engines live in `backend/app/services/` as pure functions (DataFrames or arrays in, dataclasses out; zero FastAPI imports). Every stochastic step uses a deterministic `numpy.random.Generator` seeded with `SEED = 20261203` (`backend/app/services/__init__.py`).

---

## 1. Two-Group Hypothesis Testing & Automatic Test Selection

**Code:** `backend/app/services/hypothesis.py` — `compare_two_groups()`, `_select_test()`

### What it answers
Whether an observed difference between two independent cohorts (conversion rate, checkout latency, gross revenue, or net margin) reflects a genuine signal or sampling variability, and how large an effect the sample is powered to detect.

### Automatic test selection (`kind="auto"`)
1. **Binary outcomes (`{0, 1}`):** selects **two-proportion z-test** (`two_proportion_z`).
2. **Continuous outcomes:**
   - If neither group varies (`np.ptp(a) == 0` and `np.ptp(b) == 0`), selects **Mann-Whitney U** (`mann_whitney_u`).
   - If either group exhibits heavy skewness (`max(|skew(a)|, |skew(b)|) > 2.0`, `SKEW_LIMIT = 2.0`), selects **Mann-Whitney U** (`mann_whitney_u`) because the sample mean is pulled by the tail.
   - If the smaller group has `n < 30` (`SMALL_N = 30`) and either group fails Shapiro-Wilk (`p < 0.05`; each group is subsampled to at most `5000` observations via `SEED`), selects **Mann-Whitney U**.
   - Otherwise, selects **Welch's t-test** (`welch_t`), which never assumes equal group variances.

### Formulas & fallbacks
- **Two-proportion z-test (pooled):**
  $$z = \frac{\hat{p}_B - \hat{p}_A}{\sqrt{\hat{p}(1-\hat{p})\left(\frac{1}{n_A} + \frac{1}{n_B}\right)}}, \qquad \hat{p} = \frac{k_A + k_B}{n_A + n_B}$$
  If the smallest expected cell count $\min(n_A, n_B)\cdot \min(\hat{p}, 1-\hat{p}) < 10$ (`MIN_EXPECTED = 10`), the reported p-value falls back to **Fisher's exact test** (with the pooled $z$-test p-value retained in diagnostics) and approximate power/MDE are omitted (`null`). Effect size is **Cohen's $h$**: $h = 2\arcsin(\sqrt{\hat{p}_B}) - 2\arcsin(\sqrt{\hat{p}_A})$.
- **Welch's t-test:**
  $$t = \frac{\bar{x}_B - \bar{x}_A}{\text{SE}}, \qquad \text{SE} = \sqrt{\frac{s_A^2}{n_A} + \frac{s_B^2}{n_B}}, \qquad \nu = \frac{(\frac{s_A^2}{n_A} + \frac{s_B^2}{n_B})^2}{\frac{(s_A^2/n_A)^2}{n_A - 1} + \frac{(s_B^2/n_B)^2}{n_B - 1}}$$
  Effect size is **Cohen's $d$** using the pooled sample standard deviation.
- **Mann-Whitney U test:**
  Two-sided `scipy.stats.mannwhitneyu(b, a)`. For small tied samples ($\min(n_A, n_B) \le 8$ and $n_A + n_B \le 200$), uses a seeded permutation p-value (`20,000` resamples) instead of the optimistic normal tie approximation. Effect size is **rank-biserial correlation**:
  $$r_{rb} = \frac{2U}{n_A n_B} - 1$$

### Assumptions checked
- Independent observations (assumed; noted in interpretation).
- Minimum sample size per group ($n \ge 30$ flagged in assumption checks; API endpoints also enforce $n \ge 30$ via `MIN_N = 30`).
- Expected cell counts $\ge 10$ (binary) or approximate normality via skewness + Shapiro-Wilk and variance homogeneity via Brown-Forsythe median Levene test (continuous).

---

## 2. Wilson Score & Newcombe Proportion Intervals

**Code:** `backend/app/services/hypothesis.py` — `wilson_bounds()`, `wilson_ci()`, `_newcombe_interval()`

### What it answers
What underlying conversion rates are compatible with an observed $k$ conversions in $n$ sessions, without the overshoot or zero-width collapse of naive Wald ($\hat{p} \pm z\sqrt{\hat{p}(1-\hat{p})/n}$) intervals at small $n$ or extreme rates.

### Formula
For $\hat{p} = k/n$ and $z = \Phi^{-1}(1 - \alpha/2)$ (Wilson, 1927):
$$\text{CI}_{\text{Wilson}} = \frac{\hat{p} + \frac{z^2}{2n} \;\pm\; z\sqrt{\frac{\hat{p}(1-\hat{p})}{n} + \frac{z^2}{4n^2}}}{1 + \frac{z^2}{n}}$$
with exact boundary guards ($0.0$ when $k=0$, $1.0$ when $k=n$).

For a **difference of two proportions**, if the percentile bootstrap yields a zero-width interval (e.g., $k=0$ or $k=n$ in both groups), StatLens falls back to **Newcombe's (1998) hybrid score interval** built from each group's Wilson bounds $(l_A, u_A)$ and $(l_B, u_B)$:
$$(\hat{p}_B - \hat{p}_A) - \sqrt{(\hat{p}_B - l_B)^2 + (u_A - \hat{p}_A)^2} \quad \text{to} \quad (\hat{p}_B - \hat{p}_A) + \sqrt{(u_B - \hat{p}_B)^2 + (\hat{p}_A - l_A)^2}$$

### Assumptions
Independent Bernoulli trials with constant underlying rate within each group; flags $n < 30$ as low-sample precision.

---

## 3. Seeded Bootstrap Confidence Intervals

**Code:** `backend/app/services/hypothesis.py` — `_bootstrap_difference()`

### What it answers
Non-parametric confidence intervals (and sampling distribution histogram) for the difference in rates, means, or medians between two groups ($\text{stat}(B^*) - \text{stat}(A^*)$), without relying on asymptotic normality of the difference.

### Method
- Draws `N_BOOT = 5000` independent resamples of each group, with replacement, using `np.random.default_rng(SEED)` (or binomial draws for binary rates).
- Reports the percentile interval at $[\alpha/2,\, 1-\alpha/2]$ and a 30-bin histogram of the bootstrap difference distribution.
- For individual group medians under Mann-Whitney (`_median_interval()`), computes the distribution-free binomial order-statistic interval ($X_{(r)}, X_{(n+1-r)}$ where $r = \max(\text{Binom}^{-1}(\alpha/2; n, 0.5), 1)$), returning `null` when $2 \cdot 0.5^n > \alpha$ ($n < 6$ at $\alpha = 0.05$).

### Assumptions
Independent observations within and between groups; empirical distribution approximates the population distribution.

---

## 4. Statistical Power & Minimum Detectable Effect (MDE)

**Code:** `backend/app/services/hypothesis.py` — `_proportion_power()`, `_t_power()`, `_t_mde()`, `_rank_power()`

### What it answers
1. **Observed power:** the probability of rejecting $H_0$ at $\alpha$ if the true effect equaled the observed difference (restates the p-value; noted in interpretation).
2. **Minimum Detectable Effect (MDE at 80% power, `TARGET_POWER = 0.8`):** the smallest true difference the current sample size could reliably detect at significance level $\alpha$ with 80% power. Essential for distinguishing "no effect" from an underpowered test (such as NovaCart's Phantom Crisis, where power is $17.5\%$ and MDE is $1.91\text{ pp}$).

### Formulas
- **Two-proportion:** `statsmodels.stats.power.NormalIndPower` on Cohen's $h$; MDE solves $|h_{\text{MDE}}| = (z_{1-\alpha/2} + z_{0.8}) / \sqrt{n_A n_B / (n_A + n_B)}$ and maps back from the arcsine scale to percentage points from group A's baseline rate.
- **Welch's t:** exact two-sided noncentral $t$-distribution (`scipy.stats.nct`) with Welch degrees of freedom $\nu$; MDE solves $\text{Power}(\delta, \nu, \alpha) = 0.8$ via `scipy.optimize.brentq` and scales by $\text{SE}$.
- **Mann-Whitney U:** **Noether's (1987) approximation** with tie adjustment:
  $$\sigma^2_{\text{null}} = \frac{N + 1 - \frac{\sum (t_j^3 - t_j)}{N(N-1)}}{12\, n_A n_B}, \qquad N = n_A + n_B$$
  returning `mde` in rank-biserial units ($2\cdot(z_{1-\alpha/2} + z_{0.8}) / \text{scale}$) when $\alpha < 0.8$ and MDE $\le 1$.

### Assumptions
MDE is omitted (`null`) whenever $\alpha \ge 0.8$ or when Fisher's exact fallback is triggered on sparse binary cells.

---

## 5. Benjamini-Hochberg False Discovery Rate (BH-FDR)

**Code:** `backend/app/services/hypothesis.py` — `bh_fdr()`; `backend/app/services/modeling.py` — `eb_beta_binomial_shrink()` (runs the binomial tests and BH, `modeling.py:800-803`); `backend/app/routers/statlab.py` — `_against_pooled()` (shapes the Stat Lab response)

### What it answers
When testing $m$ campaigns or groups simultaneously against a benchmark (e.g., all 18 NovaCart campaigns against the pooled rate), naive $p < 0.05$ thresholds inflate family-wise false positives. BH-FDR controls the expected proportion of false discoveries among rejected hypotheses at level $q$ (default $0.05$).

### Formula
Order the $m$ p-values $p_{(1)} \le p_{(2)} \le \dots \le p_{(m)}$ (Benjamini & Hochberg, 1995):
$$q_{(i)} = \min_{j \ge i} \left( \min\left(\frac{m}{j} p_{(j)},\; 1\right) \right)$$
A comparison is declared significant iff $q_{(i)} \le q$.

### Assumptions
Independent or positively regression-dependent (PRDS) test statistics; each individual test is a two-sided exact binomial test (`scipy.stats.binomtest`) against the pooled rate $\hat{p}_{\text{pool}} = \sum k_i / \sum n_i$, run and BH-adjusted in `modeling.eb_beta_binomial_shrink` (`modeling.py:800-803`).

---

## 6. Beta-Binomial Empirical Bayes Shrinkage & Funnel Bounds

**Code:** `backend/app/services/modeling.py` — `eb_beta_binomial_shrink()`, `_fit_beta_prior()`, `_funnel()`

### What it answers
Small-sample leaderboards systematically rank noisy low-$n$ outliers at the top (e.g., *Alumni Pilot* at $4/18 = 22.22\%$). Empirical Bayes (EB) shrinkage pools information across all groups to pull noisy estimates toward the portfolio prior, separating genuine outperformance from small-sample variance.

### Model & estimation
Each group $i$ is modeled hierarchically:
$$k_i \mid p_i \sim \text{Binomial}(n_i, p_i), \qquad p_i \sim \text{Beta}(\alpha, \beta)$$
1. **Prior estimation (Marginal MLE):** optimizes $(\mu, \kappa)$ where $\mu = \alpha / (\alpha + \beta)$ and prior strength $\kappa = \alpha + \beta \in [10^{-2}, 10^6]$ (`PRIOR_STRENGTH_BOUNDS`) using multi-start Nelder-Mead on the Beta-Binomial marginal log-likelihood. To prevent catastrophic floating-point cancellation when $\kappa$ is large, the log rising factorials $\ln\Gamma(x + m) - \ln\Gamma(x) - m\ln x$ are computed via Stirling's asymptotic tail series for $x \ge 16$ (`_log_rising_excess()`).
2. **Posterior shrunk rate:**
   $$\hat{p}_i^{\text{EB}} = \mathbb{E}[p_i \mid k_i, n_i] = \frac{k_i + \hat{\alpha}}{n_i + \hat{\alpha} + \hat{\beta}}$$
3. **Funnel control limits:** normal-approximation bounds $\hat{p}_{\text{pool}} \pm z \sqrt{\hat{p}_{\text{pool}}(1-\hat{p}_{\text{pool}})/n}$ at 95% ($z_{0.975} \approx 1.96$) and 99.8% ($z_{0.999} \approx 3.09$) coverage across a log-spaced $n$ grid.

### Assumptions
- Groups are exchangeable draws from a common Beta prior. Exchangeability is assumed; a Pearson $\chi^2$ test only reports whether the groups differ at all.
- Recommends at least $10$ groups to estimate the prior reliably; funnel bounds are noted as approximate at very small $n$.

---

## 7. Kitagawa Rate-Mix Decomposition (Simpson's Paradox)

**Code:** `backend/app/services/modeling.py` — `kitagawa_decomposition()`

### What it answers
When an aggregate conversion rate drops while every channel's conversion rate rises (Simpson's paradox), how much of the aggregate change came from within-channel performance changes (**rate effect**) versus shifts in traffic volume across channels (**composition / mix effect**)?

### Formula
Using Kitagawa's (1955) symmetric decomposition across segments $i \in \{1, \dots, S\}$ between period $A$ (with shares $s_{i,A}$, rates $r_{i,A}$) and period $B$ (shares $s_{i,B}$, rates $r_{i,B}$):
$$R_B - R_A = \underbrace{\sum_{i=1}^S (r_{i,B} - r_{i,A})\frac{s_{i,A} + s_{i,B}}{2}}_{\text{Rate effect}} \;+\; \underbrace{\sum_{i=1}^S (s_{i,B} - s_{i,A})\frac{r_{i,A} + r_{i,B}}{2}}_{\text{Mix effect}}$$
**Simpson's paradox flag (`simpson_detected`):** `True` when at least two populated segments appear in both periods, every segment's rate moved strictly in the same direction (within `1e-12`), and the aggregate rate $R_B - R_A$ moved strictly in the opposite direction.

### Assumptions
Descriptive accounting identity on observed rates (carries no sampling uncertainty on its own; paired with 95% Wilson CIs per channel in the Statistical Lens overlay). Segments absent in one period borrow the other period's rate so their entire contribution is attributed to the mix effect.

---

## 8. Naive vs. Adjusted Regression (OLS / Logit), HC3 SEs & VIF

**Code:** `backend/app/services/modeling.py` — `naive_vs_adjusted()`

### What it answers
Whether an apparent relationship between a predictor and an outcome (e.g., `SAVE20` promo usage vs. `net_margin`) survives after controlling for confounders (`tenure_days`, `tier`), or reverses sign due to selection bias.

### Estimation & diagnostics
1. **Identical complete-case sample:** fits both `outcome ~ predictors` (**Naive**) and `outcome ~ predictors + controls` (**Adjusted**) on the exact same complete-case rows (`dropna` after replacing $\pm\infty$).
2. **Safe matrix encoding (`_encode()`):** numeric/boolean columns pass through; categoricals are manually dummy-coded (`name[level]`) against the most frequent level (or first ordered category) without formula-string evaluation—so arbitrary column names, such as those the upcoming CSV upload will bring, are safe. Full column rank is checked via normalized QR/SVD before fitting.
3. **Model families:**
   - `ols` (`net_margin`, `gross_revenue`): reports $R^2$ and tests residual homoscedasticity via **Breusch-Pagan** (`het_breuschpagan`). When $p < 0.05$, both naive and adjusted tables automatically switch to **MacKinnon-White HC3 heteroskedasticity-robust standard errors** (falling back to HC1 or classical SEs if any observation has leverage $h_{ii} > 1 - 10^{-8}$, where $1/(1-h_{ii})$ explodes).
   - `logit` (`converted`): fits maximum-likelihood logistic regression (`newton`), detects separation/non-convergence (`PerfectSeparationWarning` / `ConvergenceWarning`), and reports **ROC-AUC** and McFadden's pseudo-$R^2$.
4. **Multicollinearity (VIF):** computes $\text{VIF}_j = 1 / (1 - R_j^2)$ for every non-intercept design column on the adjusted matrix and flags $\text{VIF} \ge 5.0$ (`VIF_LIMIT = 5.0`).

### Assumptions
- Observational adjustment controls only for the included covariates (cannot rule out unmeasured confounders).
- Checks $\ge 10$ observations per parameter (OLS) or $\ge 10$ minority-class events per parameter (Logit), homoscedasticity, and VIF $< 5$.

---

## 9. STL Decomposition & CUSUM Changepoint Detection

**Code:** `backend/app/services/timeseries.py` — `stl_decompose()`, `cusum_changepoints()`, `analyze_timeseries()`; `backend/app/services/blindspots.py` — `latency_shifts()`

### What it answers
Separates repeating seasonal cycles (e.g., day-of-week checkout traffic/latency patterns) from long-term trends and detects abrupt, sustained level shifts (such as the August 12 mobile checkout regression) that weekly noise would otherwise mask.

### Method
1. **Additive STL (Cleveland et al., 1990):**
   $$Y_t = T_t + S_t + R_t$$
   - Daily (`freq="D"`): `period = 7`, `seasonal = 7`, `robust = False`.
   - Weekly (`freq="W"`): `period = 4`, `seasonal = 7`, `robust = False`.
   - **Why non-robust (`robust=False`):** robust LOESS downweights residuals near an abrupt step and lets the smooth trend $T_t$ bend around it, obscuring the changepoint.
   - Missing dates (up to `MAX_MISSING_SHARE = 0.2`) are linearly interpolated; callers zero-fill true zero-count days first.
   - Seasonality presence is tested independently with a **Kruskal-Wallis test** across cycle phases after a centered moving average (`_seasonality_p()`), and seasonal/trend strengths follow Wang, Smith & Hyndman (2006): $\max(0, 1 - \text{Var}(R_t)/\text{Var}(C_t + R_t))$.
2. **Recursive Binary-Segmentation CUSUM (`cusum_changepoints()`):**
   Run on the **deseasonalized series** $D_t = Y_t - S_t = T_t + R_t$ so step magnitudes are measured in native units without trend absorption:
   $$S_k = \sum_{i=1}^k (D_i - \bar{D})$$
   Candidate splits maximize $|S_k|$ at least `min_segment` periods from segment ends (`14` days daily, `6` weeks weekly; up to `max_changepoints = 3`). A split is accepted only when:
   - **Block-permutation p-value $\le 0.01$** (`999` circular-shift + block permutations with `block_length = 7` days / `4` weeks to preserve short-range autocorrelation);
   - **Effect magnitude $\ge 1.0 \cdot \hat{\sigma}_{\text{noise}}$**, where $\hat{\sigma}_{\text{noise}} = 1.4826 \cdot \text{MAD}(\Delta D_t) / \sqrt{2}$ from first differences;
   - **Step beats line (`_step_beats_line()`):** a two-level step has strictly lower SSE than a linear trend across the segment.
   - **Edge trimming:** if the unrestricted peak lies within `min_segment` of the series ends (`p <= 0.2`), the edge break is trimmed so it cannot mask interior shifts.
3. **Dashboard latency verification (`latency_shifts()`):** on the dashboard Trend card and Blindspot Auditor, history from day 1 of the dataset is decomposed and each detected shift must additionally show at least $50\%$ (`STEP_CHECK_SHARE = 0.5`) of its full magnitude within the first $7$ days (`STEP_CHECK_DAYS = 7`) from its dated onset.

### Assumptions
- Weak lag-1 residual autocorrelation ($\le 0.5$; higher autocorrelation makes permutation p-values optimistic and triggers a warning).
- At least 4 full cycles to test seasonality; abrupt, lasting shifts (gradual drifts or reverting spikes can be missed).

---

## 10. Exponential Smoothing (ETS) Forecast

**Code:** `backend/app/services/timeseries.py` — `forecast()`, `_fit_ets()`

### What it answers
Short-term horizon forecasts ($1\text{–}365$ periods, default $30$) with calibrated 80% and 95% prediction intervals.

### Method
Fits additive-error state-space exponential smoothing models (`statsmodels.tsa.exponential_smoothing.ets.ETSModel`) and selects the candidate minimizing corrected AIC ($\text{AIC}_c$):
- Without trend vs. with damped additive trend (`trend="add", damped_trend=True`);
- Additive seasonality (`seasonal_periods = 7` for daily when $n \ge 2\cdot 7 + 5 = 19$; non-seasonal for weekly).
- Analytic 80% (`alpha = 0.2`) and 95% (`alpha = 0.05`) prediction intervals.

### Assumptions
- At least `10` periods (`MIN_FORECAST_N = 10`; flagged below `30` periods as overly narrow intervals).
- Optimizer convergence and uncorrelated one-step forecast errors verified via **Ljung-Box** test (`acorr_ljungbox` at $\max(1, \min(2\cdot \text{period}, \lfloor n/5 \rfloor))$ lags, $p \ge 0.05$).

---

## 11. Distribution Diagnostics, Skewness & Trim Sensitivity

**Code:** `backend/app/services/distributions.py` — `describe()`, `trim_sensitivity()`, `histogram_payload()`, `kde_payload()`, `qq_payload()`, `iqr_outliers()`

### What it answers
Whether an arithmetic mean (like Average Order Value) accurately represents a typical observation or is distorted by extreme right-tail outliers (e.g., 6 wholesale orders inflating Q3 AOV by $+17.65\%$ while median AOV fell $-3.97\%$).

### Formulas & payloads
- **Moments:** sample mean, median, Pearson moment skewness ($\gamma_1$, flagged as skewed when $|\gamma_1| > 1.0$), and excess kurtosis.
- **Two-sided trimmed mean (`trim_pct` $\in [0, 5]$):** removes $\lfloor \text{trim\_pct}/100 \cdot n \rfloor$ observations from **each** tail (`scipy.stats.trim_mean`). `trim_sensitivity()` evaluates $0\%, 1\%, \dots, 5\%$; the sensitivity flag compares only the $5\%$ trim with the plain ($0\%$) mean, and is raised when they differ by $> 10\%$ (or by $> 0.05\sigma$ when the plain mean is zero).
- **Histogram with p99 overflow bin (`histogram_payload()`):** builds $30$ equal-width bins from $\min(x)$ up to $q_{0.99}$ plus one explicit overflow bin $[q_{0.99}, \max(x)]$ so extreme wholesale orders never compress the bulk of the distribution into a single bar.
- **Gaussian KDE (`kde_payload()`):** evaluated up to $q_{0.99}$ using **Silverman's robust rule-of-thumb bandwidth**:
  $$h = 0.9 \cdot \min\left(s,\, \frac{\text{IQR}}{1.34}\right) \cdot n^{-1/5}$$
- **Normal Q-Q plot (`qq_payload()`):** compares theoretical normal quantiles $\Phi^{-1}\!\left(\frac{i - 0.5}{m}\right)$ against sample quantiles ($m = \min(99, n)$) and reports Pearson correlation $r$.
- **Tukey IQR outliers (`iqr_outliers()`):** flags values above $Q_3 + 1.5\cdot\text{IQR}$ (sorted descending), reporting outlier count and share of total value.

### Assumptions
At least $3$ finite values (`MIN_N = 3`), with $n \ge 30$ flagged as required to judge distribution shape reliably.

---

## 12. Automated Blindspot Auditor & KPI Significance Rules

**Code:** `backend/app/services/blindspots.py` (`detect_blindspots()`), `backend/app/routers/kpis.py` (`build_kpis()`)

### KPI strip (`POST /api/dashboard/kpis`)
Compares the latest full calendar month in the filtered range against the previous full calendar month:
- **Conversion rate:** two-proportion $z$-test + 95% Wilson CI.
- **Average order value:** Welch's $t$-test on order `gross_revenue` + 95% $t$-interval + latest-month median callout.
- **Sessions, Revenue, Net margin (monthly totals):** Welch's $t$-test on zero-filled daily totals (preventing 30-day vs. 31-day calendar-length distortion); CI scaled by days in the latest month.
- **Badge rule:** `signal` ($p < 0.05$), `noise` ($p \ge 0.05$), or `warning` ($n < 30$ observations in either month, $p = 1.0$).

### Automated blindspot rules (`POST /api/dashboard/blindspots`)
All 7 rules evaluate strictly on the active filtered cohort (`ALPHA = 0.05`, `MIN_N = 30`):

| Kind | Target | Trigger condition |
|---|---|---|
| `phantom_crisis` | `kpi` | MoM conversion drops $\ge 3\%$, $p \ge 0.05$, and 95% CI for diff includes $0$ |
| `simpson` | `channel` | Kitagawa `simpson_detected` is `True` and every channel $\times$ quarter cell has $n \ge 30$ |
| `small_sample` | `campaigns` | Raw conversion leader has $n < 30$, is not significant, drops from rank 1 after EB shrinkage, and shrunk spread $\ge 0.5\text{ pp}$ |
| `multiple_testing` | `campaigns` | $\ge 5$ campaigns with $n \ge 30$, leader $\ge 1.2 \times$ pooled rate, and $0$ campaigns survive BH-FDR at $q = 0.05$ |
| `whale_skew` | `aov` | QoQ mean AOV rises $\ge 10\%$, later-quarter $\gamma_1 > 3.0$, and excluding the top 1% cuts the rise by $> 50\%$ |
| `confounding` | `aov` | `SAVE20` naive `net_margin` effect $> 0$ ($p < 0.05$) and adjusted effect (controlling for `tenure_days`, `tier`) $< 0$ ($p < 0.05$) |
| `changepoint` | `trend` | Deseasonalized daily latency shows an unrecovered slowdown $\ge 10\%$ ($p \le 0.01$) verified in the first $7$ days from onset |
