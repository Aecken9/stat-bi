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
      className="flex flex-wrap items-center gap-2 rounded-md border border-border bg-surface-subtle px-3 py-2 text-[11px]"
    >
      {hasCi && (
        <span className="inline-flex items-center gap-1.5 rounded-sm border border-accent/25 bg-accent-subtle px-2 py-0.5 font-medium text-accent-ink">
          <span
            aria-hidden="true"
            className="inline-block h-2 w-3 rounded-[2px] bg-accent/35 ring-1 ring-accent/50"
          />
          <span>
            <Term id="confidence_interval">95% CI</Term> ribbon active
          </span>
        </span>
      )}

      {changepoints.map((cp) => {
        const sign = cp.magnitude >= 0 ? '+' : '−';
        const isMs = /_ms$/i.test(cp.metric);
        const magStr = isMs
          ? `${sign}${Math.abs(cp.magnitude).toFixed(1)} ms`
          : `${sign}${Math.abs(cp.magnitude).toFixed(2)}`;
        const metricLabel = cp.metric
          .replace(/_(ms|pct)$/i, '')
          .replace(/_/g, ' ');
        const deviceLabel = cp.device ? `${cp.device} ` : '';
        return (
          <span
            key={`${cp.metric}-${cp.date}`}
            className="inline-flex flex-wrap items-center gap-1.5 rounded-sm border border-critical/25 bg-critical-subtle px-2 py-0.5 tabular-nums font-medium text-critical"
          >
            <span aria-hidden="true" className="text-[9px]">
              ●
            </span>
            <span>
              <Term id="changepoint">Changepoint</Term> {cp.date}: {deviceLabel}
              {metricLabel} {magStr}
            </span>
            <span className="font-mono text-[10px] opacity-85">
              ({formatPValue(cp.p_value)})
            </span>
          </span>
        );
      })}
    </div>
  );
}
