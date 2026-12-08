import { Term } from '../explain';
import { formatPValue, type TrendLensOverlay } from './types';

export function TrendLensBanner({
  overlay,
}: {
  overlay: TrendLensOverlay | null;
}) {
  if (!overlay) return null;
  const hasCi = overlay.conversion_ci.length >= 2;
  const changepoints = overlay.changepoints;

  if (!hasCi && changepoints.length === 0) return null;

  return (
    <div
      data-lens-banner="trend"
      className="flex flex-wrap items-center gap-x-3 gap-y-1 rounded-md border border-border bg-surface-subtle px-3 py-2 text-[11px] text-ink-secondary"
    >
      {hasCi && (
        <span className="inline-flex items-center gap-1.5">
          <span
            aria-hidden="true"
            className="inline-block h-2 w-3 rounded-[2px] bg-accent/35 ring-1 ring-accent/50"
          />
          <span>
            Shaded band: <Term id="confidence_interval">95% CI</Term> of each month&apos;s rate
          </span>
        </span>
      )}

      {changepoints.map((cp) => {
        const sign = cp.magnitude >= 0 ? '+' : '−';
        const isMs = /_ms$/i.test(cp.metric);
        const magStr = isMs
          ? `${sign}${Math.round(Math.abs(cp.magnitude))} ms`
          : `${sign}${Math.abs(cp.magnitude).toFixed(2)}`;
        const metricLabel = cp.metric
          .replace(/_(ms|pct)$/i, '')
          .replace(/_/g, ' ');
        const deviceLabel = cp.device ? `${cp.device} ` : '';
        const related = cp.kind !== 'changepoint';
        return (
          <span
            key={`${cp.metric}-${cp.date}`}
            data-trend-event={related ? 'related_event' : 'changepoint'}
            className="inline-flex flex-wrap items-center gap-1 tabular-nums"
          >
            <span aria-hidden="true" className="text-[9px] text-ink-muted">
              ◆
            </span>
            <span>
              {related ? 'Related event' : <Term id="changepoint">Changepoint</Term>}{' '}
              {cp.date}: {deviceLabel}
              {metricLabel} stepped {magStr} ({formatPValue(cp.p_value)})
              {related && ' · another metric, shown for context; its effect on conversion is not measured'}
            </span>
          </span>
        );
      })}
    </div>
  );
}
