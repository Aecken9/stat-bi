import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import type { Data, Layout, Shape } from 'plotly.js';
import { post } from '../../api/client';
import { semanticColors, theme } from '../../theme';
import { EvidenceBadge, Term, VerdictPill, type VerdictDirection } from '../explain';
import { ChartFrame } from './ChartFrame';
import {
  formatInt,
  formatSigFigs,
  isAbortError,
  isFiniteNumber,
  toModuleError,
} from './format';
import { InterpretationCard } from './InterpretationCard';
import { ModuleErrorBanner } from './ModuleErrorBanner';
import {
  ALPHA_OPTIONS,
  type EventImpactRequest,
  type EventImpactResponse,
  type Filters,
  type ModuleErrorState,
  type SqlTraceEntry,
  type StatLabOptionsResponse,
  type StatLabPreset,
} from './types';
import { groupByLabel, isNovaCart, presetRequest } from './vocabulary';

export interface EventImpactModuleProps {
  filters: Filters;
  /** Vocabulary of the active dataset; the workbench remounts on dataset change. */
  options: StatLabOptionsResponse;
  preset: StatLabPreset | null;
  onInspectSql: (title: string, traces: SqlTraceEntry[]) => void;
}

type Unit = EventImpactResponse['unit'];
type Freq = 'W' | 'D';

/** The NovaCart action thresholds the API uses when none is sent (Wave 6 pin 3). */
const DEFAULT_THRESHOLDS: Record<string, { value: number; unit: string }> = {
  checkout_latency_ms: { value: 25, unit: 'ms' },
  converted: { value: 0.5, unit: 'pp' },
  gross_revenue: { value: 5, unit: 'USD' },
  net_margin: { value: 5, unit: 'USD' },
};

/** The global filter that names the same column as `segment_by` (NovaCart). */
const SEGMENT_FILTER: Record<string, keyof Filters> = {
  device: 'devices',
  channel: 'channels',
  region: 'regions',
  tier: 'tiers',
};

const LABEL = 'text-[13px] font-semibold text-ink-secondary';
const CONTROL =
  'mt-1.5 w-full rounded-md border border-border bg-surface-subtle px-3 py-2 text-[13px] font-medium text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent';

/** An analytic p-value as the pins display it: `< 0.001` below 0.001, never 0. */
function pText(value: number | null | undefined): string {
  if (!isFiniteNumber(value)) return 'p not defined';
  if (value < 0.001) return 'p < 0.001';
  return `p = ${value < 0.1 ? value.toFixed(3) : value.toFixed(2)}`;
}

/** A value in the response's unit, to 3 significant figures for cards. */
function formatDidValue(
  value: number | null | undefined,
  unit: Unit,
  signed = false,
): string {
  if (!isFiniteNumber(value)) return 'n/a';
  const text = formatSigFigs(value, 3, signed);
  switch (unit) {
    case 'ms':
      return `${text} ms`;
    case 'pp':
      return `${text} pp`;
    case 'pct':
      return `${text}%`;
    case 'usd':
      return text.replace(/^([−+]?)/, '$1$');
    default:
      return text;
  }
}

function unitAxis(unit: Unit): string {
  switch (unit) {
    case 'ms':
      return 'ms';
    case 'pp':
      return 'pp';
    case 'usd':
      return 'USD';
    case 'pct':
      return '%';
    case 'count':
      return 'per day';
    default:
      return '';
  }
}

/** The arm level a gap is built from: rates read in percent, not points. */
function levelAxis(unit: Unit): string {
  return unit === 'pp' ? 'rate (%)' : unitAxis(unit);
}

/** Readable names for the engine's statistics (the card shows keys it does not know as-is). */
const STAT_NAMES: Record<string, string> = {
  gap_lag1_autocorr: 'Lag-1 autocorrelation of weekly gaps',
};

function statName(key: string): string {
  if (STAT_NAMES[key]) return STAT_NAMES[key];
  const unitMatch = /^(att|se|gap_resid_sd|pre_trend_slope)_(.+?)(_per_wk)?$/.exec(key);
  if (!unitMatch) return key;
  const [, stem, unit] = unitMatch;
  const names: Record<string, string> = {
    att: 'DiD estimate (ATT)',
    se: 'Standard error',
    gap_resid_sd: 'Weekly gap residual SD',
    pre_trend_slope: 'Pre-trend slope per week',
  };
  return `${names[stem]} (${unit})`;
}

function readableInterpretation(
  interpretation: EventImpactResponse['interpretation'],
): EventImpactResponse['interpretation'] {
  const statistics = Object.fromEntries(
    Object.entries(interpretation.details.statistics ?? {}).map(([k, v]) => [statName(k), v]),
  );
  return { ...interpretation, details: { ...interpretation.details, statistics } };
}

