import type { components } from '../../api/types';

export type Coef = components['schemas']['Coef'];

/* -------------------------------------------------------------------------- */
/* Local view types for untyped v1 ChartData & LensOverlay shapes (API.md)    */
/* -------------------------------------------------------------------------- */

export interface TrendPoint {
  period: string;
  sessions: number;
  orders: number | null;
  conversion_pct: number;
  revenue: number | null;
  aov: number | null;
  net_margin: number | null;
}

export interface TrendSmallMultiple {
  group: string;
  points: TrendPoint[];
}

export interface TrendChartData {
  granularity?: string;
  points: TrendPoint[];
  small_multiples: TrendSmallMultiple[];
}

export interface TrendConversionCi {
  period: string;
  ci_low: number;
  ci_high: number;
}

export interface TrendExpectedRangePoint {
  period: string;
  metric: string;
  low: number;
  high: number;
}

export interface TrendExpectedRangeMeta {
  metric: string;
  max_window: number;
  min_window: number;
  ci_level: number;
  calendar_normalized: boolean;
  window_counts: Record<string, number>;
  t_critical: Record<string, number>;
}

export interface TrendChangepoint {
  metric: string;
  device: string | null;
  date: string;
  magnitude: number;
  p_value: number;
  /** `related_event`: a step in another metric, shown beside this one, never as its cause. */
  kind: 'related_event' | 'changepoint' | null;
  label: string | null;
}

export interface TrendLensOverlay {
  conversion_ci: TrendConversionCi[];
  changepoints: TrendChangepoint[];
  expected_range: TrendExpectedRangePoint[];
  expected_range_meta: TrendExpectedRangeMeta | null;
}

export interface ChannelQuarter {
  sessions: number | null;
  orders: number | null;
  conversion_pct: number;
  spend: number | null;
}

export interface ChannelRow {
  channel: string;
  q2: ChannelQuarter;
  q3: ChannelQuarter;
}

export interface ChannelChartData {
  periods: string[];
  rows: ChannelRow[];
  overall: {
    q2: ChannelQuarter;
    q3: ChannelQuarter;
  } | null;
}

export interface KitagawaBreakdown {
  total_change_pp: number;
  rate_effect_pp: number;
  mix_effect_pp: number;
  /** Bootstrap 95% intervals (API.md Wave 5 pin 10); null until the API sends them. */
  total_change_ci_pp: [number, number] | null;
  rate_effect_ci_pp: [number, number] | null;
  mix_effect_ci_pp: [number, number] | null;
  q2_rate_pct: number | null;
  q3_rate_pct: number | null;
}

export interface ChannelLensRow {
  channel: string;
  q2_share_pct: number | null;
  q3_share_pct: number | null;
  q2_ci_pct: [number, number] | null;
  q3_ci_pct: [number, number] | null;
  rate_effect_pp: number | null;
  mix_effect_pp: number | null;
  /** Later minus earlier quarter's rate, in points, with its 95% interval. */
  change_pp: number | null;
  change_ci_pp: [number, number] | null;
}

export interface ChannelLensOverlay {
  simpson_detected: boolean;
  kitagawa: KitagawaBreakdown | null;
  channels: ChannelLensRow[];
  channels_up: number | null;
  channels_down: number | null;
  sign_test_p: number | null;
  cmh_p: number | null;
  resamples: number | null;
}

export interface CampaignRow {
  campaign_id: number;
  campaign_name: string;
  channel: string;
  start_date: string;
  end_date: string;
  sessions: number;
  orders: number | null;
  /** Null when the campaign had no sessions in the window (it only spent). */
  conversion_pct: number | null;
  spend: number | null;
  revenue: number | null;
  roi: number | null;
}

export interface CampaignsChartData {
  rows: CampaignRow[];
}

