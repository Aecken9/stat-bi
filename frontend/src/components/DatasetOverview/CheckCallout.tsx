import type { components } from '../../api/types';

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

function formatEvidenceKey(key: string): string {
  return key
    .replace(/_pp$/i, '')
    .replace(/_pct$/i, '')
    .replace(/_/g, ' ');
}

function formatEvidenceValue(key: string, value: number | string): string {
  if (typeof value === 'string') return value;
  if (!Number.isFinite(value)) return 'n/a';
  if (/p_value|q_value/i.test(key)) {
    if (value < 0.001) return '< 0.001';
    return value.toFixed(3);
  }
  if (/pct/i.test(key)) {
    return `${value.toFixed(1)}%`;
  }
  if (Number.isInteger(value)) {
    return value.toLocaleString();
  }
  return value.toFixed(2);
}

export function CheckCallout({ check, onInvestigate }: CheckCalloutProps) {
  const meta = severityMeta(check.severity);
  const evidenceEntries = Object.entries(check.evidence ?? {}).slice(0, 4);

  return (
    <div
      data-testid={`overview-check-${check.kind}-${check.column}`}
      data-check-kind={check.kind}
      data-check-column={check.column}
      className={`rounded-md border p-3 text-xs ${meta.cardClasses}`}
    >
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0 flex-1 space-y-1">
          <div className="flex flex-wrap items-center gap-1.5">
            <span
              className={`inline-flex items-center gap-1 rounded-sm border px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wide ${meta.badgeClasses}`}
            >
              <span aria-hidden="true" className="text-[9px]">
                {meta.symbol}
              </span>
              {meta.label}
            </span>
            <span className="rounded-sm bg-surface/80 px-1.5 py-0.5 font-mono text-[10px] text-ink-muted">
              {check.kind}
            </span>
          </div>
          <p className="font-semibold text-ink">{check.title}</p>
          <p className="text-ink-secondary leading-relaxed">{check.message}</p>
          {evidenceEntries.length > 0 && (
            <div className="flex flex-wrap gap-1 pt-0.5">
              {evidenceEntries.map(([k, v]) => (
                <span
                  key={k}
                  className="tabular-nums rounded-sm border border-border/80 bg-surface/90 px-1.5 py-0.5 font-mono text-[10px] text-ink-secondary"
                >
                  {formatEvidenceKey(k)}: {formatEvidenceValue(k, v)}
                </span>
              ))}
            </div>
          )}
        </div>

        {onInvestigate && (
          <button
            type="button"
            data-testid={`overview-investigate-${check.kind}-${check.column}`}
            onClick={() => onInvestigate(check.investigate)}
            className="shrink-0 rounded-sm border border-accent/30 bg-surface px-2.5 py-1 text-xs font-medium text-accent-ink transition-colors hover:bg-accent-subtle focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
          >
            Investigate in Stat Lab →
          </button>
        )}
      </div>
    </div>
  );
}
