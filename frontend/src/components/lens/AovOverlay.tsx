import {
  computeNaivePromoMarginDiff,
  type QuarterComputedSummary,
} from '../../charts/lensBuilders';
import { ConceptButton, Term } from '../explain';
import {
  formatPValue,
  formatSignedUsd,
  type AovChartData,
  type AovLensOverlay,
} from './types';

export function AovLensBanner({
  data,
  overlay,
  view,
  excludeTop1Pct,
  onToggleExcludeTop1Pct,
  summaries,
}: {
  data: AovChartData;
  overlay: AovLensOverlay | null;
  view: 'quarters' | 'promo';
  excludeTop1Pct: boolean;
  onToggleExcludeTop1Pct: () => void;
  summaries: QuarterComputedSummary[];
}) {
  if (!overlay) return null;

  if (view === 'promo') {
    const adjusted = overlay.promo_adjusted;
    const naive = computeNaivePromoMarginDiff(data);
    if (!adjusted || !naive) return null;

    const reversed =
      (naive.diff > 0 && adjusted.estimate < 0) ||
      (naive.diff < 0 && adjusted.estimate > 0);

    return (
      <div
        role="status"
        data-lens-banner="aov-promo"
        className="space-y-2 rounded-md border border-critical/30 bg-critical-subtle/50 px-3 py-2.5 text-xs"
      >
        <div className="flex flex-wrap items-center justify-between gap-2">
          <span className="inline-flex items-center gap-1.5 font-semibold text-critical">
            <span aria-hidden="true">▲</span>
            {reversed ? (
              <span>
                <Term id="confounder">Confounded</Term> Promo Association — Sign Reversal
              </span>
            ) : (
              <span>
                <Term id="adjusted_association">Adjusted</Term> Promo Association (
                <Term id="ols">OLS</Term>)
              </span>
            )}
            <ConceptButton id="driver_vs_confounder" label="Explain driver vs. confounder" />
          </span>
          <span className="tabular-nums font-mono text-[10px] text-ink-secondary">
            {formatPValue(adjusted.p_value)}
          </span>
        </div>

        <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
          <div className="rounded-sm border border-warning/30 bg-warning-subtle/70 px-2.5 py-1.5">
            <div className="text-[10px] font-medium uppercase tracking-wide text-warning">
              Naive (group mean difference)
            </div>
            <div className="mt-0.5 tabular-nums text-xs font-semibold text-ink">
              {formatSignedUsd(naive.diff)} net margin / order
            </div>
            <div className="tabular-nums text-[10px] text-ink-secondary">
              ${naive.promoMargin.toFixed(2)} with the code vs ${naive.baseMargin.toFixed(2)}{' '}
              without
            </div>
          </div>

          <div className="rounded-sm border border-critical/30 bg-surface px-2.5 py-1.5">
            <div className="text-[10px] font-medium uppercase tracking-wide text-critical">
              <Term id="adjusted_association">Adjusted</Term> (<Term id="ols">OLS</Term>)
            </div>
            <div className="mt-0.5 tabular-nums text-xs font-semibold text-critical">
              {formatSignedUsd(adjusted.estimate)} net margin / order
            </div>
            <div className="tabular-nums text-[10px] text-ink-secondary">
              <Term id="confidence_interval">95% CI</Term> [{formatSignedUsd(adjusted.ci_low)},{' '}
              {formatSignedUsd(adjusted.ci_high)}]
            </div>
          </div>
        </div>

        <p className="tabular-nums text-[10px] text-ink-secondary">
          Both figures are per order. Lifetime value is a different measure, revenue per
          customer: ${naive.promoLtv.toFixed(0)} with the code vs ${naive.baseLtv.toFixed(0)}{' '}
          without.
        </p>
      </div>
    );
  }

  if (summaries.length === 0) return null;

  const matchedWholesale = summaries.reduce(
    (sum, s) => sum + s.wholesale.length,
    0,
  );
  const excludedWholesale = summaries.reduce(
    (sum, s) => sum + (s.wholesale.length - s.wholesaleActive.length),
    0,
  );
  const totalExcluded = summaries.reduce(
    (sum, s) => sum + s.active.excludedCount,
    0,
  );

  return (
    <div
      data-lens-banner="aov-quarters"
      className="space-y-2 rounded-md border border-border bg-surface-subtle px-3 py-2 text-[11px]"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <button
          type="button"
          role="switch"
          aria-checked={excludeTop1Pct}
          data-toggle="exclude-top-1pct"
          onClick={onToggleExcludeTop1Pct}
          className={`inline-flex items-center gap-2 rounded-sm border px-2.5 py-1 text-[11px] font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent ${
            excludeTop1Pct
              ? 'border-accent bg-accent-subtle text-accent-ink'
              : 'border-border-strong bg-surface text-ink-secondary hover:text-ink'
          }`}
        >
          <span
            aria-hidden="true"
            className={`relative inline-flex h-3.5 w-6 shrink-0 items-center rounded-full transition-colors ${
              excludeTop1Pct ? 'bg-accent' : 'bg-border-strong'
            }`}
          >
            <span
              className={`inline-block h-2.5 w-2.5 rounded-full bg-surface transition-transform ${
                excludeTop1Pct ? 'translate-x-3' : 'translate-x-0.5'
              }`}
            />
          </span>
          <span>Exclude Top 1% Outliers</span>
        </button>

        {excludeTop1Pct ? (
          <span className="inline-flex items-center gap-1 rounded-full border border-signal/30 bg-signal-subtle px-2 py-0.5 tabular-nums text-[10px] font-medium text-signal">
            <span aria-hidden="true">○</span>
            {excludedWholesale > 0
              ? `${totalExcluded} top-1% orders excluded (incl. ${excludedWholesale} wholesale)`
              : `${totalExcluded} top-1% orders excluded`}
          </span>
        ) : matchedWholesale > 0 ? (
          <span className="inline-flex items-center gap-1 rounded-full border border-critical/25 bg-critical-subtle px-2 py-0.5 tabular-nums text-[10px] font-medium text-critical">
            <span aria-hidden="true">●</span>
            {matchedWholesale} wholesale {matchedWholesale === 1 ? 'outlier' : 'outliers'} marked
          </span>
        ) : null}
      </div>

      <div className="grid grid-cols-1 gap-1.5 sm:grid-cols-2">
        {summaries.map((s) => {
          const displayedSkew = s.activeSkew;
          const isExtremeSkew =
            displayedSkew !== null && Math.abs(displayedSkew) >= 3;
          const meanShift = s.active.mean - s.full.mean;
          return (
            <div
              key={s.period}
              className="flex flex-wrap items-center justify-between gap-x-2 gap-y-1 rounded-sm border border-border/80 bg-surface px-2.5 py-1.5 tabular-nums"
            >
              <div>
                <div className="flex items-center gap-1.5">
                  <span className="font-semibold text-ink">{s.period}</span>
                  {displayedSkew !== null && (
                    <span
                      data-skew-chip={s.period}
                      title={
                        excludeTop1Pct && s.fullSkew !== null
                          ? `Skewness after excluding top 1% (was ${s.fullSkew.toFixed(2)} before trim)`
                          : 'Sample skewness (Fisher γ₁)'
                      }
                      className={`rounded-sm px-1.5 py-0.5 font-mono text-[10px] font-medium ${
                        isExtremeSkew
                          ? 'bg-warning-subtle text-warning'
                          : 'bg-surface-muted text-ink-secondary'
                      }`}
                    >
                      <Term id="skewness">skew γ₁</Term> = {displayedSkew.toFixed(2)}
                    </span>
                  )}
                </div>
                <div className="mt-0.5 text-[10px] text-ink-muted">
                  <Term id="median_vs_mean">Median</Term> ${s.active.median.toFixed(2)} · n ={' '}
                  {s.active.count.toLocaleString()}
                </div>
              </div>

              <div className="text-right">
                <div className="text-xs font-semibold text-ink">
                  {excludeTop1Pct ? (
                    <>
                      <span className="mr-1 text-[10px] font-normal text-ink-muted line-through">
                        ${s.full.mean.toFixed(2)}
                      </span>
                      <span className="text-accent-ink">
                        ${s.active.mean.toFixed(2)}
                      </span>
                    </>
                  ) : (
                    <span>${s.active.mean.toFixed(2)}</span>
                  )}
                </div>
                <div className="text-[10px] text-ink-muted">
                  {excludeTop1Pct
                    ? `Mean ${formatSignedUsd(meanShift)}`
                    : 'Mean AOV'}
                </div>
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}
