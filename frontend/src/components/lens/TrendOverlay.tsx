import type { components } from '../../api/types';
import { Term } from '../explain';
import { formatPValue, type TrendLensOverlay } from './types';

type TrendMetric = NonNullable<components['schemas']['ChartOptions']['metric']>;

export function TrendLensBanner({
  overlay,
  metric = 'conversion_pct',
}: {
  overlay: TrendLensOverlay | null;
  metric?: TrendMetric;
}) {
  if (!overlay) return null;
  const hasCi = metric === 'conversion_pct' && overlay.conversion_ci.length >= 2;
  const expectedRange = overlay.expected_range.filter((p) => p.metric === metric);
  const hasExpectedRange = expectedRange.length >= 2;
  const meta = overlay.expected_range_meta;
  const changepoints = overlay.changepoints;

  if (!hasCi && !hasExpectedRange && changepoints.length === 0) return null;

  const counts = meta ? Object.values(meta.window_counts) : [];
  const minK = counts.length > 0 ? Math.min(...counts) : 3;
  const maxK = counts.length > 0 ? Math.max(...counts) : 6;
  const hasSmallK = minK <= 3;

  return (
    <div
      data-lens-banner="trend"
      className="space-y-1.5 rounded-md border border-border bg-surface-subtle px-3 py-2 text-xs text-ink-secondary"
    >
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        {hasCi && (
          <span className="inline-flex items-center gap-1.5">
            <span
              aria-hidden="true"
              className="inline-block h-2 w-3 rounded-[2px] bg-accent/35 ring-1 ring-accent/50"
            />
            <span>
              Indigo ribbon: <Term id="confidence_interval">95% CI</Term> of each month&apos;s rate
            </span>
          </span>
        )}

        {hasExpectedRange && (
          <span className="inline-flex items-center gap-1.5" data-testid="trend-expected-range-legend">
            <span
              aria-hidden="true"
              className="inline-block h-2 w-3 rounded-[2px] border border-dashed border-warning/70 bg-warning/15"
            />
            <span>
              Expected range: trailing {minK === maxK ? `${maxK}` : `${minK}–${maxK}`} prior months
              {meta?.calendar_normalized ? ' (per-day normalized)' : ''}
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
              className="tabular-nums"
            >
              <span aria-hidden="true" className="mr-1 text-[13px] text-ink-muted">
                ◆
              </span>
              <span>
                {related ? 'Related event' : <Term id="changepoint">Changepoint</Term>}{' '}
                {cp.date}: {deviceLabel}
                {metricLabel} stepped {magStr} ({formatPValue(cp.p_value)})
                {related &&
                  ' · another metric, shown for context; its effect on conversion is not measured'}
              </span>
            </span>
          );
        })}
      </div>

      {hasExpectedRange && meta && (
        <details
          className="text-xs text-ink-muted"
          data-testid="trend-expected-range-details"
        >
          <summary className="cursor-pointer select-none font-medium text-ink-secondary hover:text-ink">
            Expected-range details (k = {minK}–{maxK} prior months)
          </summary>
          <p className="mt-1 leading-snug">
            95% t-prediction interval{' '}
            <span className="font-mono text-[13px]">mean ± t(k−1) · s · √(1 + 1/k)</span>{' '}
            over up to {meta.max_window} prior months (minimum {meta.min_window}).
            {meta.calendar_normalized
              ? ' Flow totals are divided by calendar days over the trailing baseline and scaled by each target month’s days so 28-, 30-, and 31-day months do not trigger false alarms.'
              : ''}
            {hasSmallK
              ? ' Early points with k = 3 prior months (df = 2, t = 4.303) are intentionally wide until 6 prior months accumulate.'
              : ''}
          </p>
        </details>
      )}
    </div>
  );
}
