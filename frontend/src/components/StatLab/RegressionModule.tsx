import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import type { Data, Layout } from 'plotly.js';
import { post } from '../../api/client';
import { theme } from '../../theme';
import { ConceptButton, Term } from '../explain';
import { ChartFrame } from './ChartFrame';
import {
  formatInt,
  formatInterval,
  formatNum,
  formatPValue,
  isAbortError,
  isFiniteNumber,
  toModuleError,
} from './format';
import { InterpretationCard } from './InterpretationCard';
import { ModuleErrorBanner } from './ModuleErrorBanner';
import {
  type Coef,
  type Filters,
  type ModuleErrorState,
  type RegressionChartsPayload,
  type RegressionRequest,
  type RegressionResponse,
  type SqlTraceEntry,
  type StatLabOptionsResponse,
  type StatLabPreset,
} from './types';
import {
  isNovaCart,
  outcomeLabel,
  predictorLabel,
  presetRequest,
} from './vocabulary';

export interface RegressionModuleProps {
  filters: Filters;
  /** Vocabulary of the active dataset; the workbench remounts on dataset change. */
  options: StatLabOptionsResponse;
  preset: StatLabPreset | null;
  onInspectSql: (title: string, traces: SqlTraceEntry[]) => void;
}

const VIF_WARN_THRESHOLD = 5;

function asStringList(value: unknown): string[] {
  if (!Array.isArray(value)) return [];
  return value.filter((entry): entry is string => typeof entry === 'string');
}

/** Predictors or controls that can sit beside `outcome` (same grain, not itself). */
function compatibleFeatures(
  options: StatLabOptionsResponse,
  outcome: string,
): string[] {
  const grain = options.regression.outcomes.find((o) => o.name === outcome)?.grain;
  return options.regression.predictors
    .filter((f) => f.name !== outcome && (!grain || f.grains.includes(grain)))
    .map((f) => f.name);
}

function defaultForm(options: StatLabOptionsResponse) {
  const outcomes = options.regression.outcomes.map((o) => o.name);
  if (isNovaCart(options.dataset) && outcomes.includes('net_margin')) {
    return {
      outcome: 'net_margin',
      predictors: ['promo'],
      controls: ['tenure_days', 'tier'],
    };
  }
  const outcome = outcomes[0] ?? '';
  return {
    outcome,
    predictors: compatibleFeatures(options, outcome).slice(0, 1),
    controls: [] as string[],
  };
}

/** A coefficient too small for the table's decimals keeps two significant digits. */
function formatCoef(value: number, decimals: number, signed = false): string {
  if (value === 0 || !(Math.abs(value) < 0.5 * 10 ** -decimals)) {
    return formatNum(value, decimals, signed);
  }
  return `${signed && value > 0 ? '+' : ''}${value.toPrecision(2)}`;
}

/** What a fit was asked for, whatever order its terms were ticked in. */
function modelKey(outcome: string, predictors: string[], controls: string[]): string {
  return JSON.stringify([outcome, [...predictors].sort(), [...controls].sort()]);
}

function residualCaption(family: string, breuschPaganP: number | null | undefined): string {
  if (family === 'logit') {
    return 'A logistic fit leaves one band of residuals per outcome value; the spread is not a variance check.';
  }
  if (!isFiniteNumber(breuschPaganP)) return 'Residuals of the adjusted model against its fitted values.';
  return breuschPaganP < 0.05
    ? 'Breusch–Pagan finds unequal variance; the notes name the error estimator used.'
    : 'Breusch–Pagan finds no clear sign of unequal variance.';
}

