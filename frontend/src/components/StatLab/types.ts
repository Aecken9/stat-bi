import type { components } from '../../api/types';

export type Filters = components['schemas']['Filters'];
export type FilterOptionsResponse = components['schemas']['FilterOptionsResponse'];
export type StatLabOptionsResponse = components['schemas']['StatLabOptionsResponse'];
export type DatasetOverviewResponse = components['schemas']['DatasetOverviewResponse'];
export type SqlTraceEntry = components['schemas']['SqlTraceEntry'];
export type Interpretation = components['schemas']['Interpretation'];
export type StatLabPreset = components['schemas']['StatLabPreset'];
export type StatLabModuleId = StatLabPreset['module'];

export type HypothesisRequest = components['schemas']['HypothesisRequest'];
export type HypothesisResponse = components['schemas']['HypothesisResponse'];
export type Verdict = components['schemas']['Verdict'];
export type PowerAtTarget = components['schemas']['PowerAtTarget'];
export type DollarImpact = components['schemas']['DollarImpact'];
export type StudyDesign = NonNullable<HypothesisResponse['design']>;
export type ContinuousMethod = NonNullable<HypothesisResponse['continuous_method']>;
export type EvidenceLevel = NonNullable<Interpretation['evidence_level']>;
export type RegressionRequest = components['schemas']['RegressionRequest'];
export type RegressionResponse = components['schemas']['RegressionResponse'];
export type Coef = components['schemas']['Coef'];
export type Vif = components['schemas']['Vif'];
export type TimeseriesRequest = components['schemas']['TimeseriesRequest'];
export type TimeseriesResponse = components['schemas']['TimeseriesResponse'];
export type DistributionRequest = components['schemas']['DistributionRequest'];
export type DistributionResponse = components['schemas']['DistributionResponse'];
export type Segment = NonNullable<DistributionRequest['segment']>;
export type TailSensitivityPoint = components['schemas']['TailSensitivityPoint'];
export type LorenzPoint = components['schemas']['LorenzPoint'];
export type QqPoint = components['schemas']['QqPoint'];
export type EventImpactRequest = components['schemas']['EventImpactRequest'];
export type EventImpactResponse = components['schemas']['EventImpactResponse'];
export type EventImpactOptions = components['schemas']['EventImpactOptions'];
export type EventStudyPoint = components['schemas']['EventStudyPoint'];
export type ParallelTrendPoint = components['schemas']['ParallelTrendPoint'];

export interface ModuleErrorState {
  code: string;
  message: string;
  /** Advice that fits the module that failed; replaces the generic hint for the code. */
  hint?: string;
}

export const ALPHA_OPTIONS: readonly { value: number; label: string }[] = [
  { value: 0.01, label: '0.01 (99% CI)' },
  { value: 0.05, label: '0.05 (95% CI)' },
  { value: 0.1, label: '0.10 (90% CI)' },
];

/* -------------------------------------------------------------------------- */
/* Narrowed local types for open API.md v1 shapes (Pin 4 + fixtures)          */
/* -------------------------------------------------------------------------- */

export interface HistogramPayload {
  bin_edges: number[];
  counts: number[];
}

export interface KdePayload {
  x: number[];
  density: number[];
}

export interface QqPayload {
  theoretical: number[];
  sample: number[];
}

export interface FunnelEnvelope {
  n: number[];
  lo95_pct: number[];
  hi95_pct: number[];
  lo998_pct: number[];
  hi998_pct: number[];
}

export interface BinaryGroupSummary {
  name: string;
  n: number;
  successes: number;
  rate_pct: number;
  ci_low: number | null;
  ci_high: number | null;
}

export interface BinaryHypothesisResult {
  test: 'two_proportion_z' | 'two_proportion_t_clustered';
  reason: string;
  groups: BinaryGroupSummary[];
  diff_pp: number | null;
  relative_lift_pct: number | null;
  ci_low: number | null;
  ci_high: number | null;
  z: number | null;
  p_value: number | null;
  alpha: number;
  significant: boolean;
  cohens_h: number | null;
  power?: number | null;
  mde_pp: number | null;
}

export interface ContinuousGroupSummary {
  name: string;
  n: number;
  mean: number | null;
  median: number | null;
  sd: number | null;
  ci_low: number | null;
  ci_high: number | null;
}

export interface ContinuousHypothesisResult {
  test: 'welch_t' | 'quantile_diff' | 'mann_whitney_u';
  reason: string;
  estimand?: string | null;
  groups: ContinuousGroupSummary[];
  diff: number | null;
  relative_lift_pct: number | null;
  ci_low: number | null;
  ci_high: number | null;
  t?: number | null;
  u?: number | null;
  df?: number | null;
  p_value: number | null;
  alpha: number;
  significant: boolean;
  cohens_d?: number | null;
  rank_biserial?: number | null;
  prob_superiority?: number | null;
  power?: number | null;
  mde: number | null;
  mde_units?: string | null;
}

export interface MultiGroupRow {
  name: string;
  n: number;
  successes: number;
  rate_pct: number;
  ci_low: number | null;
  ci_high: number | null;
  shrunk_pct: number | null;
  p_value: number | null;
  q_value: number | null;
  significant: boolean;
}

export interface MultiGroupHypothesisResult {
  test: 'bh_fdr_vs_pooled';
  reason: string;
  pooled_rate_pct: number;
  alpha: number;
  n_significant: number;
  groups: MultiGroupRow[];
}

export type NarrowedHypothesisResult =
  | BinaryHypothesisResult
  | ContinuousHypothesisResult
  | MultiGroupHypothesisResult;

export interface HypothesisChartsPayload {
  group_rates?: BinaryGroupSummary[];
  group_summaries?: ContinuousGroupSummary[];
  bootstrap_diff_pp?: HistogramPayload;
  bootstrap_diff?: HistogramPayload;
  funnel?: FunnelEnvelope;
}

export interface RegressionChartsPayload {
  promo_share_pct_by_tier?: Record<string, number>;
  residuals?: {
    fitted: number[];
    resid: number[];
  };
}

export function narrowHypothesisResult(
  raw: Record<string, unknown>,
): NarrowedHypothesisResult | null {
  const test = raw.test;
  if (
    test === 'two_proportion_z' ||
    test === 'two_proportion_t_clustered' ||
    test === 'welch_t' ||
    test === 'quantile_diff' ||
    test === 'mann_whitney_u' ||
    test === 'bh_fdr_vs_pooled'
  ) {
    return raw as unknown as NarrowedHypothesisResult;
  }
  return null;
}
