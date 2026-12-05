import { ApiError } from './client';

const UNREACHABLE =
  'Can’t reach the StatLens API. Check that it is running, then retry.';

/** An error as a sentence for the user; a dead API reads as such, not as "Failed to fetch". */
export function describeError(err: unknown): string {
  // fetch rejects with a TypeError when nothing answers; a proxy in front of a
  // stopped API answers 5xx without the contract's error body.
  if (err instanceof TypeError) return UNREACHABLE;
  if (err instanceof ApiError && /^http_5\d\d$/.test(err.code)) return UNREACHABLE;
  if (err instanceof Error) return err.message;
  return 'Unexpected error';
}

/** `the date range needs …` → `The date range needs ….` */
export function asSentence(text: string): string {
  const trimmed = text.trim();
  if (!trimmed) return trimmed;
  const capitalised = trimmed.charAt(0).toUpperCase() + trimmed.slice(1);
  return /[.!?]$/.test(capitalised) ? capitalised : `${capitalised}.`;
}
