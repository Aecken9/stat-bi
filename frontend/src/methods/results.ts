import raw from './validation-results.json';
import type { ValidationResults } from './types';

/** The committed full-run results (copied from docs/validation/results.json by the CLI). */
export const validationResults = raw as unknown as ValidationResults;

export type { ValidationCheck, ValidationMetric, ValidationResults } from './types';