/** Trailing 7-day mean within one side of the event (never across it). */
function rollingWeek(values: number[], post: boolean[]): (number | null)[] {
  return values.map((_, i) => {
    let sum = 0;
    let count = 0;
    for (let j = i; j >= 0 && j > i - 7 && post[j] === post[i]; j -= 1) {
      sum += values[j];
      count += 1;
    }
    return count === 7 ? sum / count : null;
  });
}

function formatUsdCompact(value: number, signed = false): string {
  const text = formatSigFigs(value, 3, signed);
  return text.replace(/^([−+]?)/, '$1$');
}

function direction(estimate: number): VerdictDirection {
  if (!isFiniteNumber(estimate) || estimate === 0) return 'neutral';
  return estimate > 0 ? 'up' : 'down';
}

function rgba(hex: string, alpha: number): string {
  const value = hex.replace('#', '');
  const r = Number.parseInt(value.slice(0, 2), 16);
  const g = Number.parseInt(value.slice(2, 4), 16);
  const b = Number.parseInt(value.slice(4, 6), 16);
  return `rgba(${r}, ${g}, ${b}, ${alpha})`;
}

function addDays(iso: string, days: number): string {
  const date = new Date(`${iso}T00:00:00Z`);
  date.setUTCDate(date.getUTCDate() + days);
  return date.toISOString().slice(0, 10);
}

function readInt(value: unknown, fallback: number): number {
  return typeof value === 'number' && Number.isInteger(value) ? value : fallback;
}