export function RegressionModule({
  filters,
  options,
  preset,
  onInspectSql,
}: RegressionModuleProps) {
  const dataset = options.dataset;
  const [initialForm] = useState(() => defaultForm(options));
  const [outcome, setOutcome] = useState<string>(initialForm.outcome);
  const [predictors, setPredictors] = useState<string[]>(initialForm.predictors);
  const [controls, setControls] = useState<string[]>(initialForm.controls);
  const [includeIntercept, setIncludeIntercept] = useState<boolean>(false);

  const [response, setResponse] = useState<RegressionResponse | null>(null);
  const [runFamily, setRunFamily] = useState<'ols' | 'logit'>('ols');
  const [runModel, setRunModel] = useState<string>('');
  const [loading, setLoading] = useState<boolean>(false);
  const [error, setError] = useState<ModuleErrorState | null>(null);

  const abortRef = useRef<AbortController | null>(null);

  const outcomeOptions = options.regression.outcomes;
  const activeOutcomeMeta = outcomeOptions.find((o) => o.name === outcome) ?? null;
  const family: 'ols' | 'logit' = activeOutcomeMeta?.family ?? 'ols';
  const activeGrain = activeOutcomeMeta?.grain ?? 'row';
  const featureOptions = useMemo(
    () => options.regression.predictors.filter((feat) => feat.name !== outcome),
    [options, outcome],
  );

  const executeRun = useCallback((payload: RegressionRequest) => {
    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;

    setLoading(true);
    setError(null);

    post<RegressionResponse, RegressionRequest>(
      '/api/statlab/regression',
      payload,
      { signal: controller.signal },
    )
      .then((res) => {
        if (controller.signal.aborted) return;
        setResponse(res);
        setRunFamily(payload.family);
        setRunModel(modelKey(payload.outcome, payload.predictors, payload.controls ?? []));
        setLoading(false);
      })
      .catch((err: unknown) => {
        if (isAbortError(err) || controller.signal.aborted) return;
        setResponse(null);
        setError(toModuleError(err));
        setLoading(false);
      });

    return controller;
  }, []);

  useEffect(() => {
    return () => abortRef.current?.abort();
  }, []);

  // Mirror a preset in the form and run it as sent (StrictMode-safe).
  useEffect(() => {
    if (!preset) return;

    const p = preset.params;
    if (typeof p.outcome === 'string') setOutcome(p.outcome);
    setPredictors(asStringList(p.predictors));
    setControls(asStringList(p.controls));

    const controller = executeRun(presetRequest<RegressionRequest>(preset));
    return () => {
      controller.abort();
      if (abortRef.current === controller) {
        abortRef.current = null;
        setLoading(false);
      }
    };
  }, [preset, executeRun]);

  const handleOutcomeChange = (nextOutcome: string) => {
    setOutcome(nextOutcome);
    const allowed = compatibleFeatures(options, nextOutcome);
    setPredictors((prev) => {
      const kept = prev.filter((item) => allowed.includes(item));
      if (kept.length > 0) return kept;
      return allowed.includes('channel') ? ['channel'] : allowed.slice(0, 1);
    });
    setControls((prev) => prev.filter((item) => allowed.includes(item)));
  };

  const togglePredictor = (name: string) => {
    setPredictors((prev) => {
      if (prev.includes(name)) {
        return prev.filter((item) => item !== name);
      }
      setControls((curr) => curr.filter((item) => item !== name));
      return [...prev, name];
    });
  };

  const toggleControl = (name: string) => {
    setControls((prev) => {
      if (prev.includes(name)) {
        return prev.filter((item) => item !== name);
      }
      setPredictors((curr) => curr.filter((item) => item !== name));
      return [...prev, name];
    });
  };

  const handleSubmit = () => {
    if (predictors.length === 0) {
      setError({
        code: 'bad_filter',
        message: 'Select at least one predictor variable to fit the regression model.',
      });
      return;
    }
    executeRun({
      filters,
      outcome,
      predictors,
      controls,
      family,
    });
  };

  const charts = (response?.charts ?? {}) as RegressionChartsPayload;

  const { mergedTerms, signReversals } = useMemo(() => {
    if (!response) return { mergedTerms: [], signReversals: [] as string[] };
    const naiveMap = new Map<string, Coef>();
    for (const c of response.naive) naiveMap.set(c.term, c);
    const adjMap = new Map<string, Coef>();
    for (const c of response.adjusted) adjMap.set(c.term, c);

    const orderedTerms = Array.from(
      new Set([
        ...response.adjusted.map((c) => c.term),
        ...response.naive.map((c) => c.term),
      ]),
    );

    const rows = orderedTerms.map((term) => {
      const naive = naiveMap.get(term) ?? null;
      const adjusted = adjMap.get(term) ?? null;
      const naiveExcludesZero =
        naive !== null && (naive.ci_low > 0 || naive.ci_high < 0);
      const adjustedExcludesZero =
        adjusted !== null && (adjusted.ci_low > 0 || adjusted.ci_high < 0);
      const reversed =
        term !== 'Intercept' &&
        naiveExcludesZero &&
        adjustedExcludesZero &&
        Math.sign(naive.estimate) !== Math.sign(adjusted.estimate);
      return { term, naive, adjusted, reversed };
    });

    return {
      mergedTerms: rows,
      signReversals: rows.filter((r) => r.reversed).map((r) => r.term),
    };
  }, [response]);

  const highVifs = useMemo(
    () => (response?.vif ?? []).filter((v) => v.vif >= VIF_WARN_THRESHOLD),
    [response],
  );
  const maxVif = useMemo(() => {
    if (!response || response.vif.length === 0) return null;
    return Math.max(...response.vif.map((v) => v.vif));
  }, [response]);

  const forestPlot = useMemo(() => {
    const visibleRows = mergedTerms
      .filter((r) => includeIntercept || r.term !== 'Intercept')
      .slice()
      .reverse();

    const yPositions = visibleRows.map((_, idx) => idx);
    const tickLabels = visibleRows.map((r) => r.term);

    const naiveX: number[] = [];
    const naiveY: number[] = [];
    const naiveErrPlus: number[] = [];
    const naiveErrMinus: number[] = [];
    const naiveCustom: [string, string, string][] = [];

    const adjX: number[] = [];
    const adjY: number[] = [];
    const adjErrPlus: number[] = [];
    const adjErrMinus: number[] = [];
    const adjCustom: [string, string, string][] = [];

    visibleRows.forEach((row, idx) => {
      const hasBoth = row.naive !== null && row.adjusted !== null;
      if (row.naive) {
        naiveX.push(row.naive.estimate);
        naiveY.push(hasBoth ? idx + 0.16 : idx);
        naiveErrPlus.push(Math.max(0, row.naive.ci_high - row.naive.estimate));
        naiveErrMinus.push(Math.max(0, row.naive.estimate - row.naive.ci_low));
        naiveCustom.push([
          row.term,
          formatInterval(row.naive.ci_low, row.naive.ci_high, (v) => v.toFixed(2)),
          formatPValue(row.naive.p_value),
        ]);
      }
      if (row.adjusted) {
        adjX.push(row.adjusted.estimate);
        adjY.push(hasBoth ? idx - 0.16 : idx);
        adjErrPlus.push(Math.max(0, row.adjusted.ci_high - row.adjusted.estimate));
        adjErrMinus.push(Math.max(0, row.adjusted.estimate - row.adjusted.ci_low));
        adjCustom.push([
          row.term,
          formatInterval(row.adjusted.ci_low, row.adjusted.ci_high, (v) => v.toFixed(2)),
          formatPValue(row.adjusted.p_value),
        ]);
      }
    });

    const data: Data[] = [
      {
        type: 'scatter',
        mode: 'markers',
        name: 'Naive (Unadjusted)',
        x: naiveX,
        y: naiveY,
        marker: {
          size: 9,
          color: theme.colors.warning,
          symbol: 'circle-open',
          line: { width: 2, color: theme.colors.warning },
        },
        error_x: {
          type: 'data',
          symmetric: false,
          array: naiveErrPlus,
          arrayminus: naiveErrMinus,
          color: theme.colors.warning,
          thickness: 1.75,
          width: 4,
        },
        customdata: naiveCustom,
        hovertemplate:
          '<b>%{customdata[0]}</b> (Naive)<br>Estimate: %{x:.3f}<br>95% CI: %{customdata[1]}<br>p = %{customdata[2]}<extra></extra>',
      },
      {
        type: 'scatter',
        mode: 'markers',
        name: 'Adjusted (Controlled)',
        x: adjX,
        y: adjY,
        marker: {
          size: 9,
          color: theme.colors.accent,
          symbol: 'diamond',
        },
        error_x: {
          type: 'data',
          symmetric: false,
          array: adjErrPlus,
          arrayminus: adjErrMinus,
          color: theme.colors.accent,
          thickness: 2,
          width: 4,
        },
        customdata: adjCustom,
        hovertemplate:
          '<b>%{customdata[0]}</b> (Adjusted)<br>Estimate: %{x:.3f}<br>95% CI: %{customdata[1]}<br>p = %{customdata[2]}<extra></extra>',
      },
    ];

    const layout: Partial<Layout> = {
      margin: { l: 112, r: 20, t: 28, b: 44 },
      xaxis: {
        title: {
          text:
            runFamily === 'logit'
              ? 'Log-Odds Coefficient (95% CI)'
              : 'Effect Estimate (95% CI)',
        },
        zeroline: true,
        zerolinecolor: theme.colors.critical,
        zerolinewidth: 1.5,
      },
      yaxis: {
        tickmode: 'array',
        tickvals: yPositions,
        ticktext: tickLabels,
        showgrid: true,
        griddash: 'dot',
        // Row 0 is a term, not a zero: no solid axis line through its interval.
        zeroline: false,
      },
      shapes: [
        {
          type: 'line',
          x0: 0,
          x1: 0,
          y0: -0.5,
          y1: Math.max(visibleRows.length - 0.5, 0.5),
          line: { color: theme.colors.textMuted, width: 1.25, dash: 'dash' },
        },
      ],
    };

    const heightPx = Math.max(240, Math.min(440, visibleRows.length * 46 + 90));
    return { data, layout, heightPx, count: visibleRows.length };
  }, [mergedTerms, includeIntercept, runFamily]);

  // The tier chart explains the promo effect, so only a model of that effect shows it.
  const showPromoShare = Boolean(response?.naive.some((c) => c.term === 'promo'));

  const residualPlot = useMemo(() => {
    const res = charts.residuals;
    if (!res || !Array.isArray(res.fitted) || !Array.isArray(res.resid)) {
      return null;
    }
    const len = Math.min(res.fitted.length, res.resid.length);
    if (len === 0) return null;

    const data: Data[] = [
      {
        type: 'scatter',
        mode: 'markers',
        name: 'Residuals',
        x: res.fitted.slice(0, len),
        y: res.resid.slice(0, len),
        marker: {
          size: 6,
          color: theme.colors.chartPalette[1],
          opacity: 0.72,
        },
        hovertemplate: 'Fitted: %{x:.2f}<br>Residual: %{y:.2f}<extra></extra>',
      },
    ];
    const layout: Partial<Layout> = {
      showlegend: false,
      margin: { l: 52, r: 16, t: 18, b: 44 },
      xaxis: { title: { text: 'Fitted value' } },
      yaxis: {
        title: { text: 'Residual' },
        zeroline: true,
        zerolinecolor: theme.colors.textMuted,
        zerolinewidth: 1.25,
      },
    };
    return { data, layout };
  }, [charts.residuals]);

  const promoSharePlot = useMemo(() => {
    const share = charts.promo_share_pct_by_tier;
    if (!share || typeof share !== 'object') return null;
    const entries = Object.entries(share).filter(([, val]) => isFiniteNumber(val));
    if (entries.length === 0) return null;

    const data: Data[] = [
      {
        type: 'bar',
        x: entries.map(([tier]) => tier),
        y: entries.map(([, pct]) => pct),
        marker: {
          color: entries.map((_, idx) =>
            idx === entries.length - 1 ? theme.colors.accent : theme.colors.chartPalette[4],
          ),
        },
        hovertemplate: '<b>%{x}</b><br>Promo share: %{y:.1f}%<extra></extra>',
      },
    ];
    const layout: Partial<Layout> = {
      showlegend: false,
      margin: { l: 48, r: 16, t: 18, b: 40 },
      xaxis: { title: { text: 'Customer Tier' } },
      yaxis: { title: { text: 'Promo Usage (%)' }, rangemode: 'tozero' },
    };
    return { data, layout };
  }, [charts.promo_share_pct_by_tier]);

  const hasValidVocabulary =
    outcomeOptions.length > 0 && options.regression.predictors.length > 1;
  const activeOutcomeHint = activeOutcomeMeta
    ? `Per ${activeOutcomeMeta.grain} · ${activeOutcomeMeta.family === 'logit' ? 'Logistic' : 'OLS'}`
    : undefined;

  return (
    <div className="min-w-0 space-y-5">
      {/* Configuration Form */}
      <form
        onSubmit={(e) => {
          e.preventDefault();
          handleSubmit();
        }}
        className="space-y-4 rounded-lg border border-border bg-surface p-5 shadow-card"
      >
        {!hasValidVocabulary ? (
          <div className="rounded-md border border-dashed border-border-strong bg-surface-subtle p-4 text-xs text-ink-muted">
            Regression modeling requires at least one numeric outcome and one
            predictor column.
          </div>
        ) : (
          <>
            <div className="flex flex-wrap items-end gap-4">
              <div className="min-w-[210px] flex-1">
                <div className="flex items-center justify-between gap-2">
                  <span className="inline-flex items-center gap-1.5">
                    <label
                      htmlFor="regression-outcome"
                      className="text-[11px] font-semibold uppercase tracking-wider text-ink-muted"
                    >
                      Outcome (Y)
                    </label>
                    <ConceptButton
                      id="input_regression_outcome"
                      label="Explain Outcome (Y)"
                    />
                  </span>
                  {activeOutcomeHint && (
                    <span className="text-[10px] text-ink-muted">
                      {activeOutcomeHint}
                    </span>
                  )}
                </div>
                <select
                  id="regression-outcome"
                  data-testid="regression-outcome"
                  value={outcome}
                  onChange={(e) => handleOutcomeChange(e.target.value)}
                  className="mt-1.5 w-full rounded-md border border-border bg-surface-subtle px-3 py-2 text-xs font-medium text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:opacity-60"
                >
                  {outcomeOptions.map((opt) => (
                    <option key={opt.name} value={opt.name}>
                      {outcomeLabel(dataset, opt.name)}
                    </option>
                  ))}
                </select>
              </div>

              <div className="w-[200px]">
                <div className="flex items-center justify-between gap-2">
                  <span className="inline-flex items-center gap-1.5">
                    <label
                      htmlFor="regression-family"
                      className="text-[11px] font-semibold uppercase tracking-wider text-ink-muted"
                    >
                      Model Family
                    </label>
                    <ConceptButton
                      id="input_model_family"
                      label="Explain Model Family"
                    />
                  </span>
                  <span className="text-[10px] text-ink-muted">Auto</span>
                </div>
                <select
                  id="regression-family"
                  data-testid="regression-family"
                  value={family}
                  disabled
                  aria-label="Model family (derived from outcome)"
                  title="Derived automatically from outcome (OLS for continuous outcomes, Logistic for binary 0/1 outcomes)"
                  className="mt-1.5 w-full cursor-not-allowed rounded-md border border-border bg-surface-muted px-3 py-2 text-xs font-medium text-ink-secondary"
                >
                  <option value="ols">OLS (Linear)</option>
                  <option value="logit">Logistic (Logit)</option>
                </select>
              </div>

              <button
                type="submit"
                data-testid="regression-run"
                disabled={loading || predictors.length === 0}
                className="inline-flex items-center gap-2 rounded-md bg-accent px-4 py-2 text-xs font-semibold text-surface shadow-card transition-colors hover:bg-accent-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:cursor-not-allowed disabled:opacity-60"
              >
                {loading ? 'Fitting…' : 'Fit Models'}
              </button>
            </div>

            <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
              <div>
                <div className="flex items-center justify-between">
                  <span className="inline-flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-ink-muted">
                    <span>Primary Predictors (Naive &amp; Adjusted)</span>
                    <ConceptButton
                      id="input_predictors"
                      label="Explain Primary Predictors (drivers)"
                    />
                  </span>
                  <span className="text-[11px] text-ink-muted">
                    {predictors.length} selected (min 1)
                  </span>
                </div>
                <div className="mt-2 flex flex-wrap gap-1.5">
                  {featureOptions.map((feat) => {
                    const disabled = !feat.grains.includes(activeGrain);
                    const selected = predictors.includes(feat.name);
                    return (
                      <button
                        key={feat.name}
                        type="button"
                        disabled={disabled}
                        aria-pressed={selected}
                        data-testid={`regression-predictor-${feat.name}`}
                        onClick={() => togglePredictor(feat.name)}
                        className={`rounded-sm border px-2.5 py-1 text-xs font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:cursor-not-allowed disabled:opacity-40 ${
                          selected
                            ? 'border-accent bg-accent-subtle text-accent-ink'
                            : 'border-border bg-surface-subtle text-ink-secondary hover:border-border-strong hover:text-ink'
                        }`}
                      >
                        {predictorLabel(dataset, feat.name)}
                      </button>
                    );
                  })}
                </div>
              </div>

              <div>
                <div className="flex items-center justify-between">
                  <span className="inline-flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-ink-muted">
                    <span>Confounder Controls (Adjusted Model Only)</span>
                    <ConceptButton
                      id="driver_vs_confounder"
                      label="Explain Driver vs. Confounder Controls"
                    />
                  </span>
                  <span className="text-[11px] text-ink-muted">
                    {controls.length} selected
                  </span>
                </div>
                <div className="mt-2 flex flex-wrap gap-1.5">
                  {featureOptions.map((feat) => {
                    const disabled = !feat.grains.includes(activeGrain);
                    const selected = controls.includes(feat.name);
                    return (
                      <button
                        key={feat.name}
                        type="button"
                        disabled={disabled}
                        aria-pressed={selected}
                        data-testid={`regression-control-${feat.name}`}
                        onClick={() => toggleControl(feat.name)}
                        className={`rounded-sm border px-2.5 py-1 text-xs font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:cursor-not-allowed disabled:opacity-40 ${
                          selected
                            ? 'border-signal/40 bg-signal-subtle text-signal'
                            : 'border-border bg-surface-subtle text-ink-secondary hover:border-border-strong hover:text-ink'
                        }`}
                      >
                        {predictorLabel(dataset, feat.name)}
                      </button>
                    );
                  })}
                </div>
              </div>
            </div>
          </>
        )}
      </form>

      {error && <ModuleErrorBanner error={error} onRetry={handleSubmit} />}

      {response && !loading && runModel !== modelKey(outcome, predictors, controls) && (
        <p
          role="status"
          data-testid="regression-stale"
          className="rounded-md border border-warning/30 bg-warning-subtle px-3 py-2 text-xs font-medium text-warning"
        >
          The results below are from the previous settings. Click Fit Models to update them.
        </p>
      )}

      {loading && !response && (
        <div className="rounded-lg border border-border bg-surface p-8 text-center text-xs text-ink-muted shadow-card">
          Fitting unadjusted and controlled models and computing VIF diagnostics…
        </div>
      )}

      {hasValidVocabulary && !loading && !error && !response && (
        <div className="rounded-lg border border-dashed border-border-strong bg-surface-subtle p-8 text-center">
          <p className="text-sm font-medium text-ink">
            Choose an outcome, predictors, and confounder controls, then click Fit Models
          </p>
          <p className="mt-1 text-xs text-ink-muted">
            Compares unadjusted BI estimates against a controlled regression model side by side.
          </p>
        </div>
      )}

      {response && (
        <div className="space-y-4">
          {highVifs.length > 0 && (
            <div
              role="alert"
              data-testid="regression-vif-warning"
              className="rounded-lg border border-warning/40 bg-warning-subtle px-4 py-3 text-xs text-ink"
            >
              <span className="font-semibold text-warning">
                ▲ Multicollinearity Warning (<Term id="vif">VIF</Term> ≥ {VIF_WARN_THRESHOLD}):{' '}
              </span>
              {highVifs
                .map((v) => `${v.term} (${v.vif.toFixed(2)})`)
                .join(', ')}
              . Correlated terms inflate standard errors and can make individual
              coefficients unstable.
            </div>
          )}

          {signReversals.length > 0 && (
            <div className="rounded-lg border border-critical/30 bg-critical-subtle px-4 py-3 text-xs text-ink">
              <span className="font-semibold text-critical">
                ● <Term id="confounder">Confounding</Term> Sign Reversal Detected:{' '}
              </span>
              {signReversals.join(', ')} changed direction once controls were added.
            </div>
          )}

          <InterpretationCard
            interpretation={response.interpretation}
            sql={response.sql}
            sqlTitle="Stat Lab · Driver & Confounding"
            onInspectSql={onInspectSql}
          />

          {/* Fit Summary Strip */}
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
            <div className="rounded-lg border border-border bg-surface p-4 shadow-card">
              <div className="text-[11px] font-medium text-ink-muted">
                {runFamily === 'logit' ? (
                  <>
                    Model Fit (<Term id="r_squared">ROC AUC</Term>)
                  </>
                ) : (
                  <>
                    Model Fit (<Term id="r_squared">R²</Term>)
                  </>
                )}
              </div>
              <div className="mt-1 tabular-nums text-xl font-semibold text-ink">
                {runFamily === 'logit'
                  ? formatNum(response.fit.auc, 3)
                  : isFiniteNumber(response.fit.r2)
                    ? `${(response.fit.r2 * 100).toFixed(1)}% (${response.fit.r2.toFixed(3)})`
                    : formatNum(response.fit.auc, 3)}
              </div>
              <div className="mt-1 text-xs text-ink-secondary">
                {runFamily === 'logit'
                  ? 'Discrimination on controlled model'
                  : 'Variance explained by adjusted model'}
              </div>
            </div>

            <div className="rounded-lg border border-border bg-surface p-4 shadow-card">
              <div className="text-[11px] font-medium text-ink-muted">
                Observations (n)
              </div>
              <div className="mt-1 tabular-nums text-xl font-semibold text-ink">
                {formatInt(response.fit.n)}
              </div>
              <div className="mt-1 text-xs text-ink-secondary">
                Complete cases in modeling frame
              </div>
            </div>

            <div className="rounded-lg border border-border bg-surface p-4 shadow-card">
              <div className="text-[11px] font-medium text-ink-muted">
                Max Variance Inflation (<Term id="vif">VIF</Term>)
              </div>
              <div className="mt-1 flex items-center gap-2">
                <span className="tabular-nums text-xl font-semibold text-ink">
                  {formatNum(maxVif, 2)}
                </span>
                <span
                  className={`inline-flex items-center gap-1 rounded-sm border px-1.5 py-0.5 text-[11px] font-semibold ${
                    isFiniteNumber(maxVif) && maxVif >= VIF_WARN_THRESHOLD
                      ? 'border-warning/30 bg-warning-subtle text-warning'
                      : 'border-signal/25 bg-signal-subtle text-signal'
                  }`}
                >
                  <span aria-hidden="true">
                    {isFiniteNumber(maxVif) && maxVif >= VIF_WARN_THRESHOLD ? '▲' : '✓'}
                  </span>
                  {isFiniteNumber(maxVif) && maxVif >= VIF_WARN_THRESHOLD
                    ? 'Elevated (≥ 5)'
                    : 'Low (< 5)'}
                </span>
              </div>
              <div className="mt-1 text-xs text-ink-secondary">
                {response.vif.length} design terms checked
              </div>
            </div>
          </div>

          {/* Forest Plot */}
          <div
            data-testid="regression-forest-plot"
            className="min-w-0 overflow-hidden rounded-lg border border-border bg-surface p-4 shadow-card"
          >
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h4 className="text-xs font-semibold uppercase tracking-wider text-ink-muted">
                  Naive vs. Adjusted Forest Plot
                </h4>
                <p className="mt-0.5 text-xs text-ink-muted">
                  <Term id="confidence_interval">95% confidence intervals</Term> for each term before and after adding controls.
                </p>
              </div>
              <label className="inline-flex cursor-pointer items-center gap-1.5 text-xs text-ink-secondary">
                <input
                  type="checkbox"
                  checked={includeIntercept}
                  onChange={(e) => setIncludeIntercept(e.target.checked)}
                  className="rounded border-border-strong text-accent focus:ring-accent"
                />
                Include intercept
              </label>
            </div>
            <div className="mt-2">
              {forestPlot.count > 0 ? (
                <ChartFrame
                  data={forestPlot.data}
                  layout={forestPlot.layout}
                  heightPx={forestPlot.heightPx}
                />
              ) : (
                <div className="flex h-[200px] items-center justify-center text-xs text-ink-muted">
                  No slope terms to display.
                </div>
              )}
            </div>
          </div>

          {/* Residual Plot + optional Confounder Breakdown */}
          <div
            className={`grid grid-cols-1 gap-4 ${
              showPromoShare && promoSharePlot ? 'lg:grid-cols-2' : ''
            }`}
          >
            <div className="min-w-0 overflow-hidden rounded-lg border border-border bg-surface p-4 shadow-card">
              <h4 className="text-xs font-semibold uppercase tracking-wider text-ink-muted">
                <Term id="residuals">Residuals</Term> vs. Fitted Values
              </h4>
              <p className="mt-0.5 text-xs text-ink-muted">
                {residualCaption(
                  runFamily,
                  response.interpretation.details.statistics?.breusch_pagan_p,
                )}
              </p>
              <div className="mt-2">
                {residualPlot ? (
                  <ChartFrame
                    data={residualPlot.data}
                    layout={residualPlot.layout}
                    heightPx={250}
                  />
                ) : (
                  <div className="flex h-[250px] items-center justify-center text-xs text-ink-muted">
                    Residual diagnostic plot unavailable for this model.
                  </div>
                )}
              </div>
            </div>

            {showPromoShare && promoSharePlot && (
              <div className="min-w-0 overflow-hidden rounded-lg border border-border bg-surface p-4 shadow-card">
                <h4 className="text-xs font-semibold uppercase tracking-wider text-ink-muted">
                  Selection Bias Check · Promo Share by Tier
                </h4>
                <p className="mt-0.5 text-xs text-ink-muted">
                  How often each tier uses the code; unequal use is mixed into the raw comparison.
                </p>
                <div className="mt-2">
                  <ChartFrame
                    data={promoSharePlot.data}
                    layout={promoSharePlot.layout}
                    heightPx={250}
                  />
                </div>
              </div>
            )}
          </div>

          {/* Coefficient & VIF Tables */}
          <div className="grid grid-cols-1 gap-4 xl:grid-cols-3">
            <div className="overflow-x-auto rounded-lg border border-border bg-surface shadow-card xl:col-span-2">
              <div className="border-b border-border bg-surface-subtle px-4 py-2.5 text-[11px] font-semibold uppercase tracking-wider text-ink-muted">
                Coefficient Comparison
              </div>
              <table className="w-full text-left text-xs">
                <thead className="border-b border-border bg-surface-subtle/50 text-[11px] font-semibold text-ink-muted">
                  <tr>
                    <th className="px-4 py-2">Term</th>
                    <th className="px-4 py-2 text-right">
                      Naive Est. (<Term id="confidence_interval">95% CI</Term>)
                    </th>
                    <th className="px-4 py-2 text-right">
                      <Term id="adjusted_association">Adjusted Est.</Term> (95% CI)
                    </th>
                    <th className="px-4 py-2 text-right">
                      Adj. <Term id="p_value">p-Value</Term>
                    </th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {mergedTerms.map((row) => (
                    <tr key={row.term} className="hover:bg-surface-subtle/60">
                      <td className="px-4 py-2 font-mono text-xs font-medium text-ink">
                        <span>{row.term}</span>
                        {row.reversed && (
                          <span className="ml-2 rounded-sm border border-critical/30 bg-critical-subtle px-1.5 py-0.5 font-sans text-[10px] font-semibold text-critical">
                            Sign flip
                          </span>
                        )}
                      </td>
                      <td className="px-4 py-2 text-right tabular-nums text-ink-secondary">
                        {row.naive ? (
                          <span>
                            <span className="font-medium text-ink">
                              {formatCoef(row.naive.estimate, 3, true)}
                            </span>{' '}
                            <span className="text-[11px] text-ink-muted">
                              {formatInterval(row.naive.ci_low, row.naive.ci_high, (v) =>
                                formatCoef(v, 2),
                              )}
                            </span>
                          </span>
                        ) : (
                          '—'
                        )}
                      </td>
                      <td className="px-4 py-2 text-right tabular-nums text-ink-secondary">
                        {row.adjusted ? (
                          <span>
                            <span className="font-semibold text-ink">
                              {formatCoef(row.adjusted.estimate, 3, true)}
                            </span>{' '}
                            <span className="text-[11px] text-ink-muted">
                              {formatInterval(
                                row.adjusted.ci_low,
                                row.adjusted.ci_high,
                                (v) => formatCoef(v, 2),
                              )}
                            </span>
                          </span>
                        ) : (
                          '—'
                        )}
                      </td>
                      <td className="px-4 py-2 text-right tabular-nums text-ink">
                        {row.adjusted ? formatPValue(row.adjusted.p_value) : '—'}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            <div className="overflow-x-auto rounded-lg border border-border bg-surface shadow-card">
              <div className="border-b border-border bg-surface-subtle px-4 py-2.5 text-[11px] font-semibold uppercase tracking-wider text-ink-muted">
                <Term id="vif">VIF</Term> Diagnostics
              </div>
              <table className="w-full text-left text-xs">
                <thead className="border-b border-border bg-surface-subtle/50 text-[11px] font-semibold text-ink-muted">
                  <tr>
                    <th className="px-4 py-2">Term</th>
                    <th className="px-4 py-2 text-right">VIF</th>
                    <th className="px-4 py-2 text-right">Status</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {response.vif.length === 0 ? (
                    <tr>
                      <td colSpan={3} className="px-4 py-4 text-center text-ink-muted">
                        Single predictor (VIF not applicable).
                      </td>
                    </tr>
                  ) : (
                    response.vif.map((entry) => {
                      const flagged = entry.vif >= VIF_WARN_THRESHOLD;
                      return (
                        <tr key={entry.term} className="hover:bg-surface-subtle/60">
                          <td className="px-4 py-2 font-mono text-xs text-ink">
                            {entry.term}
                          </td>
                          <td className="px-4 py-2 text-right tabular-nums font-semibold text-ink">
                            {formatNum(entry.vif, 2)}
                          </td>
                          <td className="px-4 py-2 text-right">
                            <span
                              className={`inline-flex items-center gap-1 rounded-sm border px-1.5 py-0.5 text-[11px] font-medium ${
                                flagged
                                  ? 'border-warning/30 bg-warning-subtle text-warning'
                                  : 'border-signal/25 bg-signal-subtle text-signal'
                              }`}
                            >
                              <span aria-hidden="true">{flagged ? '▲' : '✓'}</span>
                              {flagged ? 'Warning' : 'OK'}
                            </span>
                          </td>
                        </tr>
                      );
                    })
                  )}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
