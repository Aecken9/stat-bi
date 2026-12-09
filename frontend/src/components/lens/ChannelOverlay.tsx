import type { ReactNode } from 'react';
import { semanticColors, theme } from '../../theme';
import { ConceptButton, Term } from '../explain';
import {
  formatPValue,
  formatSig,
  formatSigInterval,
  formatSignedPp,
  type ChannelChartData,
  type ChannelLensOverlay,
  type KitagawaBreakdown,
} from './types';

function directionStyle(value: number) {
  return { color: value >= 0 ? theme.colors.up : theme.colors.down };
}

function EffectReadout({
  label,
  value,
  ci,
}: {
  label: ReactNode;
  value: number;
  ci: [number, number] | null;
}) {
  return (
    <span className="inline-flex flex-wrap items-baseline gap-1">
      <span className="text-ink-secondary">{label}</span>
      <strong className="tabular-nums" style={directionStyle(value)}>
        {formatSig(value, 'pp')}
      </strong>
      {ci && (
        <span className="tabular-nums text-[13px] text-ink-muted">
          95% CI {formatSigInterval(ci)}
        </span>
      )}
    </span>
  );
}

/** One plain sentence on the blended change, with pp and % together (LANGUAGE.md §2). */
function blendedSentence(k: KitagawaBreakdown, first: string, second: string): string | null {
  if (k.q2_rate_pct === null || k.q3_rate_pct === null || k.q2_rate_pct === 0) return null;
  const relative = (100 * k.total_change_pp) / k.q2_rate_pct;
  return `${first} ${k.q2_rate_pct.toFixed(2)}% → ${second} ${k.q3_rate_pct.toFixed(2)}% (${formatSig(
    k.total_change_pp,
    'pp',
  )}, ${formatSig(relative, '%')})`;
}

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

  const firstPeriod = data.periods[0] ?? 'Prior';
  const secondPeriod = data.periods[1] ?? 'Current';
  const total = overlay.channels.length;
  const up = overlay.channels_up;
  const down = overlay.channels_down;
  const withChange = overlay.channels.filter(
    (c) => c.change_ci_pp !== null,
  );
  const noneClearAlone =
    withChange.length > 0 &&
    withChange.every((c) => c.change_ci_pp![0] <= 0 && c.change_ci_pp![1] >= 0);

  if (overlay.simpson_detected) {
    const shareDelta = biggestShareMover
      ? biggestShareMover.q3_share_pct - biggestShareMover.q2_share_pct
      : null;
    const rose = kitagawa ? kitagawa.total_change_pp < 0 : true;
    const sameWay = rose ? up : down;
    const caution = semanticColors.caution;

    return (
      <div
        role="status"
        data-lens-banner="simpson"
        className="space-y-1.5 rounded-md border px-3 py-2 text-xs"
        style={{ borderColor: caution.border, backgroundColor: caution.bg }}
      >
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div
            className="flex items-center gap-1.5 font-semibold"
            style={{ color: caution.fg }}
          >
            <span aria-hidden="true">◆</span>
            <span>
              <Term id="simpsons_paradox">Simpson&apos;s paradox</Term>
            </span>
            <ConceptButton id="rate_vs_mix" label="Explain rate vs. mix breakdown" />
          </div>
          {biggestShareMover && shareDelta !== null && (
            <span className="tabular-nums text-[13px] text-ink-secondary">
              Mix shift:{' '}
              <strong className="text-ink">{biggestShareMover.channel}</strong>{' '}
              {biggestShareMover.q2_share_pct.toFixed(1)}% →{' '}
              {biggestShareMover.q3_share_pct.toFixed(1)}% of sessions (
              {formatSignedPp(shareDelta, 1)})
            </span>
          )}
        </div>

        <p className="leading-relaxed text-ink">
          Conversion {rose ? 'rose' : 'fell'} in{' '}
          {sameWay !== null && sameWay === total ? `all ${total}` : `${sameWay ?? 'most'} of ${total}`}{' '}
          channels, yet the blended rate {rose ? 'fell' : 'rose'}
          {kitagawa && blendedSentence(kitagawa, firstPeriod, secondPeriod)
            ? `: ${blendedSentence(kitagawa, firstPeriod, secondPeriod)}`
            : ''}
          .{' '}
          {noneClearAlone && "No single channel's change is clear on its own."}
        </p>

        {kitagawa && (
          <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-[13px]">
            <EffectReadout
              label={<Term id="kitagawa">Channels&apos; own rates</Term>}
              value={kitagawa.rate_effect_pp}
              ci={kitagawa.rate_effect_ci_pp}
            />
            <EffectReadout
              label={<Term id="kitagawa">Traffic mix</Term>}
              value={kitagawa.mix_effect_pp}
              ci={kitagawa.mix_effect_ci_pp}
            />
          </div>
        )}

        {(overlay.sign_test_p !== null || overlay.cmh_p !== null) && (
          <p
            data-testid="channel-consistency-tests"
            className="tabular-nums text-[13px] text-ink-secondary"
          >
            {overlay.sign_test_p !== null && sameWay !== null && (
              <span
                title={`Exact two-sided sign test: how often ${sameWay} of ${total} channels would move the same way by chance alone.`}
              >
                {sameWay} of {total} the same way: {formatPValue(overlay.sign_test_p)}{' '}
                (<Term id="sign_test">sign test</Term>)
              </span>
            )}
            {overlay.sign_test_p !== null && overlay.cmh_p !== null && ' · '}
            {overlay.cmh_p !== null && (
              <span title="Cochran–Mantel–Haenszel test: is the within-channel rate the same in both quarters? It weighs the size of the change, not just its direction.">
                size of the within-channel change: {formatPValue(overlay.cmh_p)} (
                <Term id="cmh_test">CMH</Term>)
              </span>
            )}
          </p>
        )}
      </div>
    );
  }

  if (!kitagawa) return null;

  return (
    <div
      data-lens-banner="kitagawa"
      className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-border bg-surface-subtle px-3 py-2 text-[13px]"
    >
      <span className="font-medium text-ink-secondary">
        <Term id="kitagawa">Rate vs. mix breakdown</Term>
        {blendedSentence(kitagawa, firstPeriod, secondPeriod)
          ? ` · ${blendedSentence(kitagawa, firstPeriod, secondPeriod)}`
          : ''}
      </span>
      <span className="flex flex-wrap gap-x-4">
        <EffectReadout
          label="Rates"
          value={kitagawa.rate_effect_pp}
          ci={kitagawa.rate_effect_ci_pp}
        />
        <EffectReadout
          label="Mix"
          value={kitagawa.mix_effect_pp}
          ci={kitagawa.mix_effect_ci_pp}
        />
      </span>
    </div>
  );
}
