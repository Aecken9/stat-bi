import type { components } from '../../api/types';
import type { TermId } from '../../explain/glossary';
import { Term } from '../explain';

type OverviewCheck = components['schemas']['OverviewCheck'];
type StatLabPreset = components['schemas']['StatLabPreset'];

export interface CheckCalloutProps {
  check: OverviewCheck;
  onInvestigate?: (preset: StatLabPreset) => void;
}

function severityMeta(severity: OverviewCheck['severity']): {
  symbol: string;
  label: string;
  badgeClasses: string;
  cardClasses: string;
} {
  switch (severity) {
    case 'critical':
      return {
        symbol: '●',
        label: 'Critical',
        badgeClasses: 'border-critical/30 bg-surface text-critical',
        cardClasses: 'border-critical/30 bg-critical-subtle/50',
      };
    case 'warn':
      return {
        symbol: '▲',
        label: 'Warning',
        badgeClasses: 'border-warning/30 bg-surface text-warning',
        cardClasses: 'border-warning/30 bg-warning-subtle/55',
      };
    case 'info':
    default:
      return {
        symbol: '○',
        label: 'Audit Note',
        badgeClasses: 'border-accent/25 bg-surface text-accent-ink',
        cardClasses: 'border-accent/25 bg-accent-subtle/45',
      };
  }
}

const KIND_LABELS: Record<CheckCalloutProps['check']['kind'], string> = {
  skew: 'skew',
  small_n: 'small groups',
  missing: 'missing values',
  multiple_comparisons: 'multiple comparisons',
};

const EVIDENCE_LABELS: Record<string, string> = {
  skew: 'skew',
  mean: 'mean',
  median: 'median',
  value: 'value',
  n: 'rows',
  n_small_values: 'values under 30 rows',
  n_missing: 'missing rows',
  pct_missing: 'missing',
  groups_tested: 'groups tested',
  groups_skipped: 'groups skipped',
  significant_after_bh: 'significant after BH',
  min_p_value: 'min p',
  min_q_value: 'min q',
};

const EVIDENCE_TERMS: Partial<Record<string, TermId>> = {
  skew: 'skewness',
  mean: 'median_vs_mean',
  median: 'median_vs_mean',
  significant_after_bh: 'bh_fdr',
  min_p_value: 'p_value',
  min_q_value: 'bh_fdr',
};

const KIND_TERMS: Partial<Record<CheckCalloutProps['check']['kind'], TermId>> = {
  skew: 'skewness',
  multiple_comparisons: 'bh_fdr',
};

function formatEvidenceValue(key: string, value: number | string): string {
  if (typeof value === 'string') return value;
  if (!Number.isFinite(value)) return 'n/a';
  if (/(p|q)_value$/.test(key)) {
    return value < 0.001 ? '< 0.001' : value.toFixed(3);
  }
  if (key.startsWith('pct_')) return `${value.toFixed(1)}%`;
  return value.toLocaleString(
    'en-US',
    Math.abs(value) < 1 ? { maximumSignificantDigits: 3 } : { maximumFractionDigits: 2 },
  );
}

export function CheckCallout({ check, onInvestigate }: CheckCalloutProps) {
  const meta = severityMeta(check.severity);
  const evidenceEntries = Object.entries(check.evidence);
  // Null when no Stat Lab module can run on the table; the message says why.
  const preset = check.investigate;

  return (
    <div
      data-testid={`overview-check-${check.kind}-${check.column}`}
      data-check-kind={check.kind}
      data-check-column={check.column}
      className={`rounded-md border p-3 text-xs ${meta.cardClasses}`}
    >
      <div className="flex flex-col items-start gap-2">
        <div className="min-w-0 space-y-1">
          <div className="flex flex-wrap items-center gap-1.5">
            <span
              className={`inline-flex items-center gap-1 rounded-sm border px-1.5 py-0.5 text-[13px] font-semibold uppercase tracking-wide ${meta.badgeClasses}`}
            >
              <span aria-hidden="true" className="text-[13px]">
                {meta.symbol}
              </span>
              {meta.label}
            </span>
            <span className="rounded-sm bg-surface/80 px-1.5 py-0.5 font-mono text-[13px] text-ink-muted">
              {KIND_TERMS[check.kind] ? (
                <Term id={KIND_TERMS[check.kind]!}>{KIND_LABELS[check.kind]}</Term>
              ) : (
                KIND_LABELS[check.kind]
              )}
            </span>
          </div>
          <p className="font-semibold text-ink">{check.title}</p>
          <p className="text-ink-secondary leading-relaxed">{check.message}</p>
          {evidenceEntries.length > 0 && (
            <div className="flex flex-wrap gap-1 pt-0.5">
              {evidenceEntries.map(([k, v]) => {
                const label = EVIDENCE_LABELS[k] ?? k.replace(/_/g, ' ');
                const termId = EVIDENCE_TERMS[k];
                return (
                  <span
                    key={k}
                    className="tabular-nums rounded-sm border border-border/80 bg-surface/90 px-1.5 py-0.5 font-mono text-[13px] text-ink-secondary"
                  >
                    {termId ? <Term id={termId}>{label}</Term> : label}:{' '}
                    {formatEvidenceValue(k, v)}
                  </span>
                );
              })}
            </div>
          )}
        </div>

        {onInvestigate && preset && (
          <button
            type="button"
            data-testid={`overview-investigate-${check.kind}-${check.column}`}
            onClick={() => onInvestigate(preset)}
            className="shrink-0 rounded-sm border border-accent/30 bg-surface px-2.5 py-1 text-xs font-medium text-accent-ink transition-colors hover:bg-accent-subtle focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
          >
            Investigate in Stat Lab →
          </button>
        )}
      </div>
    </div>
  );
}