export interface CampaignLensRow {
  campaign_id: number;
  ci_low: number;
  ci_high: number;
  shrunk_pct: number;
  raw_rank: number;
  shrunk_rank: number;
  p_value: number;
  q_value: number;
  significant: boolean;
  /** Within-channel (hierarchical) adjusted rate and its 95% credible interval. */
  adjusted_pct: number | null;
  cred_low_pct: number | null;
  cred_high_pct: number | null;
  adjusted_rank: number | null;
  rank_low: number | null;
  rank_high: number | null;
  /** Raw revenue per session (USD). */
  revenue_per_session: number | null;
  /** Small-sample adjusted revenue per session (USD) with its 95% credible interval. */
  revenue_per_session_adjusted: number | null;
  revenue_per_session_cred_low: number | null;
  revenue_per_session_cred_high: number | null;
  /** Rank by the adjusted figure; null when the campaign has too few sessions to rank. */
  revenue_per_session_rank: number | null;
  revenue_rank_low: number | null;
  revenue_rank_high: number | null;
}

export interface CampaignHierarchyChannel {
  channel: string;
  campaigns: number | null;
  adjusted_pct: number;
  cred_low_pct: number | null;
  cred_high_pct: number | null;
}

export interface CampaignHierarchy {
  method: string | null;
  /** Between-campaign SD of the true rate within a channel, in points. */
  tau_pp: number;
  /** True when the fit sits at zero: campaigns of one channel cannot be told apart. */
  tau_at_zero: boolean;
  tau_ci_pp: [number, number] | null;
  channels: CampaignHierarchyChannel[];
  /** Campaigns with fewer sessions get no revenue-per-session rank; null when not computed. */
  revenue_min_sessions: number | null;
}

export interface CampaignFunnel {
  n: number[];
  lo95_pct: number[];
  hi95_pct: number[];
  lo998_pct: number[];
  hi998_pct: number[];
}

export interface CampaignsLensOverlay {
  pooled_rate_pct: number | null;
  prior: { alpha: number; beta: number } | null;
  fdr_q: number | null;
  n_significant: number | null;
  rows: CampaignLensRow[];
  funnel: CampaignFunnel | null;
  hierarchy: CampaignHierarchy | null;
}

export interface AovQuarterRow {
  period: string;
  orders: number | null;
  revenue: number | null;
  mean_order_value: number;
  median_order_value: number | null;
}

export interface AovPromoRow {
  group: string;
  customers: number | null;
  orders: number | null;
  mean_ltv: number;
  mean_net_margin: number | null;
}

export interface AovChartData {
  quarters: AovQuarterRow[];
  promo: AovPromoRow[];
}

export interface AovDistribution {
  period: string;
  skew: number | null;
  mean_excl_top1pct: number | null;
  values: number[];
}

export interface AovLensOverlay {
  distributions: AovDistribution[];
  wholesale_values: number[];
  promo_adjusted: Coef | null;
}

/* -------------------------------------------------------------------------- */
/* Defensive narrowing helpers                                                */
/* -------------------------------------------------------------------------- */

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function asFiniteNumber(value: unknown): number | null {
  return typeof value === 'number' && Number.isFinite(value) ? value : null;
}

function asString(value: unknown): string | null {
  return typeof value === 'string' ? value : null;
}

function asNumberPair(value: unknown): [number, number] | null {
  if (!Array.isArray(value) || value.length < 2) return null;
  const lo = asFiniteNumber(value[0]);
  const hi = asFiniteNumber(value[1]);
  if (lo === null || hi === null) return null;
  return [lo, hi];
}

function asNumberArray(value: unknown): number[] {
  if (!Array.isArray(value)) return [];
  const out: number[] = [];
  for (const item of value) {
    const n = asFiniteNumber(item);
    if (n !== null) out.push(n);
  }
  return out;
}

/* -------------------------------------------------------------------------- */
/* Parsers (require only plotted fields; non-plotted hover fields nullable)   */
/* -------------------------------------------------------------------------- */

function parseTrendPoints(rawPoints: unknown): TrendPoint[] {
  if (!Array.isArray(rawPoints)) return [];
  const points: TrendPoint[] = [];
  for (const item of rawPoints) {
    if (!isRecord(item)) continue;
    const period = asString(item.period);
    const conversion_pct = asFiniteNumber(item.conversion_pct);
    const sessions = asFiniteNumber(item.sessions) ?? 0;
    if (period !== null && conversion_pct !== null) {
      points.push({
        period,
        sessions,
        orders: asFiniteNumber(item.orders),
        conversion_pct,
        revenue: asFiniteNumber(item.revenue),
        aov: asFiniteNumber(item.aov),
        net_margin: asFiniteNumber(item.net_margin),
      });
    }
  }
  return points;
}