export function EventImpactModule({
  filters,
  options,
  preset,
  onInspectSql,
}: EventImpactModuleProps) {
  const dataset = options.dataset;
  const vocab = options.event_impact ?? null;
  const defaults = vocab?.default_preset?.params ?? {};
  const metrics = useMemo(() => vocab?.metrics ?? [], [vocab]);
  const segments = useMemo(() => vocab?.segment_by ?? [], [vocab]);

  const [metric, setMetric] = useState<string>(() =>
    typeof defaults.metric === 'string' ? defaults.metric : (metrics[0]?.name ?? ''),
  );
  const [segmentBy, setSegmentBy] = useState<string>(() =>
    typeof defaults.segment_by === 'string' ? defaults.segment_by : (segments[0]?.name ?? ''),
  );
  const valuesFor = useCallback(
    (name: string) => segments.find((s) => s.name === name)?.values ?? [],
    [segments],
  );
  const [treated, setTreated] = useState<string>(() =>
    typeof defaults.treated === 'string' ? defaults.treated : (valuesFor(segmentBy)[0] ?? ''),
  );
  const [control, setControl] = useState<string>(() =>
    typeof defaults.control === 'string' ? defaults.control : (valuesFor(segmentBy)[1] ?? ''),
  );
  const [eventDate, setEventDate] = useState<string>(() =>
    typeof defaults.event_date === 'string' ? defaults.event_date : (vocab?.date_min ?? ''),
  );
  const [preWeeks, setPreWeeks] = useState<string>(() => String(readInt(defaults.pre_weeks, 8)));
  const [postWeeks, setPostWeeks] = useState<string>(() =>
    String(readInt(defaults.post_weeks, 8)),
  );
  const [freq, setFreq] = useState<Freq>(() => (defaults.freq === 'D' ? 'D' : 'W'));
  const [alpha, setAlpha] = useState<number>(() =>
    typeof defaults.alpha === 'number' ? defaults.alpha : 0.05,
  );
  const [thresholdInput, setThresholdInput] = useState<string>('');

  const [response, setResponse] = useState<EventImpactResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<ModuleErrorState | null>(null);
  const abortRef = useRef<AbortController | null>(null);

  const pre = Number.parseInt(preWeeks, 10);
  const postN = Number.parseInt(postWeeks, 10);
  const preValid = Number.isInteger(pre) && pre >= 2 && pre <= 52;
  const postValid = Number.isInteger(postN) && postN >= 2 && postN <= 52;
  const weeksValid = preValid && postValid;
  const threshold = thresholdInput.trim() === '' ? null : Number(thresholdInput);
  const thresholdValid = threshold === null || (Number.isFinite(threshold) && threshold > 0);
  const armsValid = treated !== '' && control !== '' && treated !== control;
  const formValid = weeksValid && thresholdValid && armsValid && eventDate !== '' && metric !== '';

  const executeRun = useCallback((payload: EventImpactRequest) => {
    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;
    setLoading(true);
    setError(null);
    post<EventImpactResponse, EventImpactRequest>('/api/statlab/event-impact', payload, {
      signal: controller.signal,
    })
      .then((res) => {
        if (controller.signal.aborted) return;
        setResponse(res);
        setLoading(false);
      })
      .catch((err: unknown) => {
        if (isAbortError(err) || controller.signal.aborted) return;
        setResponse(null);
        const moduleError = toModuleError(err);
        setError(
          moduleError.code === 'insufficient_data'
            ? {
                ...moduleError,
                message: `${moduleError.message}. Move the event date or use fewer weeks before/after: the event window, not the global date range, sets the data used here.`,
              }
            : moduleError,
        );
        setLoading(false);
      });
    return controller;
  }, []);

  useEffect(() => () => abortRef.current?.abort(), []);

  // Mirror a preset in the form and run it as sent (StrictMode-safe).
  useEffect(() => {
    if (!preset) return;
    const p = preset.params;
    if (typeof p.metric === 'string') setMetric(p.metric);
    if (typeof p.segment_by === 'string') setSegmentBy(p.segment_by);
    if (typeof p.treated === 'string') setTreated(p.treated);
    if (typeof p.control === 'string') setControl(p.control);
    if (typeof p.event_date === 'string') setEventDate(p.event_date);
    setPreWeeks(String(readInt(p.pre_weeks, 8)));
    setPostWeeks(String(readInt(p.post_weeks, 8)));
    setFreq(p.freq === 'D' ? 'D' : 'W');
    if (typeof p.alpha === 'number') setAlpha(p.alpha);
    setThresholdInput(typeof p.threshold === 'number' ? String(p.threshold) : '');
    const controller = executeRun(presetRequest<EventImpactRequest>(preset));
    return () => {
      controller.abort();
      if (abortRef.current === controller) {
        abortRef.current = null;
        setLoading(false);
      }
    };
  }, [preset, executeRun]);

  const handleSegmentChange = (name: string) => {
    setSegmentBy(name);
    const values = valuesFor(name);
    setTreated(values[0] ?? '');
    setControl(values[1] ?? '');
  };

  const invalidReason = !armsValid
    ? 'Pick two different segments for the treated and control arms.'
    : !weeksValid
      ? 'Weeks before and after must be whole numbers from 2 to 52.'
      : !thresholdValid
        ? 'The action threshold must be a positive number (or left blank).'
        : eventDate === ''
          ? 'Pick an event date.'
          : null;

  const handleSubmit = () => {
    if (!formValid) {
      setError({ code: 'bad_filter', message: invalidReason ?? 'Check the form.' });
      return;
    }
    executeRun({
      filters,
      metric,
      event_date: eventDate,
      segment_by: segmentBy,
      treated,
      control,
      pre_weeks: pre,
      post_weeks: postN,
      freq,
      alpha,
      ...(threshold !== null ? { threshold } : {}),
    });
  };

  const segmentLabel = (name: string) => groupByLabel(dataset, name);
  const metricLabel = (name: string) => metrics.find((m) => m.name === name)?.label ?? name;
  const droppedField = isNovaCart(dataset) ? SEGMENT_FILTER[segmentBy] : undefined;
  const droppedValues = droppedField ? (filters[droppedField] as string[] | null | undefined) : null;
  const defaultThreshold = isNovaCart(dataset) ? DEFAULT_THRESHOLDS[metric] : undefined;

  if (!vocab) {
    return (
      <div className="rounded-lg border border-dashed border-border-strong bg-surface-subtle p-5 text-[13px] text-ink-muted">
        Event Impact needs a date column and a categorical column with 2 to 50 values (the
        treated and control segments). This dataset has no such pair.
      </div>
    );
  }

  return (
    <div className="min-w-0 space-y-5" data-testid="event-impact-module">
      <form
        onSubmit={(e) => {
          e.preventDefault();
          handleSubmit();
        }}
        className="rounded-lg border border-border bg-surface p-5 shadow-card"
      >
        <p className="mb-4 text-[13px] text-ink-secondary">
          A <Term id="difference_in_differences">difference-in-differences</Term> estimate: how much
          the treated segment moved after the event date, beyond what the control segment moved
          over the same weeks.
        </p>
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
          <div className="min-w-0">
            <label htmlFor="event-impact-metric" className={LABEL}>
              Metric
            </label>
            <select
              id="event-impact-metric"
              data-testid="event-impact-metric"
              value={metric}
              onChange={(e) => setMetric(e.target.value)}
              className={CONTROL}
            >
              {metrics.map((m) => (
                <option key={m.name} value={m.name}>
                  {m.label}
                </option>
              ))}
            </select>
          </div>
          <div className="min-w-0">
            <label htmlFor="event-impact-date" className={LABEL}>
              Event date (first day after)
            </label>
            <input
              id="event-impact-date"
              data-testid="event-impact-date"
              type="date"
              value={eventDate}
              min={vocab.date_min ?? undefined}
              max={vocab.date_max ?? undefined}
              onChange={(e) => setEventDate(e.target.value)}
              className={CONTROL}
            />
          </div>
          <div className="min-w-0">
            <label htmlFor="event-impact-segment" className={LABEL}>
              Segment by
            </label>
            <select
              id="event-impact-segment"
              data-testid="event-impact-segment"
              value={segmentBy}
              onChange={(e) => handleSegmentChange(e.target.value)}
              className={CONTROL}
            >
              {segments.map((s) => (
                <option key={s.name} value={s.name}>
                  {segmentLabel(s.name)}
                </option>
              ))}
            </select>
          </div>
          <div className="grid min-w-0 grid-cols-2 gap-3">
            <div className="min-w-0">
              <label htmlFor="event-impact-treated" className={LABEL}>
                Treated
              </label>
              <select
                id="event-impact-treated"
                data-testid="event-impact-treated"
                value={treated}
                onChange={(e) => setTreated(e.target.value)}
                className={CONTROL}
              >
                {valuesFor(segmentBy).map((v) => (
                  <option key={v} value={v}>
                    {v}
                  </option>
                ))}
              </select>
            </div>
            <div className="min-w-0">
              <label htmlFor="event-impact-control" className={LABEL}>
                Control
              </label>
              <select
                id="event-impact-control"
                data-testid="event-impact-control"
                value={control}
                onChange={(e) => setControl(e.target.value)}
                className={`${CONTROL} ${armsValid ? '' : 'border-critical'}`}
                aria-invalid={!armsValid}
              >
                {valuesFor(segmentBy).map((v) => (
                  <option key={v} value={v}>
                    {v}
                  </option>
                ))}
              </select>
            </div>
          </div>
          <div className="grid min-w-0 grid-cols-2 gap-3">
            <div className="min-w-0">
              <label htmlFor="event-impact-pre" className={LABEL}>
                Weeks before
              </label>
              <input
                id="event-impact-pre"
                data-testid="event-impact-pre"
                type="number"
                min={2}
                max={52}
                value={preWeeks}
                onChange={(e) => setPreWeeks(e.target.value)}
                className={`${CONTROL} tabular-nums ${preValid ? '' : 'border-critical'}`}
                aria-invalid={!preValid}
              />
            </div>
            <div className="min-w-0">
              <label htmlFor="event-impact-post" className={LABEL}>
                Weeks after
              </label>
              <input
                id="event-impact-post"
                data-testid="event-impact-post"
                type="number"
                min={2}
                max={52}
                value={postWeeks}
                onChange={(e) => setPostWeeks(e.target.value)}
                className={`${CONTROL} tabular-nums ${postValid ? '' : 'border-critical'}`}
                aria-invalid={!postValid}
              />
            </div>
          </div>
          <div className="min-w-0">
            <label htmlFor="event-impact-freq" className={LABEL}>
              Trend display
            </label>
            <select
              id="event-impact-freq"
              data-testid="event-impact-freq"
              value={freq}
              onChange={(e) => setFreq(e.target.value as Freq)}
              className={CONTROL}
            >
              <option value="W">Weekly (relative weeks)</option>
              <option value="D">Daily</option>
            </select>
          </div>
          <div className="min-w-0">
            <label htmlFor="event-impact-threshold" className={LABEL}>
              Action threshold{defaultThreshold ? ` (${defaultThreshold.unit})` : ''}
            </label>
            <input
              id="event-impact-threshold"
              data-testid="event-impact-threshold"
              type="number"
              min={0}
              step="any"
              placeholder={defaultThreshold ? `Default ${defaultThreshold.value}` : 'None'}
              value={thresholdInput}
              onChange={(e) => setThresholdInput(e.target.value)}
              className={`${CONTROL} tabular-nums ${thresholdValid ? '' : 'border-critical'}`}
              aria-invalid={!thresholdValid}
            />
          </div>
          <div className="min-w-0">
            <label htmlFor="event-impact-alpha" className={LABEL}>
              Significance (α)
            </label>
            <select
              id="event-impact-alpha"
              data-testid="event-impact-alpha"
              value={alpha}
              onChange={(e) => setAlpha(Number(e.target.value))}
              className={CONTROL}
            >
              {ALPHA_OPTIONS.map((opt) => (
                <option key={opt.value} value={opt.value}>
                  {opt.label}
                </option>
              ))}
            </select>
          </div>
        </div>

        <div className="mt-4 flex flex-wrap items-center justify-between gap-3 border-t border-border/70 pt-3">
          {invalidReason && (
            <p className="w-full text-[13px] font-medium text-critical" data-testid="event-impact-invalid">
              {invalidReason}
            </p>
          )}
          <p className="text-[13px] text-ink-muted" data-testid="event-impact-filter-note">
            {droppedValues && droppedValues.length > 0
              ? `The global ${segmentLabel(segmentBy).toLowerCase()} filter (${droppedValues.join(', ')}) is set aside here so both arms are compared; other filters still apply.`
              : 'Other global filters apply to both arms; the event window replaces the global date range.'}
          </p>
          <button
            type="submit"
            data-testid="event-impact-run"
            disabled={loading || !formValid}
            className="inline-flex items-center gap-2 rounded-md bg-accent px-4 py-2 text-[13px] font-semibold text-surface shadow-card transition-colors hover:bg-accent-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:cursor-not-allowed disabled:opacity-60"
          >
            {loading ? 'Estimating…' : 'Estimate impact'}
          </button>
        </div>
      </form>

      {error && <ModuleErrorBanner error={error} onRetry={handleSubmit} />}

      {loading && !response && (
        <div className="rounded-lg border border-border bg-surface p-8 text-center text-[13px] text-ink-muted shadow-card">
          Building weekly treated-minus-control gaps and the event study…
        </div>
      )}

      {response && (
        <EventImpactResult
          response={response}
          loading={loading}
          metricLabel={metricLabel(response.metric)}
          segmentLabel={segmentLabel(response.segment_by)}
          onInspectSql={onInspectSql}
        />
      )}
    </div>
  );
}

