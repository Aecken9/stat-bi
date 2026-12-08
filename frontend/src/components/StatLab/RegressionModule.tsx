import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import type { Data, Layout } from 'plotly.js';
import { post } from '../../api/client';
import { semanticColors, theme } from '../../theme';
import { ConceptButton, EvidenceBadge, Term } from '../explain';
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
  metricUnit,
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
/** Short y-axis names for the sensitivity dot plot; the table keeps the server's labels. */
const SENSITIVITY_SHORT: Record<string, string> = {
  main: 'Shown model',
  robust_huber: 'Robust (Huber)',
  without_wholesale: 'Without wholesale',
  per_customer: 'Per customer',
};
/** Treatment VIF at which the controls explain 60% of the treatment (backend TREATMENT_VIF_WARN). */
const TREATMENT_VIF_WARN = 2.5;
/** NovaCart columns that exist per customer (outcome_basis per_customer, API.md pin 7). */
const CUSTOMER_FEATURES = new Set(['promo', 'tenure_days', 'tier', 'region', 'is_wholesale']);
/** NovaCart outcomes that can be summed per customer. */
const CUSTOMER_OUTCOMES = new Set(['net_margin', 'gross_revenue']);
const MINUS = '−';

type ControlRole = 'pre_treatment' | 'post_treatment';
type OutcomeBasis = 'per_order' | 'per_customer';
type SensitivityRow = NonNullable<RegressionResponse['sensitivity']>[number];

interface ModelOptions {
  roles: Record<string, ControlRole>;
  basis: OutcomeBasis | null;
  excludeWholesale: boolean;
}

/**
 * Plain name for a model term (LANGUAGE.md §4): `tenure_days` reads "Customer Tenure (days)" and
 * `tier[Plus]` reads "Customer Tier: Plus". The intercept and upload column names stay as they are.
 */