export function parseTrendData(raw: unknown): TrendChartData {
  if (!isRecord(raw)) return { points: [], small_multiples: [] };
  const granularity = asString(raw.granularity) ?? undefined;
  const points = parseTrendPoints(raw.points);
  const small_multiples: TrendSmallMultiple[] = [];
  if (Array.isArray(raw.small_multiples)) {
    for (const item of raw.small_multiples) {
      if (!isRecord(item)) continue;
      const group = asString(item.group);
      if (group !== null) {
        small_multiples.push({
          group,
          points: parseTrendPoints(item.points),
        });
      }
    }
  }
  return { granularity, points, small_multiples };
}

export function parseTrendOverlay(raw: unknown): TrendLensOverlay | null {
  if (!isRecord(raw)) return null;

  const conversion_ci: TrendConversionCi[] = [];
  if (Array.isArray(raw.conversion_ci)) {
    for (const item of raw.conversion_ci) {
      if (!isRecord(item)) continue;
      const period = asString(item.period);
      const ci_low = asFiniteNumber(item.ci_low);
      const ci_high = asFiniteNumber(item.ci_high);
      if (period !== null && ci_low !== null && ci_high !== null) {
        conversion_ci.push({ period, ci_low, ci_high });
      }
    }
  }

  const changepoints: TrendChangepoint[] = [];
  if (Array.isArray(raw.changepoints)) {
    for (const item of raw.changepoints) {
      if (!isRecord(item)) continue;
      const metric = asString(item.metric);
      const date = asString(item.date);
      const magnitude = asFiniteNumber(item.magnitude);
      const p_value = asFiniteNumber(item.p_value);
      const device = asString(item.device);
      const kind =
        item.kind === 'related_event' || item.kind === 'changepoint'
          ? item.kind
          : null;
      if (
        metric !== null &&
        date !== null &&
        magnitude !== null &&
        p_value !== null
      ) {
        changepoints.push({
          metric,
          device,
          date,
          magnitude,
          p_value,
          kind,
          label: asString(item.label),
        });
      }
    }
  }

  const expected_range: TrendExpectedRangePoint[] = [];
  if (Array.isArray(raw.expected_range)) {
    for (const item of raw.expected_range) {
      if (!isRecord(item)) continue;
      const period = asString(item.period);
      const metric = asString(item.metric);
      const low = asFiniteNumber(item.low);
      const high = asFiniteNumber(item.high);
      if (period !== null && metric !== null && low !== null && high !== null) {
        expected_range.push({ period, metric, low, high });
      }
    }
  }

  let expected_range_meta: TrendExpectedRangeMeta | null = null;
  if (isRecord(raw.expected_range_meta)) {
    const meta = raw.expected_range_meta;
    const metric = asString(meta.metric);
    const max_window = asFiniteNumber(meta.max_window);
    const min_window = asFiniteNumber(meta.min_window);
    const ci_level = asFiniteNumber(meta.ci_level);
    const window_counts: Record<string, number> = {};
    if (isRecord(meta.window_counts)) {
      for (const [k, v] of Object.entries(meta.window_counts)) {
        const n = asFiniteNumber(v);
        if (n !== null) window_counts[k] = n;
      }
    }
    const t_critical: Record<string, number> = {};
    if (isRecord(meta.t_critical)) {
      for (const [k, v] of Object.entries(meta.t_critical)) {
        const n = asFiniteNumber(v);
        if (n !== null) t_critical[k] = n;
      }
    }
    if (metric !== null && max_window !== null && min_window !== null && ci_level !== null) {
      expected_range_meta = {
        metric,
        max_window,
        min_window,
        ci_level,
        calendar_normalized: meta.calendar_normalized === true,
        window_counts,
        t_critical,
      };
    }
  }

  if (
    conversion_ci.length === 0 &&
    changepoints.length === 0 &&
    expected_range.length === 0
  ) {
    return null;
  }
  return { conversion_ci, changepoints, expected_range, expected_range_meta };
}