interface ResultProps {
  response: EventImpactResponse;
  loading: boolean;
  metricLabel: string;
  segmentLabel: string;
  onInspectSql: (title: string, traces: SqlTraceEntry[]) => void;
}

function EventImpactResult({
  response,
  loading,
  metricLabel,
  segmentLabel,
  onInspectSql,
}: ResultProps) {
  const { unit, verdict, pre_trend: preTrend, group_means: means } = response;
  const level = Math.round(verdict.ci_level * 100);
  const stakeLabel =
    response.metric === 'net_margin' ? 'Net margin at stake per month' : 'Revenue at stake per month';
  const preTrendColors = preTrend.passed ? semanticColors.neutral : semanticColors.caution;

  return (
    <div className="space-y-4" data-testid="event-impact-result">
      <div
        data-testid="event-impact-verdict-banner"
        className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-border bg-surface px-5 py-3.5 shadow-card"
      >
        <div className="flex min-w-0 flex-wrap items-center gap-2">
          <VerdictPill
            state={verdict.state}
            direction={direction(response.att)}
            detail={`${level}% CI ${formatDidValue(response.ci_low, unit, true)} to ${formatDidValue(response.ci_high, unit, true)}${
              verdict.threshold ? `; action threshold ±${formatDidValue(verdict.threshold, unit)}` : ''
            }`}
            size="md"
          />
          <EvidenceBadge level={response.interpretation.evidence_level ?? 'quasi_experimental'} />
          <span className="rounded-sm bg-accent-subtle px-2 py-0.5 text-[13px] font-semibold text-accent-ink">
            Weekly gap DiD
          </span>
          <span className="rounded-sm border border-border bg-surface px-2 py-0.5 text-[13px] text-ink-muted">
            <Term id="cluster_robust_se">{response.n_clusters} relative-week clusters</Term> · t(
            {response.df ?? response.n_clusters - 1})
          </span>
          <span
            data-testid="event-impact-pretrend-badge"
            className="rounded-sm border px-2 py-0.5 text-[13px] font-medium"
            style={{
              color: preTrendColors.fg,
              backgroundColor: preTrendColors.bg,
              borderColor: preTrendColors.border,
            }}
          >
            <Term id="parallel_trends">
              {preTrend.passed
                ? 'Parallel pre-trends'
                : preTrend.joint_p_value == null
                  ? 'Pre-trends untested'
                  : 'Pre-trends diverge'}
            </Term>
            {preTrend.joint_p_value != null && ` (${pText(preTrend.joint_p_value)})`}
          </span>
        </div>
        {loading && (
          <span className="rounded-sm bg-accent-subtle px-2 py-0.5 text-[13px] font-medium text-accent-ink">
            Updating…
          </span>
        )}
      </div>

      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <StatTile
          label={`Impact on ${response.treated} (vs ${response.control})`}
          value={formatDidValue(response.att, unit, true)}
          sub={`${level}% CI ${formatDidValue(response.ci_low, unit, true)} to ${formatDidValue(response.ci_high, unit, true)}`}
          testId="event-impact-att"
        />
        <StatTile
          label="Relative to the treated baseline"
          value={
            isFiniteNumber(verdict.relative_pct)
              ? `${formatSigFigs(verdict.relative_pct, 3, true)}%`
              : 'n/a'
          }
          sub={`${response.treated} before: ${formatDidValue(means.treated_pre, unit === 'pp' ? 'pct' : unit)}`}
        />
        <StatTile
          label="p-value"
          value={pText(response.p_value).replace(/^p (= )?/, '')}
          sub={`SE ${formatDidValue(response.se, unit)} across ${response.n_clusters} weeks`}
        />
        {response.dollar_impact ? (
          <StatTile
            label={stakeLabel}
            value={formatUsdCompact(response.dollar_impact.per_month, true)}
            sub={
              isFiniteNumber(response.dollar_impact.ci_low) &&
              isFiniteNumber(response.dollar_impact.ci_high)
                ? `${level}% CI ${formatUsdCompact(response.dollar_impact.ci_low, true)} to ${formatUsdCompact(response.dollar_impact.ci_high, true)}`
                : 'if the change holds'
            }
            testId="event-impact-dollar"
            emphasis
          />
        ) : (
          <StatTile
            label={stakeLabel}
            value="Not estimated"
            sub={
              unit === 'ms'
                ? 'No latency-to-revenue link is assumed; run conversion for dollars.'
                : 'Only conversion, order value and margin carry a dollar figure.'
            }
            testId="event-impact-dollar"
          />
        )}
      </div>

      <div className="grid min-w-0 grid-cols-1 gap-4 xl:grid-cols-2">
        <EventStudyChart response={response} />
        <ParallelTrendsChart response={response} metricLabel={metricLabel} />
      </div>

      <GroupMeansTable response={response} segmentLabel={segmentLabel} />

      <InterpretationCard
        interpretation={readableInterpretation(response.interpretation)}
        sql={response.sql}
        sqlTitle="Stat Lab · Event Impact"
        onInspectSql={onInspectSql}
      />
    </div>
  );
}

