import type { components } from '../../api/types';
import { EvidenceBadge, VerdictPill } from '../explain';
import { formatSig } from './types';

type Verdict = components['schemas']['Verdict'];
type EvidenceLevel = NonNullable<components['schemas']['ChartResponse']['evidence_level']>;

const STATE_LABEL: Record<Verdict['state'], string> = {
  clear_change: 'Clear change',
  inconclusive: 'Inconclusive',
  no_meaningful_change: 'No meaningful change',
  insufficient_data: 'Insufficient data',
};

const UNIT: Record<Verdict['unit'], string> = {
  pp: 'pp',
  pct: '%',
  usd: 'USD',
  count: '',
  ms: 'ms',
  units: '',
};

function formatValue(value: number, unit: Verdict['unit']): string {
  if (unit === 'usd') {
    const sign = value > 0 ? '+' : value < 0 ? '−' : '';
    return `${sign}$${formatSig(Math.abs(value), '', false)}`;
  }
  return formatSig(value, UNIT[unit]);
}

/** The card's one verdict pill (API.md Wave 5 pin 5, stats-audit D15). */
export function CardVerdictPill({ verdict, subject }: { verdict: Verdict; subject?: string }) {
  const estimate = verdict.estimate;
  const direction =
    estimate === null || estimate === 0 ? 'neutral' : estimate > 0 ? 'up' : 'down';
  const change =
    estimate === null
      ? null
      : `${formatValue(estimate, verdict.unit)}${
          verdict.relative_pct != null && verdict.unit === 'pp'
            ? ` (${formatSig(verdict.relative_pct, '%')})`
            : ''
        }`;
  const interval =
    verdict.ci_low !== null && verdict.ci_high !== null
      ? `${Math.round(verdict.ci_level * 100)}% CI ${formatValue(
          verdict.ci_low,
          verdict.unit,
        )} to ${formatValue(verdict.ci_high, verdict.unit)}`
      : null;
  const threshold =
    verdict.threshold !== null
      ? `smallest change worth acting on ±${formatValue(verdict.threshold, verdict.unit).replace(/^\+/, '')}`
      : null;
  const detail = [subject && change ? `${subject}: ${change}` : change, interval, threshold, verdict.method]
    .filter(Boolean)
    .join(' · ');
  return (
    <span data-card-verdict={verdict.state} className="inline-flex">
      <VerdictPill
        state={verdict.state}
        direction={direction}
        label={change ? `${STATE_LABEL[verdict.state]} · ${change}` : undefined}
        detail={detail}
      />
    </span>
  );
}

/**
 * The comparison window, printed in the same place on every card (D14), with the card's
 * evidence level in the Statistical Lens (D16).
 */
export function CardWindow({
  chartId,
  window,
  evidenceLevel,
  isStatistical,
}: {
  chartId: string;
  window: string | null | undefined;
  evidenceLevel: EvidenceLevel | null | undefined;
  isStatistical: boolean;
}) {
  const badge = isStatistical && evidenceLevel ? evidenceLevel : null;
  if (!window && !badge) return null;
  return (
    <div
      data-comparison-window={chartId}
      className="mt-1 flex flex-wrap items-center gap-2 text-[11px] text-ink-muted"
    >
      {window && (
        <span className="tabular-nums">
          <span className="sr-only">Comparison window: </span>
          {window}
        </span>
      )}
      {badge && <EvidenceBadge level={badge} />}
    </div>
  );
}
