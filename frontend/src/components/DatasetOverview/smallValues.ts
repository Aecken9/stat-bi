import type { components } from '../../api/types';

type Card =
  | components['schemas']['NumericCard']
  | components['schemas']['CategoricalCard']
  | components['schemas']['DateCard'];

/** The `small_n` check's thresholds (API.md Wave 3 pin 2). */
export const SMALL_N = 30;
export const SMALL_N_MAX_UNIQUE = 50;

/** Whether a categorical card has a listed value too rare to compare. */
export function hasSmallValues(card: Card): boolean {
  return (
    card.role === 'categorical' &&
    card.n_unique <= SMALL_N_MAX_UNIQUE &&
    card.top.some((item) => item.count < SMALL_N)
  );
}
