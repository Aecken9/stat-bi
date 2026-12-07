import { ConceptButton, Term } from '../explain';
import {
  formatSignedPp,
  type ChannelChartData,
  type ChannelLensOverlay,
} from './types';

export function ChannelLensBanner({
  data,
  overlay,
}: {
  data: ChannelChartData;
  overlay: ChannelLensOverlay | null;
}) {
  if (!overlay) return null;

  const kitagawa = overlay.kitagawa;
  const channelsWithShares = overlay.channels.filter(
    (c): c is typeof c & { q2_share_pct: number; q3_share_pct: number } =>
      c.q2_share_pct !== null && c.q3_share_pct !== null,
  );
  const biggestShareMover =
    channelsWithShares.length > 0
      ? [...channelsWithShares].sort(
          (a, b) =>
            Math.abs(b.q3_share_pct - b.q2_share_pct) -
            Math.abs(a.q3_share_pct - a.q2_share_pct),
        )[0]
      : null;

  const maxMagnitude = kitagawa
    ? Math.max(
        Math.abs(kitagawa.rate_effect_pp),
        Math.abs(kitagawa.mix_effect_pp),
        Math.abs(kitagawa.total_change_pp),
        0.01,
      )
    : 1;

  const firstPeriod = data.periods[0] ?? 'Prior';
  const secondPeriod = data.periods[1] ?? 'Current';

  if (overlay.simpson_detected) {
    const shareDelta = biggestShareMover
      ? biggestShareMover.q3_share_pct - biggestShareMover.q2_share_pct
      : null;

    return (
      <div
        role="status"
        data-lens-banner="simpson"
        className="space-y-2.5 rounded-md border border-critical/30 bg-critical-subtle/50 px-3 py-2.5 text-xs"
      >
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-1.5 font-semibold text-critical">
            <span aria-hidden="true">▲</span>
            <span>
              <Term id="simpsons_paradox">Simpson&apos;s Paradox</Term> Alert
            </span>
            <ConceptButton id="rate_vs_mix" label="Explain rate vs. mix breakdown" />
          </div>
          {biggestShareMover && shareDelta !== null && (
            <span className="tabular-nums rounded-sm border border-critical/25 bg-surface px-2 py-0.5 text-[11px] font-medium text-ink-secondary">
              Mix driver:{' '}
              <strong className="text-ink">{biggestShareMover.channel}</strong>{' '}
              {biggestShareMover.q2_share_pct.toFixed(1)}% →{' '}
              {biggestShareMover.q3_share_pct.toFixed(1)}% (
              {formatSignedPp(shareDelta, 1)})
            </span>
          )}
        </div>

        {kitagawa && (
          <div className="space-y-2">
            <div className="grid grid-cols-3 gap-2">
              <div className="rounded-sm border border-border bg-surface px-2.5 py-1.5">
                <div className="text-[10px] font-medium uppercase tracking-wide text-ink-muted">
                  Total ({firstPeriod}→{secondPeriod})
                </div>
                <div className="mt-0.5 tabular-nums text-xs font-semibold text-ink">
                  {formatSignedPp(kitagawa.total_change_pp)}
                </div>
              </div>
              <div className="rounded-sm border border-signal/30 bg-signal-subtle/60 px-2.5 py-1.5">
                <div className="text-[10px] font-medium uppercase tracking-wide text-signal">
                  <Term id="kitagawa">Rate Effect</Term>
                </div>
                <div className="mt-0.5 tabular-nums text-xs font-semibold text-signal">
                  {formatSignedPp(kitagawa.rate_effect_pp)}
                </div>
              </div>
              <div className="rounded-sm border border-critical/30 bg-critical-subtle/70 px-2.5 py-1.5">
                <div className="text-[10px] font-medium uppercase tracking-wide text-critical">
                  <Term id="kitagawa">Mix Effect</Term>
                </div>
                <div className="mt-0.5 tabular-nums text-xs font-semibold text-critical">
                  {formatSignedPp(kitagawa.mix_effect_pp)}
                </div>
              </div>
            </div>

            <div className="space-y-1 rounded-sm border border-border/80 bg-surface/90 px-2.5 py-1.5 text-[10px]">
              <div className="flex items-center justify-between text-ink-muted">
                <span>
                  <Term id="kitagawa">Rate vs. mix breakdown</Term>: Total = Rate + Mix
                </span>
                <span className="tabular-nums font-mono text-ink-secondary">
                  {formatSignedPp(kitagawa.rate_effect_pp)} +{' '}
                  {formatSignedPp(kitagawa.mix_effect_pp)} ={' '}
                  {formatSignedPp(kitagawa.total_change_pp)}
                </span>
              </div>
              <div className="grid grid-cols-2 items-center gap-0.5 pt-0.5">
                <div className="flex justify-end border-r border-border-strong pr-1">
                  <div
                    aria-label={`Mix effect ${formatSignedPp(kitagawa.mix_effect_pp)}`}
                    className={`h-2 rounded-l-sm ${
                      kitagawa.mix_effect_pp < 0 ? 'bg-critical' : 'bg-signal'
                    }`}
                    style={{
                      width: `${Math.min(
                        100,
                        Math.round(
                          (Math.abs(kitagawa.mix_effect_pp) / maxMagnitude) * 100,
                        ),
                      )}%`,
                    }}
                  />
                </div>
                <div className="flex justify-start pl-1">
                  <div
                    aria-label={`Rate effect ${formatSignedPp(kitagawa.rate_effect_pp)}`}
                    className={`h-2 rounded-r-sm ${
                      kitagawa.rate_effect_pp >= 0 ? 'bg-signal' : 'bg-critical'
                    }`}
                    style={{
                      width: `${Math.min(
                        100,
                        Math.round(
                          (Math.abs(kitagawa.rate_effect_pp) / maxMagnitude) *
                            100,
                        ),
                      )}%`,
                    }}
                  />
                </div>
              </div>
            </div>
          </div>
        )}
      </div>
    );
  }

  if (!kitagawa) return null;

  return (
    <div
      data-lens-banner="kitagawa"
      className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-border bg-surface-subtle px-3 py-2 text-[11px]"
    >
      <span className="font-medium text-ink-secondary">
        <Term id="kitagawa">Rate vs. mix breakdown</Term> (
        <Term id="confidence_interval">95% CIs</Term> shown)
      </span>
      <span className="tabular-nums font-mono text-ink">
        Total {formatSignedPp(kitagawa.total_change_pp)} · Rate{' '}
        {formatSignedPp(kitagawa.rate_effect_pp)} · Mix{' '}
        {formatSignedPp(kitagawa.mix_effect_pp)}
      </span>
    </div>
  );
}