function StatTile({
  label,
  value,
  sub,
  testId,
  emphasis = false,
}: {
  label: string;
  value: string;
  sub: string;
  testId?: string;
  emphasis?: boolean;
}) {
  return (
    <div
      data-testid={testId}
      className={`min-w-0 rounded-lg border px-4 py-3 shadow-card ${
        emphasis ? 'border-accent/30 bg-accent-subtle' : 'border-border bg-surface'
      }`}
    >
      <div className="text-[13px] font-medium text-ink-muted">{label}</div>
      <div className="mt-1 text-xl font-semibold tabular-nums text-ink">{value}</div>
      <div className="mt-0.5 text-[13px] text-ink-secondary">{sub}</div>
    </div>
  );
}

const AXIS_FONT = { size: 13, color: theme.colors.textSecondary };

/** A relative week as the charts print it, with a true minus sign. */
function weekLabel(rel: number): string {
  return rel < 0 ? `−${-rel}` : String(rel);
}

function EventStudyChart({ response }: { response: EventImpactResponse }) {
  const { unit } = response;
  const refWeek = weekLabel(
    response.event_study.find((p) => p.is_reference)?.rel_period ?? -1,
  );
  const chart = useMemo(() => {
    const points = response.event_study;
    if (points.length === 0) return null;
    const rel = points.map((p) => p.rel_period);
    const minRel = Math.min(...rel);
    const maxRel = Math.max(...rel);
    const leads = points.filter((p) => p.rel_period < 0 && !p.is_reference);
    const lags = points.filter((p) => p.rel_period >= 0);
    const reference = points.filter((p) => p.is_reference);
    const preColor = response.pre_trend.passed ? theme.colors.neutral : theme.colors.caution;
    const axis = unitAxis(unit);
    const series = (
      subset: typeof points,
      name: string,
      color: string,
    ): Data => ({
      type: 'scatter',
      mode: 'markers',
      name,
      x: subset.map((p) => p.rel_period),
      y: subset.map((p) => p.estimate),
      error_y: {
        type: 'data',
        symmetric: false,
        array: subset.map((p) => (p.ci_high ?? p.estimate) - p.estimate),
        arrayminus: subset.map((p) => p.estimate - (p.ci_low ?? p.estimate)),
        color,
        thickness: 1.5,
        width: 4,
      },
      marker: { color, size: 8 },
      customdata: subset.map((p) => [p.period_start, p.p_value ?? null]),
      hovertemplate: `Week %{x} (from %{customdata[0]})<br>%{y:.2f} ${axis}<extra>${name}</extra>`,
    });
    const data: Data[] = [
      series(leads, 'Before (leads)', preColor),
      series(lags, 'After (lags)', theme.colors.adjusted),
      {
        type: 'scatter',
        mode: 'markers',
        name: `Reference week (${refWeek})`,
        x: reference.map((p) => p.rel_period),
        y: reference.map(() => 0),
        marker: {
          color: theme.colors.surface,
          size: 9,
          line: { color: theme.colors.textSecondary, width: 2 },
        },
        hovertemplate: 'Reference week %{x}: fixed at 0<extra></extra>',
      },
    ];
    const shapes: Partial<Shape>[] = [
      {
        type: 'rect',
        xref: 'x',
        yref: 'paper',
        x0: minRel - 0.5,
        x1: -0.5,
        y0: 0,
        y1: 1,
        fillcolor: rgba(preColor, 0.08),
        line: { width: 0 },
        layer: 'below',
      },
      {
        type: 'line',
        xref: 'x',
        yref: 'paper',
        x0: -0.5,
        x1: -0.5,
        y0: 0,
        y1: 1,
        line: { color: theme.colors.critical, width: 1.75, dash: 'dash' },
      },
      {
        type: 'line',
        xref: 'paper',
        yref: 'y',
        x0: 0,
        x1: 1,
        y0: 0,
        y1: 0,
        line: { color: theme.colors.borderStrong, width: 1 },
      },
    ];
    const layout: Partial<Layout> = {
      margin: { l: 60, r: 16, t: 28, b: 64 },
      showlegend: true,
      legend: { orientation: 'h', y: -0.3, font: AXIS_FONT },
      xaxis: {
        title: { text: 'Weeks relative to the event', font: AXIS_FONT },
        tickfont: AXIS_FONT,
        dtick: 1,
        range: [minRel - 0.7, maxRel + 0.7],
        zeroline: false,
      },
      yaxis: {
        title: { text: `Gap vs week ${refWeek} (${axis || 'units'})`, font: AXIS_FONT },
        tickfont: AXIS_FONT,
        zeroline: false,
      },
      shapes,
      annotations: [
        {
          x: -0.5,
          y: 1.06,
          xref: 'x',
          yref: 'paper',
          text: 'Event',
          showarrow: false,
          font: { size: 13, color: theme.colors.critical },
        },
        {
          x: (minRel - 0.5 + -0.5) / 2,
          y: 1.06,
          xref: 'x',
          yref: 'paper',
          text: 'Pre-trend check',
          showarrow: false,
          font: { size: 13, color: preColor },
        },
      ],
    };
    return { data, layout };
  }, [response, unit, refWeek]);

  return (
    <section
      data-testid="event-impact-event-study"
      className="min-w-0 rounded-lg border border-border bg-surface p-4 shadow-card"
    >
      <h4 className="text-sm font-semibold text-ink">
        <Term id="event_study">Event study</Term>: leads and lags
      </h4>
      <p className="mt-0.5 text-[13px] text-ink-muted">
        Each week&apos;s treated-minus-control gap minus the gap in week {refWeek}. Before the event the
        dots should hover around zero; after it they show the impact week by week (
        {Math.round(response.verdict.ci_level * 100)}% intervals).
      </p>
      {chart ? (
        <ChartFrame data={chart.data} layout={chart.layout} heightPx={320} />
      ) : (
        <p className="mt-3 text-[13px] text-ink-muted">No weeks to plot.</p>
      )}
    </section>
  );
}