function parseChannelQuarter(raw: unknown): ChannelQuarter | null {
  if (!isRecord(raw)) return null;
  const conversion_pct = asFiniteNumber(raw.conversion_pct);
  if (conversion_pct === null) {
    return null;
  }
  return {
    sessions: asFiniteNumber(raw.sessions),
    orders: asFiniteNumber(raw.orders),
    conversion_pct,
    spend: asFiniteNumber(raw.spend),
  };
}

export function parseChannelData(raw: unknown): ChannelChartData {
  if (!isRecord(raw)) return { periods: [], rows: [], overall: null };

  const periods = Array.isArray(raw.periods)
    ? raw.periods.filter((p): p is string => typeof p === 'string')
    : [];

  const rows: ChannelRow[] = [];
  if (Array.isArray(raw.rows)) {
    for (const item of raw.rows) {
      if (!isRecord(item)) continue;
      const channel = asString(item.channel);
      const q2 = parseChannelQuarter(item.q2);
      const q3 = parseChannelQuarter(item.q3);
      if (channel !== null && q2 && q3) {
        rows.push({ channel, q2, q3 });
      }
    }
  }

  let overall: ChannelChartData['overall'] = null;
  if (isRecord(raw.overall)) {
    const q2 = parseChannelQuarter(raw.overall.q2);
    const q3 = parseChannelQuarter(raw.overall.q3);
    if (q2 && q3) overall = { q2, q3 };
  }

  return { periods, rows, overall };
}

export function parseChannelOverlay(raw: unknown): ChannelLensOverlay | null {
  if (!isRecord(raw)) return null;

  const simpson_detected = raw.simpson_detected === true;

  let kitagawa: KitagawaBreakdown | null = null;
  if (isRecord(raw.kitagawa)) {
    const total_change_pp = asFiniteNumber(raw.kitagawa.total_change_pp);
    const rate_effect_pp = asFiniteNumber(raw.kitagawa.rate_effect_pp);
    const mix_effect_pp = asFiniteNumber(raw.kitagawa.mix_effect_pp);
    if (
      total_change_pp !== null &&
      rate_effect_pp !== null &&
      mix_effect_pp !== null
    ) {
      kitagawa = {
        total_change_pp,
        rate_effect_pp,
        mix_effect_pp,
        total_change_ci_pp: asNumberPair(raw.kitagawa.total_change_ci_pp),
        rate_effect_ci_pp: asNumberPair(raw.kitagawa.rate_effect_ci_pp),
        mix_effect_ci_pp: asNumberPair(raw.kitagawa.mix_effect_ci_pp),
        q2_rate_pct: asFiniteNumber(raw.kitagawa.q2_rate_pct),
        q3_rate_pct: asFiniteNumber(raw.kitagawa.q3_rate_pct),
      };
    }
  }

  const channels: ChannelLensRow[] = [];
  if (Array.isArray(raw.channels)) {
    for (const item of raw.channels) {
      if (!isRecord(item)) continue;
      const channel = asString(item.channel);
      if (channel !== null) {
        channels.push({
          channel,
          q2_share_pct: asFiniteNumber(item.q2_share_pct),
          q3_share_pct: asFiniteNumber(item.q3_share_pct),
          q2_ci_pct: asNumberPair(item.q2_ci_pct),
          q3_ci_pct: asNumberPair(item.q3_ci_pct),
          rate_effect_pp: asFiniteNumber(item.rate_effect_pp),
          mix_effect_pp: asFiniteNumber(item.mix_effect_pp),
          change_pp: asFiniteNumber(item.change_pp),
          change_ci_pp: asNumberPair(item.change_ci_pp),
        });
      }
    }
  }

  if (!simpson_detected && !kitagawa && channels.length === 0) return null;
  return {
    simpson_detected,
    kitagawa,
    channels,
    channels_up: asFiniteNumber(raw.channels_up),
    channels_down: asFiniteNumber(raw.channels_down),
    sign_test_p: asFiniteNumber(raw.sign_test_p),
    cmh_p: asFiniteNumber(raw.cmh_p),
    resamples: asFiniteNumber(raw.resamples),
  };
}

