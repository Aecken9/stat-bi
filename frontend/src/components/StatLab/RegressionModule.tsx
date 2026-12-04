import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import type { Data, Layout } from 'plotly.js';
import { post } from '../../api/client';
import { theme } from '../../theme';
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
  formatOutcomeLabel,
  formatPredictorLabel,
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

export interface RegressionModuleProps {
  filters: Filters;
  options: StatLabOptionsResponse | null;
  loadingOptions?: boolean;
  preset: StatLabPreset | null;
  onInspectSql: (title: string, traces: SqlTraceEntry[]) => void;
}

const VIF_WARN_THRESHOLD = 5;

function parseStringList(value: unknown, fallback: string[]): string[] {
  if (!Array.isArray(value)) return fallback;
  const cleaned = value.filter(
    (entry): entry is string => typeof entry === 'string' && entry.length > 0,
  );
  return cleaned.length > 0 ? Array.from(new Set(cleaned)) : fallback;
}

export function RegressionModule({
  filters,
  options,
  loadingOptions = false,
  preset,
  onInspectSql,
}: RegressionModuleProps) {
  const [outcome, setOutcome] = useState<string>('net_margin');
  const [predictors, setPredictors] = useState<string[]>(['promo']);
  const [controls, setControls] = useState<string[]>(['tenure_days', 'tier']);
  const [includeIntercept, setIncludeIntercept] = useState<boolean>(false);

  const [response, setResponse] = useState<RegressionResponse | null>(null);
  const [runFamily, setRunFamily] = useState<'ols' | 'logit'>('ols');
  const [loading, setLoading] = useState<boolean>(false);
  const [error, setError] = useState<ModuleErrorState | null>(null);

  const abortRef = useRef<AbortController | null>(null);
  const lastDatasetRef = useRef<string>(filters.dataset);
  const optionsRef = useRef<StatLabOptionsResponse | null>(options);
  optionsRef.current = options;

  const outcomeOptions = useMemo(
    () => options?.regression.outcomes ?? [],
    [options],
  );
  const allPredictorOptions = useMemo(
    () => options?.regression.predictors ?? [],
    [options],
  );
  const activeOutcomeMeta = useMemo(
    () => outcomeOptions.find((o) => o.name === outcome) ?? outcomeOptions[0] ?? null,
    [outcomeOptions, outcome],
  );
  const family: 'ols' | 'logit' = activeOutcomeMeta?.family ?? 'ols';
  const activeGrain = activeOutcomeMeta?.grain ?? 'row';
  const featureOptions = useMemo(
    () => allPredictorOptions.filter((feat) => feat.name !== outcome),
    [allPredictorOptions, outcome],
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

  useEffect(() => {
    const datasetChanged = lastDatasetRef.current !== filters.dataset;
    if (datasetChanged) {
      lastDatasetRef.current = filters.dataset;
      abortRef.current?.abort();
      setResponse(null);
      setError(null);
      setLoading(false);
    }

    if (preset && preset.module === 'regression') return;
    if (!options || options.dataset !== filters.dataset) return;

    const validOutcomes = options.regression.outcomes;
    const outcomeStillValid = validOutcomes.some((o) => o.name === outcome);
    if (outcomeStillValid && !datasetChanged) return;

    if (filters.dataset === 'novacart') {
      setOutcome('net_margin');
      setPredictors(['promo']);
      setControls(['tenure_days', 'tier']);
      return;
    }

    const firstOutcome = validOutcomes[0];
    const nextOutcome = firstOutcome?.name ?? '';
    const nextGrain = firstOutcome?.grain ?? 'row';
    const compatible = options.regression.predictors.filter(
      (p) => p.name !== nextOutcome && p.grains.includes(nextGrain),
    );
    setOutcome(nextOutcome);
    setPredictors(compatible[0] ? [compatible[0].name] : []);
    setControls([]);
  }, [filters.dataset, options, preset, outcome]);

  useEffect(() => {
    if (!preset || preset.module !== 'regression') return;

    const p = preset.params;
    const nextOutcome =
      typeof p.outcome === 'string' && p.outcome.length > 0
        ? p.outcome
        : 'net_margin';
    const matchedOutcome = optionsRef.current?.regression.outcomes.find(
      (o) => o.name === nextOutcome,
    );
    const nextFamily: 'ols' | 'logit' =
      matchedOutcome?.family ?? (nextOutcome === 'converted' ? 'logit' : 'ols');
    const nextPredictors = parseStringList(p.predictors, ['promo']);
    const nextControls = parseStringList(p.controls, []).filter(
      (c) => !nextPredictors.includes(c),
    );

    setOutcome(nextOutcome);
    setPredictors(nextPredictors);
    setControls(nextControls);

    const controller = executeRun({
      filters: preset.filters,
      outcome: nextOutcome,
      predictors: nextPredictors,
      controls: nextControls,
      family: nextFamily,
    });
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
    const nextOutcomeOpt = outcomeOptions.find((o) => o.name === nextOutcome);
    const nextGrain = nextOutcomeOpt?.grain ?? 'row';
    const allowedSet = new Set(
      allPredictorOptions
        .filter((f) => f.name !== nextOutcome && f.grains.includes(nextGrain))
        .map((f) => f.name),
    );

    setPredictors((prev) => {
      const filtered = prev.filter((item) => allowedSet.has(item));
      if (filtered.length > 0) return filtered;
      if (allowedSet.has('channel')) return ['channel'];
      const first = Array.from(allowedSet)[0];
      return first ? [first] : [];
    });
    setControls((prev) => prev.filter((item) => allowedSet.has(item)));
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
    outcomeOptions.length > 0 && featureOptions.length > 0;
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
        {!loadingOptions && options && !hasValidVocabulary ? (
          <div className="rounded-md border border-dashed border-border-strong bg-surface-subtle p-4 text-xs text-ink-muted">
            Regression modeling requires at least one numeric outcome and one
            predictor column.
          </div>
        ) : (
          <>
            <div className="flex flex-wrap items-end gap-4">
              <div className="min-w-[210px] flex-1">
                <div className="flex items-center justify-between gap-2">
                  <label
                    htmlFor="regression-outcome"
                    className="text-[11px] font-semibold uppercase tracking-wider text-ink-muted"
                  >
                    Outcome (Y)
                  </label>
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
                  disabled={loadingOptions || outcomeOptions.length === 0}
                  onChange={(e) => handleOutcomeChange(e.target.value)}
                  className="mt-1.5 w-full rounded-md border border-border bg-surface-subtle px-3 py-2 text-xs font-medium text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:opacity-60"
                >
                  {outcomeOptions.map((opt) => (
                    <option key={opt.name} value={opt.name}>
                      {formatOutcomeLabel(opt.name)}
                    </option>
                  ))}
                </select>
              </div>

              <div className="w-[200px]">
                <div className="flex items-center justify-between gap-2">
                  <label
                    htmlFor="regression-family"
                    className="text-[11px] font-semibold uppercase tracking-wider text-ink-muted"
                  >
                    Model Family
                  </label>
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
                disabled={
                  loading ||
                  loadingOptions ||
                  !hasValidVocabulary ||
                  predictors.length === 0
                }
                className="inline-flex items-center gap-2 rounded-md bg-accent px-4 py-2 text-xs font-semibold text-surface shadow-card transition-colors hover:bg-accent-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:cursor-not-allowed disabled:opacity-60"
              >
                {loading ? 'Fitting…' : 'Fit Models'}
              </button>
            </div>

            <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
              <div>
                <div className="flex items-center justify-between">
                  <span className="text-[11px] font-semibold uppercase tracking-wider text-ink-muted">
                    Primary Predictors (Naive &amp; Adjusted)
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
                        {formatPredictorLabel(feat.name)}
                      </button>
                    );
                  })}
                </div>
              </div>

              <div>
                <div className="flex items-center justify-between">
                  <span className="text-[11px] font-semibold uppercase tracking-wider text-ink-muted">
                    Confounder Controls (Adjusted Model Only)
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
                        {formatPredictorLabel(feat.name)}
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

      {loading && !response && (
        <div className="rounded-lg border border-border bg-surface p-8 text-center text-xs text-ink-muted shadow-card">
          Fitting unadjusted and controlled models and computing VIF diagnostics…
        </div>
      )}

      {!loading && !error && !response && (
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
                ▲ Multicollinearity Warning (VIF ≥ {VIF_WARN_THRESHOLD}):{' '}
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
                ● Confounding Sign Reversal Detected:{' '}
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
                {runFamily === 'logit' ? 'Model Fit (ROC AUC)' : 'Model Fit (R²)'}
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
                Max Variance Inflation (VIF)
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
          <div className="min-w-0 overflow-hidden rounded-lg border border-border bg-surface p-4 shadow-card">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h4 className="text-xs font-semibold uppercase tracking-wider text-ink-muted">
                  Naive vs. Adjusted Forest Plot
                </h4>
                <p className="mt-0.5 text-xs text-ink-muted">
                  95% confidence intervals for each term before and after adding controls.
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
              promoSharePlot ? 'lg:grid-cols-2' : ''
            }`}
          >
            <div className="min-w-0 overflow-hidden rounded-lg border border-border bg-surface p-4 shadow-card">
              <h4 className="text-xs font-semibold uppercase tracking-wider text-ink-muted">
                Residuals vs. Fitted Values
              </h4>
              <p className="mt-0.5 text-xs text-ink-muted">
                Fan-shaped spread indicates heteroscedasticity (robust HC3 errors applied).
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

            {promoSharePlot && (
              <div className="min-w-0 overflow-hidden rounded-lg border border-border bg-surface p-4 shadow-card">
                <h4 className="text-xs font-semibold uppercase tracking-wider text-ink-muted">
                  Selection Bias Check · Promo Share by Tier
                </h4>
                <p className="mt-0.5 text-xs text-ink-muted">
                  Unequal promo adoption across customer tiers drives the naive bias.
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
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
            <div className="overflow-x-auto rounded-lg border border-border bg-surface shadow-card lg:col-span-2">
              <div className="border-b border-border bg-surface-subtle px-4 py-2.5 text-[11px] font-semibold uppercase tracking-wider text-ink-muted">
                Coefficient Comparison
              </div>
              <table className="w-full text-left text-xs">
                <thead className="border-b border-border bg-surface-subtle/50 text-[11px] font-semibold text-ink-muted">
                  <tr>
                    <th className="px-4 py-2">Term</th>
                    <th className="px-4 py-2 text-right">Naive Est. (95% CI)</th>
                    <th className="px-4 py-2 text-right">Adjusted Est. (95% CI)</th>
                    <th className="px-4 py-2 text-right">Adj. p-Value</th>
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
                              {formatNum(row.naive.estimate, 3, true)}
                            </span>{' '}
                            <span className="text-[11px] text-ink-muted">
                              {formatInterval(row.naive.ci_low, row.naive.ci_high, (v) =>
                                v.toFixed(2),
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
                              {formatNum(row.adjusted.estimate, 3, true)}
                            </span>{' '}
                            <span className="text-[11px] text-ink-muted">
                              {formatInterval(
                                row.adjusted.ci_low,
                                row.adjusted.ci_high,
                                (v) => v.toFixed(2),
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
                VIF Diagnostics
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
