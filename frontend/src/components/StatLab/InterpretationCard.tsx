import { useId, useRef, useState, type KeyboardEvent } from 'react';
import type { TermId } from '../../explain/glossary';
import { useAnnounce } from '../../state/announce';
import { Term } from '../explain';
import { formatStatKey, formatStatValue } from './format';
import type { Interpretation, SqlTraceEntry } from './types';

const STAT_KEY_TERMS: Partial<Record<string, TermId>> = {
  p_value: 'p_value',
  naive_p_value: 'p_value',
  adjusted_p_value: 'p_value',
  classical_p_value: 'p_value',
  hc3_p_value: 'breusch_pagan',
  homogeneity_p_value: 'p_value',
  seasonal_p_value: 'stl',
  shift_p_value: 'changepoint',
  q_value: 'bh_fdr',
  min_q_value: 'bh_fdr',
  fdr_q: 'bh_fdr',
  diff_pp: 'pp_vs_pct',
  ci_low: 'confidence_interval',
  ci_high: 'confidence_interval',
  cohens_h: 'effect_size',
  cohens_d: 'effect_size',
  rank_biserial: 'effect_size',
  power: 'power',
  mde: 'mde',
  mde_pp: 'mde',
  prior_alpha: 'eb_shrinkage',
  prior_beta: 'eb_shrinkage',
  naive_estimate: 'adjusted_association',
  adjusted_estimate: 'adjusted_association',
  max_vif: 'vif',
  r2: 'r_squared',
  naive_r2: 'r_squared',
  mcfadden_r2: 'r_squared',
  auc: 'roc_auc',
  naive_auc: 'roc_auc',
  breusch_pagan_p: 'breusch_pagan',
  seasonal_strength: 'stl',
  trend_strength: 'stl',
  resid_sd: 'stl',
  n_changepoints: 'changepoint',
  shift: 'changepoint',
  shift_ms: 'changepoint',
  shift_pct: 'changepoint',
  mean_forecast: 'forecast_interval',
  aicc: 'ets',
  forecast_resid_sd: 'forecast_interval',
  mean: 'median_vs_mean',
  median: 'median_vs_mean',
  trimmed_mean: 'trimmed_mean',
  skew: 'skewness',
  kurtosis: 'kurtosis',
  iqr_fence: 'outlier_fences',
};

function renderStatTermLabel(key: string) {
  const label = formatStatKey(key);
  const direct = STAT_KEY_TERMS[key];
  if (direct) return <Term id={direct}>{label}</Term>;
  if (/^(naive|adjusted)_/.test(key)) {
    return <Term id="adjusted_association">{label}</Term>;
  }
  return label;
}

export interface InterpretationCardProps {
  interpretation: Interpretation;
  sql: SqlTraceEntry[];
  sqlTitle: string;
  onInspectSql: (title: string, traces: SqlTraceEntry[]) => void;
}

type InterpretationTab = 'executive' | 'details';