function trendLayout(first: string, eventDate: string, axis: string): Partial<Layout> {
  const shapes: Partial<Shape>[] = [
    {
      type: 'rect',
      xref: 'x',
      yref: 'paper',
      x0: first,
      x1: eventDate,
      y0: 0,
      y1: 1,
      fillcolor: rgba(theme.colors.neutral, 0.07),
      line: { width: 0 },
      layer: 'below',
    },
    {
      type: 'line',
      xref: 'x',
      yref: 'paper',
      x0: eventDate,
      x1: eventDate,
      y0: 0,
      y1: 1,
      line: { color: theme.colors.critical, width: 1.75, dash: 'dash' },
    },
  ];
  return {
    margin: { l: 60, r: 16, t: 28, b: 64 },
    showlegend: true,
    legend: { orientation: 'h', y: -0.3, font: AXIS_FONT },
    xaxis: { type: 'date', tickfont: AXIS_FONT },
    yaxis: { title: { text: axis, font: AXIS_FONT }, tickfont: AXIS_FONT },
    shapes,
    annotations: [
      {
        // Left of the line, over the pre-event period, clear of the step after it.
        x: eventDate,
        y: 1.07,
        xref: 'x',
        yref: 'paper',
        xanchor: 'right',
        text: `Event ${eventDate} ▸`,
        showarrow: false,
        font: { size: 13, color: theme.colors.critical },
      },
    ],
  };
}

