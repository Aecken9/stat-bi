/**
 * Shape of `validation-results.json`, written by `python -m app.validation.run --full`
 * (documented in docs/validation/README.md). Rates are proportions in 0..1.
 */
export type ValidationMetric = 'fpr' | 'coverage' | 'power' | 'fdr' | 'detection';

/** `guarantee`: the method must land inside its band. `contrast`: a deliberately naive variant
 *  that is expected to miss, shown so a reader can see what the safeguard buys. */
export type ValidationRole = 'guarantee' | 'contrast';

/** `borderline`: passes only thanks to the simulation-error allowance. */
export type ValidationVerdict = 'pass' | 'borderline' | 'fail';

export interface ValidationCheck {
  id: string;
  module: string;
  method: string;
  scenario: string;
  metric: ValidationMetric;
  estimate: number;
  mc_se: number;
  target_lo: number;
  target_hi: number;
  pass: boolean;
  verdict: ValidationVerdict;
  n_reps: number;
  seed: number;
  git_sha: string;
  run_date: string;
  role: ValidationRole;
  tolerance_z: number;
  note?: string;
  /** Checks that share a `curve` form one power curve, ordered by `effect`. */
  curve?: string;
  effect?: number;
  effect_unit?: string;
  detail?: Record<string, number>;
}

export interface ValidationResults {
  schema_version: number;
  mode: 'fast' | 'full';
  run_date: string;
  git_sha: string;
  base_seed: number;
  seed_scheme: string;
  tolerance_z: number;
  replicates: Record<string, number>;
  bands: Record<string, [number, number]>;
  runtime_seconds: number;
  summary: {
    checks: number;
    guarantees: number;
    guarantees_passed: number;
    guarantees_borderline: number;
    contrasts: number;
    contrasts_passed: number;
  };
  checks: ValidationCheck[];
}