export function InterpretationCard({
  interpretation,
  sql,
  sqlTitle,
  onInspectSql,
}: InterpretationCardProps) {
  const [activeTab, setActiveTab] = useState<InterpretationTab>('executive');
  useAnnounce(`Result ready: ${interpretation.executive.headline}`, interpretation);
  const execTabRef = useRef<HTMLButtonElement>(null);
  const detailsTabRef = useRef<HTMLButtonElement>(null);
  const baseId = useId();
  const execTabId = `${baseId}-tab-executive`;
  const detailsTabId = `${baseId}-tab-details`;
  const execPanelId = `${baseId}-panel-executive`;
  const detailsPanelId = `${baseId}-panel-details`;

  const statEntries = Object.entries(interpretation.details.statistics ?? {});
  const assumptions = interpretation.details.assumptions ?? [];
  const failedCount = assumptions.filter((a) => !a.passed).length;

  const handleTabKeyDown = (event: KeyboardEvent<HTMLButtonElement>) => {
    let next: InterpretationTab | null = null;
    if (event.key === 'ArrowRight' || event.key === 'ArrowLeft') {
      next = activeTab === 'executive' ? 'details' : 'executive';
    } else if (event.key === 'Home') {
      next = 'executive';
    } else if (event.key === 'End') {
      next = 'details';
    }
    if (!next) return;
    event.preventDefault();
    setActiveTab(next);
    (next === 'executive' ? execTabRef.current : detailsTabRef.current)?.focus();
  };

  return (
    <section
      data-testid="interpretation-card"
      aria-label="Dual-audience interpretation"
      className="min-w-0 overflow-hidden rounded-lg border border-border bg-surface shadow-card"
    >
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border bg-surface-subtle px-5 py-3">
        <div className="flex items-center gap-2.5">
          <span className="text-xs font-semibold uppercase tracking-wider text-ink-muted">
            Interpretation
          </span>
          {failedCount > 0 && (
            <span className="inline-flex items-center gap-1 rounded-sm border border-warning/30 bg-warning-subtle px-2 py-0.5 text-[13px] font-medium text-warning">
              <span aria-hidden="true">▲</span>
              {failedCount} assumption {failedCount === 1 ? 'caveat' : 'caveats'}
            </span>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div
            role="tablist"
            aria-label="Interpretation audience"
            className="inline-flex rounded-md border border-border bg-surface p-0.5"
          >
            <button
              ref={execTabRef}
              id={execTabId}
              role="tab"
              type="button"
              tabIndex={activeTab === 'executive' ? 0 : -1}
              aria-selected={activeTab === 'executive'}
              aria-controls={execPanelId}
              data-testid="interpretation-tab-executive"
              onClick={() => setActiveTab('executive')}
              onKeyDown={handleTabKeyDown}
              className={`rounded-sm px-3 py-1 text-xs font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent ${
                activeTab === 'executive'
                  ? 'bg-accent text-surface shadow-card'
                  : 'text-ink-secondary hover:text-ink'
              }`}
            >
              Executive Summary
            </button>
            <button
              ref={detailsTabRef}
              id={detailsTabId}
              role="tab"
              type="button"
              tabIndex={activeTab === 'details' ? 0 : -1}
              aria-selected={activeTab === 'details'}
              aria-controls={detailsPanelId}
              data-testid="interpretation-tab-details"
              onClick={() => setActiveTab('details')}
              onKeyDown={handleTabKeyDown}
              className={`rounded-sm px-3 py-1 text-xs font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent ${
                activeTab === 'details'
                  ? 'bg-accent text-surface shadow-card'
                  : 'text-ink-secondary hover:text-ink'
              }`}
            >
              Statistical Details
            </button>
          </div>
          <button
            type="button"
            data-testid="interpretation-view-sql"
            disabled={sql.length === 0}
            onClick={() => onInspectSql(sqlTitle, sql)}
            className="inline-flex shrink-0 items-center gap-1.5 rounded-sm border border-border bg-surface px-3 py-1.5 text-xs font-medium text-ink-secondary transition-colors hover:border-border-strong hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:cursor-not-allowed disabled:opacity-50"
          >
            <svg
              className="h-3.5 w-3.5"
              viewBox="0 0 16 16"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.6"
              aria-hidden="true"
            >
              <path d="M5 4L2 8l3 4M11 4l3 4-3 4M9.5 3l-3 10" strokeLinecap="round" strokeLinejoin="round" />
            </svg>
            <span>View SQL</span>
            <span className="tabular-nums rounded-sm bg-surface-muted px-1.5 py-0.5 font-mono text-[13px] text-ink-muted">
              {sql.length}
            </span>
          </button>
        </div>
      </div>

      {activeTab === 'executive' ? (
        <div
          id={execPanelId}
          role="tabpanel"
          aria-labelledby={execTabId}
          className="space-y-3 p-5"
        >
          <h3 className="text-base font-semibold tracking-tight text-ink">
            {interpretation.executive.headline}
          </h3>
          <p className="text-sm leading-relaxed text-ink-secondary">
            {interpretation.executive.takeaway}
          </p>
          <div className="rounded-md border border-accent/20 bg-accent-subtle/70 px-4 py-3">
            <div className="text-[13px] font-semibold uppercase tracking-wider text-accent-ink">
              Recommended Action
            </div>
            <p className="mt-1 text-sm font-medium text-ink">
              {interpretation.executive.action}
            </p>
          </div>
        </div>
      ) : (
        <div
          id={detailsPanelId}
          role="tabpanel"
          aria-labelledby={detailsTabId}
          className="space-y-4 p-5"
        >
          <div className="min-w-0">
            <div className="text-[13px] font-semibold uppercase tracking-wider text-ink-muted">
              Method / Test
            </div>
            <div className="mt-0.5 break-words text-sm font-semibold text-ink">
              {interpretation.details.test}
            </div>
          </div>

          {statEntries.length > 0 && (
            <div>
              <div className="text-[13px] font-semibold uppercase tracking-wider text-ink-muted">
                Test Statistics
              </div>
              <dl className="mt-2 grid grid-cols-2 gap-2.5 sm:grid-cols-3 lg:grid-cols-6">
                {statEntries.map(([key, value]) => (
                  <div
                    key={key}
                    className="rounded-md border border-border bg-surface-subtle px-3 py-2"
                  >
                    <dt className="text-[13px] leading-snug text-ink-muted">
                      {renderStatTermLabel(key)}
                    </dt>
                    <dd className="mt-0.5 tabular-nums font-mono text-xs font-semibold text-ink">
                      {formatStatValue(key, value)}
                    </dd>
                  </div>
                ))}
              </dl>
            </div>
          )}

          {assumptions.length > 0 && (
            <div>
              <div className="text-[13px] font-semibold uppercase tracking-wider text-ink-muted">
                Assumption Checks
              </div>
              <ul className="mt-2 space-y-2">
                {assumptions.map((check, idx) => (
                  <li
                    key={`${check.name}-${idx}`}
                    className="flex flex-wrap items-start gap-2.5 rounded-md border border-border bg-surface-subtle px-3 py-2 text-xs"
                  >
                    <span
                      className={`mt-0.5 inline-flex shrink-0 items-center gap-1 rounded-sm border px-1.5 py-0.5 text-[13px] font-semibold ${
                        check.passed
                          ? 'border-signal/25 bg-signal-subtle text-signal'
                          : 'border-critical/25 bg-critical-subtle text-critical'
                      }`}
                    >
                      <span aria-hidden="true">{check.passed ? '✓' : '✕'}</span>
                      {check.passed ? 'Passed' : 'Failed'}
                    </span>
                    <div className="min-w-0 flex-1">
                      <div className="font-medium text-ink">{check.name}</div>
                      <p className="mt-0.5 text-ink-secondary">{check.note}</p>
                    </div>
                  </li>
                ))}
              </ul>
            </div>
          )}

          {interpretation.details.notes && (
            <div className="rounded-md border border-border bg-surface-subtle px-3.5 py-2.5 text-xs text-ink-secondary">
              <span className="font-semibold text-ink">Notes: </span>
              {interpretation.details.notes}
            </div>
          )}
        </div>
      )}
    </section>
  );
}