export function parseCampaignsData(raw: unknown): CampaignsChartData {
  if (!isRecord(raw) || !Array.isArray(raw.rows)) return { rows: [] };
  const rows: CampaignRow[] = [];

  for (const item of raw.rows) {
    if (!isRecord(item)) continue;
    const campaign_id = asFiniteNumber(item.campaign_id);
    const campaign_name = asString(item.campaign_name);
    const sessions = asFiniteNumber(item.sessions);
    const conversion_pct = asFiniteNumber(item.conversion_pct);
    if (
      campaign_id !== null &&
      campaign_name !== null &&
      sessions !== null &&
      (conversion_pct !== null || sessions === 0)
    ) {
      rows.push({
        campaign_id,
        campaign_name,
        channel: asString(item.channel) ?? '',
        start_date: asString(item.start_date) ?? '',
        end_date: asString(item.end_date) ?? '',
        sessions,
        orders: asFiniteNumber(item.orders),
        conversion_pct,
        spend: asFiniteNumber(item.spend),
        revenue: asFiniteNumber(item.revenue),
        roi: asFiniteNumber(item.roi),
      });
    }
  }

  return { rows };
}

export function parseCampaignsOverlay(
  raw: unknown,
): CampaignsLensOverlay | null {
  if (!isRecord(raw)) return null;

  const pooled_rate_pct = asFiniteNumber(raw.pooled_rate_pct);
  const fdr_q = asFiniteNumber(raw.fdr_q);
  const n_significant = asFiniteNumber(raw.n_significant);

  let prior: CampaignsLensOverlay['prior'] = null;
  if (isRecord(raw.prior)) {
    const alpha = asFiniteNumber(raw.prior.alpha);
    const beta = asFiniteNumber(raw.prior.beta);
    if (alpha !== null && beta !== null) prior = { alpha, beta };
  }

  const rows: CampaignLensRow[] = [];
  if (Array.isArray(raw.rows)) {
    for (const item of raw.rows) {
      if (!isRecord(item)) continue;
      const campaign_id = asFiniteNumber(item.campaign_id);
      const ci_low = asFiniteNumber(item.ci_low);
      const ci_high = asFiniteNumber(item.ci_high);
      const shrunk_pct = asFiniteNumber(item.shrunk_pct);
      const raw_rank = asFiniteNumber(item.raw_rank);
      const shrunk_rank = asFiniteNumber(item.shrunk_rank);
      const p_value = asFiniteNumber(item.p_value);
      const q_value = asFiniteNumber(item.q_value);
      const significant = item.significant === true;
      if (
        campaign_id !== null &&
        ci_low !== null &&
        ci_high !== null &&
        shrunk_pct !== null &&
        raw_rank !== null &&
        shrunk_rank !== null &&
        p_value !== null &&
        q_value !== null
      ) {
        rows.push({
          campaign_id,
          ci_low,
          ci_high,
          shrunk_pct,
          raw_rank,
          shrunk_rank,
          p_value,
          q_value,
          significant,
          adjusted_pct: asFiniteNumber(item.adjusted_pct),
          cred_low_pct: asFiniteNumber(item.cred_low_pct),
          cred_high_pct: asFiniteNumber(item.cred_high_pct),
          adjusted_rank: asFiniteNumber(item.adjusted_rank),
          rank_low: asFiniteNumber(item.rank_low),
          rank_high: asFiniteNumber(item.rank_high),
          revenue_per_session: asFiniteNumber(item.revenue_per_session),
          revenue_per_session_adjusted: asFiniteNumber(item.revenue_per_session_adjusted),
          revenue_per_session_cred_low: asFiniteNumber(item.revenue_per_session_cred_low),
          revenue_per_session_cred_high: asFiniteNumber(item.revenue_per_session_cred_high),
          revenue_per_session_rank: asFiniteNumber(item.revenue_per_session_rank),
          revenue_rank_low: asFiniteNumber(item.revenue_rank_low),
          revenue_rank_high: asFiniteNumber(item.revenue_rank_high),
        });
      }
    }
  }

  let funnel: CampaignFunnel | null = null;
  if (isRecord(raw.funnel)) {
    const n = asNumberArray(raw.funnel.n);
    const lo95_pct = asNumberArray(raw.funnel.lo95_pct);
    const hi95_pct = asNumberArray(raw.funnel.hi95_pct);
    const lo998_pct = asNumberArray(raw.funnel.lo998_pct);
    const hi998_pct = asNumberArray(raw.funnel.hi998_pct);
    const len = Math.min(
      n.length,
      lo95_pct.length,
      hi95_pct.length,
      lo998_pct.length,
      hi998_pct.length,
    );
    if (len >= 2) {
      // Sort funnel curves ascending by sample size n so fill polygons never self-intersect.
      const sorted = Array.from({ length: len }, (_, i) => ({
        n: n[i],
        lo95: lo95_pct[i],
        hi95: hi95_pct[i],
        lo998: lo998_pct[i],
        hi998: hi998_pct[i],
      })).sort((a, b) => a.n - b.n);

      funnel = {
        n: sorted.map((p) => p.n),
        lo95_pct: sorted.map((p) => p.lo95),
        hi95_pct: sorted.map((p) => p.hi95),
        lo998_pct: sorted.map((p) => p.lo998),
        hi998_pct: sorted.map((p) => p.hi998),
      };
    }
  }

  if (rows.length === 0 && !funnel && pooled_rate_pct === null) return null;
  return {
    pooled_rate_pct,
    prior,
    fdr_q,
    n_significant,
    rows,
    funnel,
    hierarchy: parseCampaignHierarchy(raw.hierarchy),
  };
}

