// Callout text. Numbers come from the live blindspot audit so they match the cards;
// each sentence has a wording without them for when the audit is unavailable.
import type { BlindspotKind, TourAudit } from './audit';

function evidence(
  audit: TourAudit,
  kind: BlindspotKind,
  key: string,
): number | string | undefined {
  return audit.find((item) => item.kind === kind)?.evidence[key];
}

function num(audit: TourAudit, kind: BlindspotKind, key: string): number | null {
  const value = evidence(audit, kind, key);
  return typeof value === 'number' && Number.isFinite(value) ? value : null;
}

function text(audit: TourAudit, kind: BlindspotKind, key: string): string | null {
  const value = evidence(audit, kind, key);
  return typeof value === 'string' && value.length > 0 ? value : null;
}

function signed(value: number, digits: number): string {
  return `${value < 0 ? '−' : '+'}${Math.abs(value).toFixed(digits)}`;
}

function signedUsd(value: number): string {
  return `${value < 0 ? '−' : '+'}$${Math.abs(value).toFixed(2)}`;
}

export function phantomCrisisBody(audit: TourAudit): string {
  const delta = num(audit, 'phantom_crisis', 'delta_pct');
  const p = num(audit, 'phantom_crisis', 'p_value');
  const drop = delta === null ? 'down' : `down ${Math.abs(delta).toFixed(1)}%`;
  const verdict =
    p === null
      ? 'the drop cannot be told apart from chance'
      : `with no real change, a gap at least this large would still appear about ${Math.round(p * 100)}% of the time (p = ${p.toFixed(2)}), so the data cannot tell it apart from noise`;
  return `Traditional BI shows conversion ${drop} month over month and paints it red. The Statistical Lens adds a 95% interval on the change and a verdict: ${verdict}.`;
}

export function simpsonBody(audit: TourAudit): string {
  const rate = num(audit, 'simpson', 'rate_effect_pp');
  const mix = num(audit, 'simpson', 'mix_effect_pp');
  const share = num(audit, 'simpson', 'paid_social_share_change_pp');
  const split =
    rate === null || mix === null
      ? 'the mix effect outweighs the rate effect'
      : `rate effect ${signed(rate, 2)} pp, mix effect ${signed(mix, 2)} pp`;
  const gain =
    share === null ? 'a larger share of traffic' : `${share.toFixed(1)} more points of traffic share`;
  return `Blended conversion slipped from Q2 to Q3, yet every channel converted better. The Kitagawa split shows why (${split}): Paid Social, which converts poorly, took ${gain}.`;
}

export function smallSampleBody(audit: TourAudit): string {
  const name = text(audit, 'small_sample', 'campaign') ?? 'The leading campaign';
  const n = num(audit, 'small_sample', 'n_sessions');
  const raw = num(audit, 'small_sample', 'raw_pct');
  const shrunk = num(audit, 'small_sample', 'shrunk_pct');
  const rank = num(audit, 'small_sample', 'shrunk_rank');
  const tested = num(audit, 'multiple_testing', 'campaigns_tested');
  const significant = num(audit, 'multiple_testing', 'significant_after_bh');

  const sample = n === null ? 'a handful of sessions' : `only ${n} sessions`;
  const rate = raw === null ? '' : ` (${raw.toFixed(1)}%)`;
  const target = shrunk === null ? 'toward the average' : `to ${shrunk.toFixed(1)}%`;
  const place = rank === null ? '' : `, rank ${rank}`;
  const verdict =
    tested === null || significant === null
      ? 'The funnel plot sets each campaign against the limits expected for its sample size.'
      : `After Benjamini–Hochberg correction, ${significant} of ${tested} campaigns differ significantly from the pooled rate.`;
  return `${name} tops the raw leaderboard on ${sample}${rate}. Empirical Bayes shrinkage pulls it ${target}${place}. ${verdict}`;
}

export function whaleSkewBody(audit: TourAudit): string {
  const mean = num(audit, 'whale_skew', 'mean_change_pct');
  const median = num(audit, 'whale_skew', 'median_change_pct');
  const wholesale = num(audit, 'whale_skew', 'wholesale_orders');
  const trimmed = num(audit, 'whale_skew', 'mean_change_excl_top1pct');
  const headline =
    mean === null || median === null
      ? 'Mean order value surges in Q3 while the median falls.'
      : `From Q2 to Q3 mean order value moved ${signed(mean, 1)}% while the median moved ${signed(median, 1)}%.`;
  const cause =
    wholesale === 1
      ? '1 wholesale order stretches the right tail.'
      : wholesale === 0
        ? 'A few very large orders stretch the right tail.'
        : `${wholesale ?? 'A few'} wholesale orders stretch the right tail.`;
  const effect =
    trimmed === null
      ? 'Without the top 1% of orders, most of the surge in the mean goes away.'
      : `Without the top 1% of orders, the mean moves ${signed(trimmed, 1)}% instead.`;
  return `${headline} ${cause} ${effect}`;
}

export function confoundingBody(audit: TourAudit): string {
  const naive = num(audit, 'confounding', 'naive_effect_usd');
  const adjusted = num(audit, 'confounding', 'adjusted_effect_usd');
  const before =
    naive === null
      ? 'A naive comparison says SAVE20 orders earn more'
      : `A naive comparison puts SAVE20 at ${signedUsd(naive)} net margin per order`;
  const after =
    adjusted === null ? 'the estimate turns negative' : `the estimate flips to ${signedUsd(adjusted)}`;
  return `${before}, but VIPs use the code far more often. Comparing orders at the same customer tier and tenure, ${after}.`;
}

export function changepointSummary(audit: TourAudit): string {
  const date = text(audit, 'changepoint', 'date');
  const pct = num(audit, 'changepoint', 'shift_pct');
  const ms = num(audit, 'changepoint', 'shift_ms');
  const size = pct === null || ms === null ? '' : ` ${pct.toFixed(0)}% (${signed(ms, 0)} ms)`;
  const when = date === null ? '' : ` around ${date}`;
  return `Mobile checkout latency stepped up${size}${when}, found with STL decomposition and CUSUM changepoint detection.`;
}