function formatTermLabel(dataset: string, term: string): string {
  if (term === 'Intercept') return term;
  const match = /^([^[]+)\[(?:T\.)?(.+)\]$/.exec(term);
  return match
    ? `${predictorLabel(dataset, match[1])}: ${match[2]}`
    : predictorLabel(dataset, term);
}

/**
 * How many of the largest Cook's distances (sorted, largest first) stand apart from the rest:
 * the rows above the widest ratio gap, when that gap is at least 3x. Zero when no gap is that wide.
 */
function dominantRowCount(distances: number[]): number {
  let best = 0;
  let bestRatio = 3;
  for (let i = 0; i + 1 < distances.length; i += 1) {
    const ratio = distances[i] / distances[i + 1];
    if (Number.isFinite(ratio) && ratio >= bestRatio) {
      best = i + 1;
      bestRatio = ratio;
    }
  }
  return best;
}

/** About three significant figures with a real minus sign (LANGUAGE.md §3). */
function sig3(value: number): string {
  const magnitude = Math.abs(value);
  const text =
    magnitude >= 1000
      ? new Intl.NumberFormat('en-US', { maximumFractionDigits: 0 }).format(magnitude)
      : magnitude >= 100
        ? magnitude.toFixed(0)
        : magnitude >= 10
          ? magnitude.toFixed(1)
          : magnitude >= 0.01 || magnitude === 0
            ? magnitude.toFixed(2)
            : magnitude.toPrecision(2);
  return text;
}

/** A coefficient on a card: dollars for NovaCart money outcomes, an odds ratio for logit. */
function formatEffect(value: number | null | undefined, family: string, usd: boolean): string {
  if (!isFiniteNumber(value)) return 'n/a';
  if (family === 'logit') return `OR ${sig3(Math.exp(Math.min(value, 700)))}`;
  const sign = value < 0 ? MINUS : '+';
  return `${sign}${usd ? '$' : ''}${sig3(value)}`;
}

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
function modelKey(
  outcome: string,
  predictors: string[],
  controls: string[],
  options: ModelOptions,
): string {
  const roles = [...controls].sort().map((c) => options.roles[c] ?? 'pre_treatment');
  return JSON.stringify([
    outcome,
    [...predictors].sort(),
    [...controls].sort(),
    roles,
    options.basis ?? 'per_order',
    options.excludeWholesale,
  ]);
}

/** The model options a request carries, as the form keeps them. */
function requestOptions(payload: RegressionRequest): ModelOptions {
  return {
    roles: (payload.control_roles ?? {}) as Record<string, ControlRole>,
    basis: payload.outcome_basis ?? null,
    excludeWholesale: payload.exclude_segment === 'wholesale',
  };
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
  const [controlRoles, setControlRoles] = useState<Record<string, ControlRole>>({});
  const [outcomeBasis, setOutcomeBasis] = useState<OutcomeBasis>('per_order');
  const [excludeWholesale, setExcludeWholesale] = useState<boolean>(false);
  const [standardized, setStandardized] = useState<boolean>(false);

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
  const novaCart = isNovaCart(dataset);
  // Per-customer outcomes and the wholesale switch exist for NovaCart's order outcomes only.
  const basisAvailable = novaCart && family === 'ols' && CUSTOMER_OUTCOMES.has(outcome);
  const wholesaleAvailable = novaCart && activeGrain === 'order';
  const basis: OutcomeBasis | null = basisAvailable ? outcomeBasis : null;
  const perCustomer = basis === 'per_customer';
  const formOptions: ModelOptions = {
    roles: controlRoles,
    basis,
    excludeWholesale: wholesaleAvailable && excludeWholesale,
  };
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
        setRunModel(
          modelKey(
            payload.outcome,
            payload.predictors,
            payload.controls ?? [],
            requestOptions(payload),
          ),
        );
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
    const sent = requestOptions(presetRequest<RegressionRequest>(preset));
    setControlRoles(sent.roles);
    setOutcomeBasis(sent.basis ?? 'per_order');
    setExcludeWholesale(sent.excludeWholesale);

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

  const handleBasisChange = (next: OutcomeBasis) => {
    setOutcomeBasis(next);
    if (next === 'per_customer') {
      // Session columns (channel, device) have no single value per customer.
      setPredictors((prev) => prev.filter((name) => CUSTOMER_FEATURES.has(name)));
      setControls((prev) => prev.filter((name) => CUSTOMER_FEATURES.has(name)));
    }
  };

  const setRole = (control: string, role: ControlRole) => {
    setControlRoles((prev) => ({ ...prev, [control]: role }));
  };

  const handleSubmit = () => {
    if (predictors.length === 0) {
      setError({
        code: 'bad_filter',
        message: 'Select at least one predictor variable to fit the regression model.',
      });
      return;
    }
    const roles = Object.fromEntries(
      controls.map((name) => [name, controlRoles[name] ?? 'pre_treatment']),
    );
    executeRun({
      filters,
      outcome,
      predictors,
      controls,
      family,
      ...(controls.length > 0 ? { control_roles: roles } : {}),
      ...(basis ? { outcome_basis: basis } : {}),
      ...(formOptions.excludeWholesale ? { exclude_segment: 'wholesale' as const } : {}),
    });
  };

  const charts = (response?.charts ?? {}) as RegressionChartsPayload;
  const hasStandardized = Boolean(
    response?.standardized &&
      response.standardized.some((c, i) => c.estimate !== response.adjusted[i]?.estimate),
  );
  const showStandardized = standardized && hasStandardized;
  const ranOutcome = runModel ? ((JSON.parse(runModel) as unknown[])[0] as string) : outcome;
  const usd = metricUnit(dataset, ranOutcome) === 'usd';
  const treatmentTerm = response?.treatment ?? response?.adjusted[1]?.term ?? null;
  // Plain name for prose (LANGUAGE.md §4): `channel[Paid Social]` reads "Channel: Paid Social".
  const treatmentName = treatmentTerm ? formatTermLabel(dataset, treatmentTerm) : null;
  const treatmentCoef = useMemo(
    () => response?.adjusted.find((c) => c.term === treatmentTerm) ?? null,
    [response, treatmentTerm],
  );
  const sensitivityRows: SensitivityRow[] = useMemo(
    () => response?.sensitivity ?? [],
    [response],
  );

  const sensitivityPlot = useMemo(() => {
    if (sensitivityRows.length < 2) return null;
    const rows = sensitivityRows.slice().reverse(); // main on top
    const colorOf = (kind: string) =>
      kind === 'main' ? theme.colors.adjusted : theme.colors.raw;
    const data: Data[] = [
      {
        type: 'scatter',
        mode: 'markers',
        x: rows.map((r) => r.estimate),
        y: rows.map((_, i) => i),
        marker: {
          size: 10,
          color: rows.map((r) => colorOf(r.kind)),
          symbol: rows.map((r) => (r.kind === 'main' ? 'diamond' : 'circle')),
        },
        error_x: {
          type: 'data',
          symmetric: false,
          array: rows.map((r) => (isFiniteNumber(r.ci_high) ? r.ci_high - r.estimate : 0)),
          arrayminus: rows.map((r) => (isFiniteNumber(r.ci_low) ? r.estimate - r.ci_low : 0)),
          color: theme.colors.textMuted,
          thickness: 1.75,
          width: 4,
        },
        customdata: rows.map((r) => [
          r.label,
          formatInterval(r.ci_low, r.ci_high, (v) => v.toFixed(2)),
          formatInt(r.n),
        ]),
        hovertemplate:
          '<b>%{customdata[0]}</b><br>Estimate: %{x:.2f}<br>95% CI: %{customdata[1]}<br>n = %{customdata[2]}<extra></extra>',
      },
    ];
    const layout: Partial<Layout> = {
      showlegend: false,
      margin: { l: 150, r: 20, t: 12, b: 44 },
      xaxis: {
        title: { text: usd ? 'Treatment estimate (USD, 95% CI)' : 'Treatment estimate (95% CI)' },
        zeroline: false,
      },
      yaxis: {
        tickmode: 'array',
        tickvals: rows.map((_, i) => i),
        ticktext: rows.map((r) => SENSITIVITY_SHORT[r.kind] ?? r.kind),
        zeroline: false,
        range: [-0.6, rows.length - 0.4],
      },
      shapes: [
        {
          type: 'line',
          x0: 0,
          x1: 0,
          y0: -0.6,
          y1: rows.length - 0.4,
          line: { color: theme.colors.textMuted, width: 1.25, dash: 'dash' },
        },
      ],
    };
    return { data, layout, heightPx: Math.max(190, rows.length * 44 + 70) };
  }, [sensitivityRows, usd]);

  const influencePlot = useMemo(() => {
    const influence = response?.influence;
    if (!influence || influence.top_rows.length === 0) return null;
    // A log axis cannot show a zero or negative distance (log10(0) is -Infinity): leave those out.
    const rows = influence.top_rows.filter((r) => isFiniteNumber(r.cooks_d) && r.cooks_d > 0);
    if (rows.length === 0) return null;
    const flagged = (d: number) => d > influence.threshold;
    const labels = rows.map((r) => `#${r.row_id}`);
    const distances = rows.map((r) => r.cooks_d);
    // Log scale: dots on stems from the axis floor, since a bar's height means nothing there.
    const logLow = Math.log10(Math.min(influence.threshold, ...distances)) - 0.3;
    const logHigh = Math.log10(Math.max(influence.threshold, ...distances)) + 0.2;
    const floor = 10 ** logLow;
    const data: Data[] = [
      {
        type: 'scatter',
        mode: 'lines',
        x: labels.flatMap((label) => [label, label, null]),
        y: distances.flatMap((d) => [floor, d, null]),
        line: { color: theme.colors.border, width: 2 },
        hoverinfo: 'skip',
      },
      {
        type: 'scatter',
        mode: 'markers',
        x: labels,
        y: distances,
        marker: {
          size: 10,
          color: rows.map((r) => (flagged(r.cooks_d) ? theme.colors.caution : theme.colors.raw)),
        },
        customdata: rows.map((r) => [
          isFiniteNumber(r.outcome) ? r.outcome.toFixed(2) : 'n/a',
          isFiniteNumber(r.leverage) ? r.leverage.toFixed(4) : 'n/a',
        ]),
        hovertemplate:
          "<b>Row %{x}</b><br>Cook's distance: %{y:.4f}<br>Outcome: %{customdata[0]}<br>Leverage: %{customdata[1]}<extra></extra>",
      },
    ];
    const layout: Partial<Layout> = {
      showlegend: false,
      margin: { l: 56, r: 16, t: 12, b: 56 },
      xaxis: { title: { text: 'Row (largest first)' }, type: 'category' },
      yaxis: {
        title: { text: "Cook's distance" },
        type: 'log',
        // Wide enough for the 4/n line; ticks at powers of ten only, so no bare "5" or "2".
        range: [logLow, logHigh],
        dtick: 1,
      },
      shapes: [
        {
          type: 'line',
          xref: 'paper',
          x0: 0,
          x1: 1,
          y0: influence.threshold,
          y1: influence.threshold,
          line: { color: theme.colors.textMuted, width: 1.25, dash: 'dash' },
        },
      ],
    };
    return { data, layout };
  }, [response]);

  const { mergedTerms, signReversals } = useMemo(() => {
    if (!response) return { mergedTerms: [], signReversals: [] as string[] };
    const naiveMap = new Map<string, Coef>();
    for (const c of response.naive) naiveMap.set(c.term, c);
    const adjMap = new Map<string, Coef>();
    const adjustedCoefs =
      showStandardized && response.standardized ? response.standardized : response.adjusted;
    for (const c of adjustedCoefs) adjMap.set(c.term, c);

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
      signReversals: rows.filter((r) => r.reversed).map((r) => formatTermLabel(dataset, r.term)),
    };
  }, [response, showStandardized, dataset]);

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
    const tickLabels = visibleRows.map((r) => formatTermLabel(dataset, r.term));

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
          formatTermLabel(dataset, row.term),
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
          formatTermLabel(dataset, row.term),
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
          color: theme.colors.raw,
          symbol: 'circle-open',
          line: { width: 2, color: theme.colors.raw },
        },
        error_x: {
          type: 'data',
          symmetric: false,
          array: naiveErrPlus,
          arrayminus: naiveErrMinus,
          color: theme.colors.raw,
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
            (runFamily === 'logit'
              ? 'Log-Odds Coefficient (95% CI)'
              : 'Estimate (95% CI)') +
            (showStandardized ? ' · adjusted numeric inputs per 2 SD' : ''),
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
  }, [mergedTerms, includeIntercept, runFamily, showStandardized, dataset]);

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
                    const disabled =
                      !feat.grains.includes(activeGrain) ||
                      (perCustomer && !CUSTOMER_FEATURES.has(feat.name));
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
                    const disabled =
                      !feat.grains.includes(activeGrain) ||
                      (perCustomer && !CUSTOMER_FEATURES.has(feat.name));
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

            {controls.length > 0 && (
              <fieldset
                data-testid="regression-control-roles"
                className="rounded-md border border-border bg-surface-subtle px-3 py-2.5"
              >
                <legend className="px-1 text-[11px] font-semibold uppercase tracking-wider text-ink-muted">
                  When was each control measured?
                </legend>
                <p className="text-xs text-ink-muted">
                  Hold equal only what was fixed before the treatment. A control the treatment can
                  move (a <Term id="mediator">mediator</Term>) or that both sides move (a{' '}
                  <Term id="collider">collider</Term>) biases the estimate.
                </p>
                <div className="mt-2 flex flex-wrap gap-x-5 gap-y-2">
                  {controls.map((name) => (
                    <label key={name} className="inline-flex items-center gap-2 text-xs text-ink">
                      <span className="font-medium">{predictorLabel(dataset, name)}</span>
                      <select
                        data-testid={`regression-role-${name}`}
                        value={controlRoles[name] ?? 'pre_treatment'}
                        onChange={(e) => setRole(name, e.target.value as ControlRole)}
                        className="rounded-md border border-border bg-surface px-2 py-1 text-xs text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                      >
                        <option value="pre_treatment">Before treatment</option>
                        <option value="post_treatment">After treatment</option>
                      </select>
                    </label>
                  ))}
                </div>
              </fieldset>
            )}

            {(basisAvailable || wholesaleAvailable) && (
              <div className="flex flex-wrap items-center gap-x-6 gap-y-2 text-xs">
                {basisAvailable && (
                  <label className="inline-flex items-center gap-2 text-ink">
                    <span className="text-[11px] font-semibold uppercase tracking-wider text-ink-muted">
                      Outcome per
                    </span>
                    <select
                      data-testid="regression-outcome-basis"
                      value={outcomeBasis}
                      onChange={(e) => handleBasisChange(e.target.value as OutcomeBasis)}
                      className="rounded-md border border-border bg-surface-subtle px-2 py-1 text-xs text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                    >
                      <option value="per_order">Order (buyers only)</option>
                      <option value="per_customer">Customer (non-buyers count as $0)</option>
                    </select>
                  </label>
                )}
                {wholesaleAvailable && (
                  <label className="inline-flex cursor-pointer items-center gap-1.5 text-ink-secondary">
                    <input
                      type="checkbox"
                      data-testid="regression-exclude-wholesale"
                      checked={excludeWholesale}
                      onChange={(e) => setExcludeWholesale(e.target.checked)}
                      className="rounded border-border-strong text-accent focus:ring-accent"
                    />
                    Leave out wholesale accounts
                  </label>
                )}
              </div>
            )}
          </>
        )}
      </form>

      {error && <ModuleErrorBanner error={error} onRetry={handleSubmit} />}

      {response && !loading && runModel !== modelKey(outcome, predictors, controls, formOptions) && (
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
          {/* What this model can and cannot say (D16), with the driver vs confounder concept */}
          <div
            data-testid="regression-evidence"
            className="flex flex-wrap items-start gap-3 rounded-lg border px-4 py-3 text-xs text-ink"
            style={{
              background: semanticColors.adjusted.bg,
              borderColor: semanticColors.adjusted.border,
            }}
          >
            <EvidenceBadge
              level={response.interpretation.evidence_level ?? 'adjusted_association'}
            />
            <p className="min-w-0 flex-1">
              This is an <Term id="adjusted_association">adjusted association</Term>: what is left
              of the {treatmentName ?? 'driver'} gap once the controls are held equal. A{' '}
              <Term id="confounder">confounder</Term> you did not include can still explain it, so
              it is not the effect of {treatmentName ?? 'the driver'}. A randomized holdout
              settles it.
            </p>
            <ConceptButton id="driver_vs_confounder" label="Explain drivers vs. confounders" />
          </div>

          {response.plausibility_warning && (
            <div
              role="alert"
              data-testid="regression-plausibility"
              className="rounded-lg border px-4 py-3 text-xs text-ink"
              style={{
                background: semanticColors.caution.bg,
                borderColor: semanticColors.caution.border,
              }}
            >
              <span className="font-semibold" style={{ color: semanticColors.caution.fg }}>
                ▲ Implausible size:{' '}
              </span>
              {response.plausibility_warning}
            </div>
          )}

          {(response.control_warnings ?? []).length > 0 && (
            <div
              role="alert"
              data-testid="regression-control-warnings"
              className="space-y-1 rounded-lg border px-4 py-3 text-xs text-ink"
              style={{
                background: semanticColors.caution.bg,
                borderColor: semanticColors.caution.border,
              }}
            >
              {(response.control_warnings ?? []).map((w) => (
                <p key={w.control}>
                  <span className="font-semibold" style={{ color: semanticColors.caution.fg }}>
                    ▲ Post-treatment control:{' '}
                  </span>
                  {w.message}
                </p>
              ))}
            </div>
          )}

          {isFiniteNumber(response.treatment_vif) &&
            response.treatment_vif >= TREATMENT_VIF_WARN && (
              <div
                role="alert"
                data-testid="regression-overlap-warning"
                className="rounded-lg border px-4 py-3 text-xs text-ink"
                style={{
                  background: semanticColors.caution.bg,
                  borderColor: semanticColors.caution.border,
                }}
              >
                <span className="font-semibold" style={{ color: semanticColors.caution.fg }}>
                  ▲ Overlap warning (<Term id="vif">VIF</Term>{' '}
                  {formatNum(response.treatment_vif, 2)}):{' '}
                </span>
                the controls explain{' '}
                {Math.max(0, 100 * (1 - 1 / response.treatment_vif)).toFixed(0)}% of{' '}
                {treatmentName ?? 'the treatment'}, so the adjusted estimate rests on the few rows
                where they disagree.
              </div>
            )}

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
                .map((v) => `${formatTermLabel(dataset, v.term)} (${v.vif.toFixed(2)})`)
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
              {(response.control_warnings ?? []).length > 0 &&
                ' A control marked as measured after the treatment can create a reversal on its own, so read this with the warning above.'}
            </div>
          )}

          <InterpretationCard
            interpretation={response.interpretation}
            sql={response.sql}
            sqlTitle="Stat Lab · Driver & Confounding"
            onInspectSql={onInspectSql}
          />

          {/* Treatment summary: the adjusted association and how far to trust it */}
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-4">
            <div
              data-testid="regression-treatment-card"
              className="rounded-lg border border-border bg-surface p-4 shadow-card"
            >
              <div className="text-[11px] font-medium text-ink-muted">
                <Term id="adjusted_association">Adjusted association</Term>
                {treatmentName ? ` · ${treatmentName}` : ''}
              </div>
              <div
                className="mt-1 tabular-nums text-xl font-semibold"
                style={{ color: theme.colors.adjusted }}
              >
                {formatEffect(treatmentCoef?.estimate, runFamily, usd)}
              </div>
              <div className="mt-1 text-xs text-ink-secondary">
                <Term id="confidence_interval">95% CI</Term>{' '}
                {treatmentCoef
                  ? formatInterval(treatmentCoef.ci_low, treatmentCoef.ci_high, (v) =>
                      formatEffect(v, runFamily, usd),
                    )
                  : 'n/a'}
                {response.clustered_by ? ' · errors clustered by customer' : ''}
              </div>
            </div>

            <div
              data-testid="regression-evalue-card"
              className="rounded-lg border border-border bg-surface p-4 shadow-card"
            >
              <div
                className="text-[11px] font-medium text-ink-muted"
                title="E-value (VanderWeele & Ding 2017): the risk ratio a hidden confounder would need with both the treatment and the outcome to explain the association away."
              >
                Hidden-confounder strength needed (E-value)
              </div>
              <div className="mt-1 tabular-nums text-xl font-semibold text-ink">
                {response.e_value ? sig3(response.e_value.estimate) : 'n/a'}
              </div>
              <div className="mt-1 text-xs text-ink-secondary">
                {response.e_value
                  ? !isFiniteNumber(response.e_value.ci_limit)
                    ? 'No value for the interval.'
                    : response.e_value.ci_limit === 1
                      ? 'The interval already includes no association.'
                      : `${sig3(response.e_value.ci_limit)} for the 95% CI to include no association. Larger is sturdier.`
                  : 'Not available for this model.'}
              </div>
            </div>

            <div className="rounded-lg border border-border bg-surface p-4 shadow-card">
              <div className="text-[11px] font-medium text-ink-muted">
                Treatment explained by controls (<Term id="vif">VIF</Term>)
              </div>
              <div className="mt-1 flex items-center gap-2">
                <span className="tabular-nums text-xl font-semibold text-ink">
                  {formatNum(response.treatment_vif, 2)}
                </span>
                {isFiniteNumber(response.treatment_vif) && (
                  <span
                    className="inline-flex items-center gap-1 rounded-sm border px-1.5 py-0.5 text-[11px] font-semibold"
                    style={
                      response.treatment_vif >= TREATMENT_VIF_WARN
                        ? {
                            color: semanticColors.caution.fg,
                            background: semanticColors.caution.bg,
                            borderColor: semanticColors.caution.border,
                          }
                        : undefined
                    }
                  >
                    {response.treatment_vif >= TREATMENT_VIF_WARN ? '▲ Little independent variation' : '✓ Enough independent variation'}
                  </span>
                )}
              </div>
              <div className="mt-1 text-xs text-ink-secondary">
                {isFiniteNumber(response.treatment_vif)
                  ? `Controls explain ${Math.max(0, 100 * (1 - 1 / response.treatment_vif)).toFixed(0)}% of the treatment.`
                  : 'n/a'}
              </div>
            </div>

            <div className="rounded-lg border border-border bg-surface p-4 shadow-card">
              <div className="text-[11px] font-medium text-ink-muted">Observations (n)</div>
              <div className="mt-1 tabular-nums text-xl font-semibold text-ink">
                {formatInt(response.fit.n)}
              </div>
              <div className="mt-1 text-xs text-ink-secondary">
                {response.outcome_basis === 'per_customer'
                  ? 'Customers, non-buyers included'
                  : response.outcome_basis === 'per_order'
                    ? 'Orders (buyers only)'
                    : 'Complete rows'}
                {response.exclude_segment === 'wholesale' ? ', wholesale left out' : ''}
                {isFiniteNumber(response.rows_dropped) && response.rows_dropped > 0
                  ? ` · ${formatInt(response.rows_dropped)} incomplete rows dropped`
                  : ''}
              </div>
            </div>
          </div>

          {/* Model details: fit quality is context, not the headline */}
          <p
            data-testid="regression-model-details"
            className="text-xs text-ink-muted"
          >
            Model details:{' '}
            {runFamily === 'logit' ? (
              <>
                adjusted model <Term id="roc_auc">ROC AUC</Term> = {formatNum(response.fit.auc, 3)}
              </>
            ) : (
              <>
                adjusted model <Term id="r_squared">R²</Term> ={' '}
                {isFiniteNumber(response.fit.r2) ? `${(response.fit.r2 * 100).toFixed(1)}%` : 'n/a'}
              </>
            )}{' '}
            · largest <Term id="vif">VIF</Term> {formatNum(maxVif, 2)} across{' '}
            {response.vif.length} inputs · a good fit does not make the association causal.
          </p>

          {/* Sensitivity: does the estimate survive other reasonable models? */}
          {sensitivityRows.length > 1 && (
            <div
              data-testid="regression-sensitivity"
              className="min-w-0 overflow-hidden rounded-lg border border-border bg-surface p-4 shadow-card"
            >
              <h4 className="text-xs font-semibold uppercase tracking-wider text-ink-muted">
                Sensitivity · the treatment estimate under other reasonable models
              </h4>
              <p className="mt-0.5 text-xs text-ink-muted">
                If these disagree, the number depends on modelling choices; a randomized holdout
                settles it.
                {sensitivityRows.some((r) => r.kind === 'robust_huber') &&
                  (treatmentTerm === 'promo'
                    ? ' Huber downweights the largest rows, so it understates an association that grows with size, such as a percentage discount.'
                    : ' Huber downweights the largest rows, so it understates an association that grows with size.')}
                {treatmentTerm === 'promo' &&
                  sensitivityRows.some((r) => r.kind === 'per_customer') &&
                  ' The per-customer row also counts how often people buy: the code can only be used on a purchase, so frequent buyers are more often promo users, and that row can point the other way.'}
              </p>
              <div className="mt-2 grid grid-cols-1 gap-4 xl:grid-cols-2">
                <div className="min-w-0">
                  {sensitivityPlot && (
                    <ChartFrame
                      data={sensitivityPlot.data}
                      layout={sensitivityPlot.layout}
                      heightPx={sensitivityPlot.heightPx}
                    />
                  )}
                </div>
                <div className="overflow-x-auto">
                  <table className="w-full text-left text-xs">
                    <thead className="border-b border-border text-[11px] font-semibold text-ink-muted">
                      <tr>
                        <th className="px-2 py-1.5">Model</th>
                        <th className="px-2 py-1.5 text-right">Estimate (95% CI)</th>
                        <th className="px-2 py-1.5 text-right">n</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-border">
                      {sensitivityRows.map((row) => (
                        <tr key={row.kind} data-testid={`regression-sensitivity-${row.kind}`}>
                          <td className="px-2 py-1.5 text-ink">{row.label}</td>
                          <td className="whitespace-nowrap px-2 py-1.5 text-right tabular-nums">
                            <span className="font-semibold text-ink">
                              {formatEffect(row.estimate, runFamily, usd)}
                            </span>{' '}
                            <span className="text-[11px] text-ink-muted">
                              {formatInterval(row.ci_low, row.ci_high, (v) =>
                                formatEffect(v, runFamily, usd),
                              )}
                            </span>
                          </td>
                          <td className="px-2 py-1.5 text-right tabular-nums text-ink-secondary">
                            {formatInt(row.n)}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            </div>
          )}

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
                  {showStandardized &&
                    ' Adjusted terms for numeric inputs are per 2 standard deviations, so they compare with a yes/no input; the naive model stays in raw units.'}
                </p>
              </div>
              <div className="flex flex-wrap items-center gap-4">
                {hasStandardized && (
                  <label className="inline-flex cursor-pointer items-center gap-1.5 text-xs text-ink-secondary">
                    <input
                      type="checkbox"
                      data-testid="regression-standardized-toggle"
                      checked={standardized}
                      onChange={(e) => setStandardized(e.target.checked)}
                      className="rounded border-border-strong text-accent focus:ring-accent"
                    />
                    Numeric inputs per 2 SD
                  </label>
                )}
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

          {/* Influence: rows that move the estimate most */}
          {influencePlot && response.influence && (
            <div
              data-testid="regression-influence"
              className="min-w-0 overflow-hidden rounded-lg border border-border bg-surface p-4 shadow-card"
            >
              <h4 className="text-xs font-semibold uppercase tracking-wider text-ink-muted">
                <Term id="cooks_distance">Influential-row check</Term> · largest Cook&apos;s
                distances
              </h4>
              <p className="mt-0.5 text-xs text-ink-muted">
                {(() => {
                  const over = response.influence.top_rows.filter(
                    (r) => r.cooks_d > response.influence!.threshold,
                  ).length;
                  const strong = dominantRowCount(response.influence.top_rows.map((r) => r.cooks_d));
                  const line = `Dashed line: the 4/n screening level (${response.influence.threshold.toPrecision(2)}); log scale.`;
                  return strong > 0
                    ? `${strong} row${strong === 1 ? ' pulls' : 's pull'} the fit far more than the rest; compare the sensitivity rows before trusting the size. ${line}`
                    : `${over} of the ${response.influence.top_rows.length} rows listed cross the 4/n screening line; none dominates the fit. ${line}`;
                })()}
              </p>
              <div className="mt-2">
                <ChartFrame
                  data={influencePlot.data}
                  layout={influencePlot.layout}
                  heightPx={240}
                />
              </div>
            </div>
          )}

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
                      {showStandardized && ' · numeric per 2 SD'}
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
                        <span>{formatTermLabel(dataset, row.term)}</span>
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
                            {formatTermLabel(dataset, entry.term)}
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
              <p className="border-t border-border px-4 py-2 text-[11px] text-ink-muted">
                One row per input. A factor with several levels shows GVIF^(1/df), so the same
                &lt; 5 rule applies.
              </p>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