function parseCampaignHierarchy(raw: unknown): CampaignHierarchy | null {
  if (!isRecord(raw)) return null;
  const tau_pp = asFiniteNumber(raw.tau_pp);
  if (tau_pp === null) return null;
  const channels: CampaignHierarchyChannel[] = [];
  if (Array.isArray(raw.channels)) {
    for (const item of raw.channels) {
      if (!isRecord(item)) continue;
      const channel = asString(item.channel);
      const adjusted_pct = asFiniteNumber(item.adjusted_pct);
      if (channel !== null && adjusted_pct !== null) {
        channels.push({
          channel,
          campaigns: asFiniteNumber(item.campaigns),
          adjusted_pct,
          cred_low_pct: asFiniteNumber(item.cred_low_pct),
          cred_high_pct: asFiniteNumber(item.cred_high_pct),
        });
      }
    }
  }
  return {
    method: asString(raw.method),
    tau_pp,
    tau_at_zero: raw.tau_at_zero === true,
    tau_ci_pp: asNumberPair(raw.tau_ci_pp),
    channels,
    revenue_min_sessions: isRecord(raw.revenue_per_session)
      ? asFiniteNumber(raw.revenue_per_session.min_sessions)
      : null,
  };
}

export function parseAovData(raw: unknown): AovChartData {
  if (!isRecord(raw)) return { quarters: [], promo: [] };

  const quarters: AovQuarterRow[] = [];
  if (Array.isArray(raw.quarters)) {
    for (const item of raw.quarters) {
      if (!isRecord(item)) continue;
      const period = asString(item.period);
      const mean_order_value = asFiniteNumber(item.mean_order_value);
      if (period !== null && mean_order_value !== null) {
        quarters.push({
          period,
          orders: asFiniteNumber(item.orders),
          revenue: asFiniteNumber(item.revenue),
          mean_order_value,
          median_order_value: asFiniteNumber(item.median_order_value),
        });
      }
    }
  }

  const promo: AovPromoRow[] = [];
  if (Array.isArray(raw.promo)) {
    for (const item of raw.promo) {
      if (!isRecord(item)) continue;
      const group = asString(item.group);
      const mean_ltv = asFiniteNumber(item.mean_ltv);
      if (group !== null && mean_ltv !== null) {
        promo.push({
          group,
          customers: asFiniteNumber(item.customers),
          orders: asFiniteNumber(item.orders),
          mean_ltv,
          mean_net_margin: asFiniteNumber(item.mean_net_margin),
        });
      }
    }
  }

  return { quarters, promo };
}