function ParallelTrendsChart({
  response,
  metricLabel,
}: {
  response: EventImpactResponse;
  metricLabel: string;
}) {
  const chart = useMemo(() => {
    const points = response.parallel_trends;
    if (points.length === 0) return null;
    const weekly = response.freq === 'W';
    // Weekly points sit mid-bin so the event line falls between week −1 and week 0.
    const x = points.map((p) => (weekly ? addDays(p.period_start, 3) : p.period_start));
    const [treatedColor, controlColor] = theme.colors.divergingPair;
    const axis = levelAxis(response.unit);
    if (!weekly) {
      const post = points.map((p) => p.period_start >= response.event_date);
      const arm = (
        name: string,
        color: string,
        values: number[],
        counts: number[],
        dash: 'solid' | 'dot',
        symbol: 'circle' | 'square',
      ): Data[] => [
        {
          type: 'scatter',
          mode: 'markers',
          name: `${name} (daily)`,
          x,
          y: values,
          marker: { color: rgba(color, 0.3), size: 4, symbol },
          customdata: counts,
          hovertemplate: `%{x}<br>%{y:.2f} ${axis} · n = %{customdata}<extra>${name}</extra>`,
          showlegend: false,
        },
        {
          type: 'scatter',
          mode: 'lines',
          name: `${name} (7-day mean)`,
          x,
          y: rollingWeek(values, post),
          line: { color, width: 2.25, dash },
          connectgaps: false,
          hovertemplate: `%{x}<br>7-day mean %{y:.2f} ${axis}<extra>${name}</extra>`,
        },
      ];
      return {
        data: [
          ...arm(
            `${response.treated} (treated)`, treatedColor,
            points.map((p) => p.treated_value), points.map((p) => p.treated_n), 'solid', 'circle',
          ),
          ...arm(
            `${response.control} (control)`, controlColor,
            points.map((p) => p.control_value), points.map((p) => p.control_n), 'dot', 'square',
          ),
        ],
        layout: trendLayout(points[0].period_start, response.event_date, axis),
      };
    }
    // Plotted mid-week, but the hover names the week by its first day.
    const weekHover = (name: string) =>
      `Week of %{customdata[0]} · %{y:.2f} ${axis} · n = %{customdata[1]}<extra>${name}</extra>`;
    const data: Data[] = [
      {
        type: 'scatter',
        mode: weekly ? 'lines+markers' : 'lines',
        name: `${response.treated} (treated)`,
        x,
        y: points.map((p) => p.treated_value),
        line: { color: treatedColor, width: 2 },
        marker: { size: 6 },
        customdata: points.map((p) => [p.period_start, p.treated_n]),
        hovertemplate: weekHover(response.treated),
      },
      {
        type: 'scatter',
        mode: weekly ? 'lines+markers' : 'lines',
        name: `${response.control} (control)`,
        x,
        y: points.map((p) => p.control_value),
        line: { color: controlColor, width: 2, dash: 'dot' },
        marker: { size: 6, symbol: 'square' },
        customdata: points.map((p) => [p.period_start, p.control_n]),
        hovertemplate: weekHover(response.control),
      },
    ];
    const layout = trendLayout(points[0].period_start, response.event_date, axis);
    return { data, layout };
  }, [response]);

  return (
    <section
      data-testid="event-impact-parallel-trends"
      className="min-w-0 rounded-lg border border-border bg-surface p-4 shadow-card"
    >
      <h4 className="text-sm font-semibold text-ink">
        <Term id="parallel_trends">Parallel trends</Term>: {metricLabel}
      </h4>
      <p className="mt-0.5 text-[13px] text-ink-muted">
        {response.freq === 'W'
          ? 'Both segments week by week (each point is a relative week, drawn mid-week; hover for its first day and rows).'
          : 'Both segments by day (faint dots) with a 7-day mean on each side of the event.'}{' '}
        The comparison is credible when the lines move together in the shaded pre-event period.
      </p>
      {chart ? (
        <ChartFrame data={chart.data} layout={chart.layout} heightPx={320} />
      ) : (
        <p className="mt-3 text-[13px] text-ink-muted">No days to plot.</p>
      )}
    </section>
  );
}

