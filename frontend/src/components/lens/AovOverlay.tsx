import {
  computeNaivePromoMarginDiff,
  type AovSegment,
  type QuarterComputedSummary,
} from '../../charts/lensBuilders';
import { formatSigFigs } from '../StatLab/format';
import { ConceptButton, EvidenceBadge, Term, type EvidenceLevel } from '../explain';
import {
  formatPValue,
  formatSignedUsd,
  type AovChartData,
  type AovLensOverlay,
} from './types';

const SEGMENT_OPTIONS: readonly { id: AovSegment; label: string }[] = [
  { id: 'all', label: 'All' },
  { id: 'retail', label: 'Retail' },
  { id: 'wholesale', label: 'Wholesale' },
];

function formatUsd(val: number): string {
  return `$${val.toLocaleString('en-US', {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })}`;
}

export function AovLensBanner({
  data,
  overlay,
  view,
  segment,
  onSegmentChange,
  summaries,
  baselineMeans,
  comparisonWindow,
  evidenceLevel,
}: {
  data: AovChartData;
  overlay: AovLensOverlay | null;
  view: 'quarters' | 'promo';
  segment: AovSegment;
  onSegmentChange: (next: AovSegment) => void;
  summaries: QuarterComputedSummary[];
  baselineMeans?: Record<string, number>;
  comparisonWindow?: string | null;
  evidenceLevel?: EvidenceLevel | null;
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
          <div className="flex items-center gap-2">
            <EvidenceBadge level="adjusted_association" />
            <span className="tabular-nums font-mono text-[10px] text-ink-secondary">
              {formatPValue(adjusted.p_value)}
            </span>
          </div>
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

  if (summaries.length === 0 && segment === 'all') return null;

  const matchedWholesale = summaries.reduce(
    (sum, s) => sum + s.wholesale.length,
    0,
  );
  const totalOrders = summaries.reduce((sum, s) => sum + s.active.count, 0);

  return (
    <div
      data-lens-banner="aov-quarters"
      className="space-y-2 rounded-md border border-border bg-surface-subtle px-3 py-2 text-[11px]"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div
          role="group"
          aria-label="Order value segment"
          className="inline-flex rounded-sm border border-border bg-surface-muted p-0.5 text-[11px]"
        >
          {SEGMENT_OPTIONS.map((opt) => {
            const active = segment === opt.id;
            return (
              <button
                key={opt.id}
                type="button"
                data-testid={`aov-segment-${opt.id}`}
                aria-pressed={active}
                onClick={() => onSegmentChange(opt.id)}
                className={`rounded-sm px-2.5 py-0.5 font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent ${
                  active
                    ? 'bg-surface text-ink shadow-card'
                    : 'text-ink-secondary hover:text-ink'
                }`}
              >
                {opt.label}
              </button>
            );
          })}
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          {segment === 'retail' ? (
            <span className="inline-flex items-center gap-1 rounded-full border border-signal/30 bg-signal-subtle px-2 py-0.5 tabular-nums text-[10px] font-medium text-signal">
              <span aria-hidden="true">○</span>
              Retail orders only (wholesale separated)
            </span>
          ) : segment === 'wholesale' ? (
            <span className="inline-flex items-center gap-1 rounded-full border border-critical/25 bg-critical-subtle px-2 py-0.5 tabular-nums text-[10px] font-medium text-critical">
              <span aria-hidden="true">◆</span>
              {totalOrders} wholesale {totalOrders === 1 ? 'order' : 'orders'}
            </span>
          ) : matchedWholesale > 0 ? (
            <span className="inline-flex items-center gap-1 rounded-full border border-critical/25 bg-critical-subtle px-2 py-0.5 tabular-nums text-[10px] font-medium text-critical">
              <span aria-hidden="true">◆</span>
              {matchedWholesale} wholesale {matchedWholesale === 1 ? 'order' : 'orders'} included
            </span>
          ) : null}
          <EvidenceBadge level={evidenceLevel ?? 'descriptive'} />
        </div>
      </div>

      {summaries.length > 0 && (
        <div className="grid grid-cols-1 gap-1.5 sm:grid-cols-2">
          {summaries.map((s) => {
            const displayedSkew = s.activeSkew;
            const isExtremeSkew =
              displayedSkew !== null && Math.abs(displayedSkew) >= 3;
            const baselineMean = baselineMeans?.[s.period] ?? s.full.mean;
            const showRetailComparison =
              segment === 'retail' &&
              Number.isFinite(baselineMean) &&
              Math.abs(baselineMean - s.active.mean) >= 0.01;
            const meanShift = s.active.mean - baselineMean;

            return (
              <div
                key={s.period}
                className="flex flex-wrap items-center justify-between gap-x-2 gap-y-1 rounded-sm border border-border/80 bg-surface px-2.5 py-1.5 tabular-nums"
              >
                <div>
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span className="font-semibold text-ink">{s.period}</span>
                    {displayedSkew !== null && (
                      <span
                        data-skew-chip={s.period}
                        title={
                          s.tailDominated
                            ? 'Sample skewness (Fisher γ₁) — driven by a few extreme orders'
                            : 'Sample skewness (Fisher γ₁)'
                        }
                        className={`rounded-sm px-1.5 py-0.5 font-mono text-[10px] font-medium ${
                          isExtremeSkew
                            ? 'bg-warning-subtle text-warning'
                            : 'bg-surface-muted text-ink-secondary'
                        }`}
                      >
                        <Term id="skewness">skew γ₁</Term> ={' '}
                        {formatSigFigs(displayedSkew, 3)}
                      </span>
                    )}
                    {s.tailDominated && (
                      <span
                        data-tail-dominated={s.period}
                        className="rounded-sm border border-warning/30 bg-warning-subtle px-1.5 py-0.5 text-[10px] font-medium text-warning"
                      >
                        driven by a few orders
                      </span>
                    )}
                  </div>
                  <div className="mt-0.5 text-[10px] text-ink-muted">
                    <Term id="median_vs_mean">Median</Term> {formatUsd(s.active.median)} · n ={' '}
                    {s.active.count.toLocaleString()}
                  </div>
                </div>

                <div className="text-right">
                  <div className="text-xs font-semibold text-ink">
                    {showRetailComparison ? (
                      <>
                        <span className="mr-1 text-[10px] font-normal text-ink-muted line-through">
                          {formatUsd(baselineMean)}
                        </span>
                        <span className="text-accent-ink">
                          {formatUsd(s.active.mean)}
                        </span>
                      </>
                    ) : (
                      <span>{formatUsd(s.active.mean)}</span>
                    )}
                  </div>
                  <div className="text-[10px] text-ink-muted">
                    {showRetailComparison
                      ? `Mean ${formatSignedUsd(meanShift)} vs all`
                      : segment === 'wholesale'
                        ? 'Wholesale mean'
                        : 'Mean AOV'}
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      )}

      <p className="text-[10px] text-ink-muted">
        The mean is what adds up to revenue; the median is the typical order.
        {comparisonWindow ? ` · ${comparisonWindow}` : ''}
      </p>
    </div>
  );
}