export function parseAovOverlay(raw: unknown): AovLensOverlay | null {
  if (!isRecord(raw)) return null;

  const distributions: AovDistribution[] = [];
  if (Array.isArray(raw.distributions)) {
    for (const item of raw.distributions) {
      if (!isRecord(item)) continue;
      const period = asString(item.period);
      const values = asNumberArray(item.values);
      if (period !== null && values.length > 0) {
        distributions.push({
          period,
          skew: asFiniteNumber(item.skew),
          mean_excl_top1pct: asFiniteNumber(item.mean_excl_top1pct),
          values,
        });
      }
    }
  }

  const wholesale_values = asNumberArray(raw.wholesale_values);

  let promo_adjusted: Coef | null = null;
  if (isRecord(raw.promo_adjusted)) {
    const term = asString(raw.promo_adjusted.term);
    const estimate = asFiniteNumber(raw.promo_adjusted.estimate);
    const ci_low = asFiniteNumber(raw.promo_adjusted.ci_low);
    const ci_high = asFiniteNumber(raw.promo_adjusted.ci_high);
    const p_value = asFiniteNumber(raw.promo_adjusted.p_value);
    if (
      term !== null &&
      estimate !== null &&
      ci_low !== null &&
      ci_high !== null &&
      p_value !== null
    ) {
      promo_adjusted = { term, estimate, ci_low, ci_high, p_value };
    }
  }

  if (
    distributions.length === 0 &&
    wholesale_values.length === 0 &&
    !promo_adjusted
  ) {
    return null;
  }

  return { distributions, wholesale_values, promo_adjusted };
}

/* -------------------------------------------------------------------------- */
/* Shared statistical & formatting utilities                                  */
/* -------------------------------------------------------------------------- */

export function arrayMax(values: readonly number[], fallback = 0): number {
  let max = -Infinity;
  for (let i = 0; i < values.length; i += 1) {
    const v = values[i];
    if (Number.isFinite(v) && v > max) max = v;
  }
  return max === -Infinity ? fallback : max;
}

export function arrayMin(values: readonly number[], fallback = 0): number {
  let min = Infinity;
  for (let i = 0; i < values.length; i += 1) {
    const v = values[i];
    if (Number.isFinite(v) && v < min) min = v;
  }
  return min === Infinity ? fallback : min;
}

/**
 * Exact 95% Wilson score interval in percent (0–100) for a binomial proportion.
 */
export function wilsonCiPct(
  orders: number | null,
  sessions: number | null,
): [number, number] | null {
  if (
    orders === null ||
    sessions === null ||
    !Number.isFinite(orders) ||
    !Number.isFinite(sessions) ||
    sessions <= 0
  ) {
    return null;
  }
  const p = Math.min(1, Math.max(0, orders / sessions));
  const z = 1.959963984540054;
  const z2 = z * z;
  const denom = 1 + z2 / sessions;
  const center = (p + z2 / (2 * sessions)) / denom;
  const half =
    (z * Math.sqrt((p * (1 - p)) / sessions + z2 / (4 * sessions * sessions))) /
    denom;
  return [
    Math.max(0, (center - half) * 100),
    Math.min(100, (center + half) * 100),
  ];
}

/**
 * Linear-interpolated quantile on an already-sorted ascending array.
 */
export function quantileSorted(sorted: number[], q: number): number {
  if (sorted.length === 0) return 0;
  if (sorted.length === 1) return sorted[0];
  const clamped = Math.min(1, Math.max(0, q));
  const idx = clamped * (sorted.length - 1);
  const lo = Math.floor(idx);
  const hi = Math.ceil(idx);
  return sorted[lo] + (idx - lo) * (sorted[hi] - sorted[lo]);
}

/**
 * Fisher moment skewness (m3 / m2^(3/2)), matching scipy.stats.skew(values, bias=True).
 */