function GroupMeansTable({
  response,
  segmentLabel,
}: {
  response: EventImpactResponse;
  segmentLabel: string;
}) {
  const m = response.group_means;
  const levelUnit: Unit = response.unit === 'pp' ? 'pct' : response.unit;
  const cell = 'px-3 py-2 text-right tabular-nums';
  const rows = [
    {
      name: `${response.treated} (treated)`,
      pre: formatDidValue(m.treated_pre, levelUnit),
      post: formatDidValue(m.treated_post, levelUnit),
      change: formatDidValue(m.treated_diff, response.unit, true),
      n: `${formatInt(m.n_treated_pre)} → ${formatInt(m.n_treated_post)}`,
    },
    {
      name: `${response.control} (control)`,
      pre: formatDidValue(m.control_pre, levelUnit),
      post: formatDidValue(m.control_post, levelUnit),
      change: formatDidValue(m.control_diff, response.unit, true),
      n: `${formatInt(m.n_control_pre)} → ${formatInt(m.n_control_post)}`,
    },
  ];
  return (
    <section
      data-testid="event-impact-group-means"
      className="min-w-0 overflow-x-auto rounded-lg border border-border bg-surface p-4 shadow-card"
    >
      <h4 className="text-sm font-semibold text-ink">Before and after, by {segmentLabel.toLowerCase()}</h4>
      <p className="mt-0.5 text-[13px] text-ink-muted">
        Averages of the weekly values (each week counts once). The impact is the treated change
        minus the control change.
      </p>
      <table className="mt-3 w-full min-w-[520px] text-[13px]">
        <thead>
          <tr className="border-b border-border text-ink-muted">
            <th className="px-3 py-2 text-left font-medium">Segment</th>
            <th className={`${cell} font-medium`}>Before</th>
            <th className={`${cell} font-medium`}>After</th>
            <th className={`${cell} font-medium`}>Change</th>
            <th className={`${cell} font-medium`}>Rows (before → after)</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.name} className="border-b border-border/70 text-ink">
              <td className="px-3 py-2 font-medium">{row.name}</td>
              <td className={cell}>{row.pre}</td>
              <td className={cell}>{row.post}</td>
              <td className={cell}>{row.change}</td>
              <td className={`${cell} text-ink-muted`}>{row.n}</td>
            </tr>
          ))}
          <tr className="font-semibold text-ink">
            <td className="px-3 py-2">
              <Term id="difference_in_differences">Difference-in-differences</Term>
            </td>
            <td className={cell} />
            <td className={cell} />
            <td className={cell} data-testid="event-impact-did-cell">
              {formatDidValue(response.att, response.unit, true)}
            </td>
            <td className={cell} />
          </tr>
        </tbody>
      </table>
    </section>
  );
}