export function computeSampleSkewness(values: readonly number[]): number | null {
  const n = values.length;
  if (n < 3) return null;
  let mean = 0;
  for (let i = 0; i < n; i += 1) mean += values[i];
  mean /= n;

  let m2 = 0;
  let m3 = 0;
  for (let i = 0; i < n; i += 1) {
    const d = values[i] - mean;
    const d2 = d * d;
    m2 += d2;
    m3 += d2 * d;
  }
  m2 /= n;
  m3 /= n;
  if (m2 <= 0) return 0;
  return m3 / Math.pow(m2, 1.5);
}

export interface ComputedDistribution {
  values: number[];
  mean: number;
  median: number;
  skew: number | null;
  count: number;
  excludedCount: number;
  p99: number;
}

/**
 * Client-side summary & top-1% outlier exclusion from raw order value samples.
 * Matches numpy.quantile(..., 0.99) filtering (`v <= p99`), with safe fallback.
 */
export function computeDistributionStats(
  rawValues: number[],
  excludeTop1Pct: boolean,
): ComputedDistribution {
  if (rawValues.length === 0) {
    return {
      values: [],
      mean: 0,
      median: 0,
      skew: null,
      count: 0,
      excludedCount: 0,
      p99: 0,
    };
  }
  const sorted = [...rawValues].sort((a, b) => a - b);
  const p99 = quantileSorted(sorted, 0.99);

  let active = sorted;
  if (excludeTop1Pct && sorted.length > 1) {
    const trimmed = sorted.filter((v) => v <= p99);
    if (trimmed.length > 0) {
      active = trimmed;
    }
  }

  let sum = 0;
  for (let i = 0; i < active.length; i += 1) sum += active[i];
  const mean = sum / active.length;
  const median = quantileSorted(active, 0.5);
  const skew = computeSampleSkewness(active);

  return {
    values: active,
    mean,
    median,
    skew,
    count: active.length,
    excludedCount: sorted.length - active.length,
    p99,
  };
}

export function formatPValue(pValue: number): string {
  if (!Number.isFinite(pValue)) return 'p = n/a';
  if (pValue < 0.001) return 'p < 0.001';
  // Same rule as the API's prose (interpret.format_p): "p = 0.031", "p = 0.31".
  if (pValue < 0.095) return `p = ${pValue.toFixed(3)}`;
  return `p = ${pValue.toFixed(2)}`;
}

export function formatSignedPp(pp: number, decimals = 2): string {
  const sign = pp > 0 ? '+' : pp < 0 ? '−' : '';
  return `${sign}${Math.abs(pp).toFixed(decimals)} pp`;
}

export function formatSignedPct(pct: number, decimals = 1): string {
  const sign = pct > 0 ? '+' : pct < 0 ? '−' : '';
  return `${sign}${Math.abs(pct).toFixed(decimals)}%`;
}

export function formatSignedUsd(amount: number, decimals = 2): string {
  const sign = amount > 0 ? '+' : amount < 0 ? '−' : '';
  return `${sign}$${Math.abs(amount).toFixed(decimals)}`;
}

/**
 * 3 significant figures with a real minus sign (LANGUAGE.md §3): "−0.710 pp", "+13.9 pp".
 * Trailing zeros stay ("+2.00 pp"); 999.5 and above keep every integer digit, never an exponent.
 */
export function formatSig(value: number, unit = '', signed = true): string {
  if (!Number.isFinite(value)) return 'n/a';
  const abs = Math.abs(value);
  const digits =
    abs >= 999.5
      ? Math.round(abs).toLocaleString('en-US')
      : abs < 1e-6
        ? '0'
        : abs.toPrecision(3);
  const neg = value < 0 && digits !== '0';
  const sign = signed ? (neg ? '−' : value > 0 && digits !== '0' ? '+' : '') : neg ? '−' : '';
  if (!unit) return `${sign}${digits}`;
  return unit === '%' ? `${sign}${digits}%` : `${sign}${digits} ${unit}`;
}

/** "[−1.15, +0.360] pp" style interval in 3 significant figures. */
export function formatSigInterval(ci: [number, number], unit = 'pp'): string {
  return `[${formatSig(ci[0])}, ${formatSig(ci[1])}]${unit ? ` ${unit}` : ''}`;
}
