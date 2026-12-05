/** Which comparisons the per-channel view can show. */
import type { Filters } from './types';

export interface QuarterWindow {
  /** The two quarters, oldest first, as the API names them (`2026-Q2`). */
  labels: [string, string];
  from: string;
  to: string;
}

function quarterNumber(label: string): number | null {
  const match = /^(\d{4})-Q([1-4])$/.exec(label);
  return match ? Number(match[1]) * 4 + Number(match[2]) - 1 : null;
}

function firstDay(quarter: number): string {
  const month = String((quarter % 4) * 3 + 1).padStart(2, '0');
  return `${Math.floor(quarter / 4)}-${month}-01`;
}

function lastDay(quarter: number): string {
  const end = (quarter % 4) * 3 + 3;
  const day = end === 3 || end === 12 ? 31 : 30;
  return `${Math.floor(quarter / 4)}-${String(end).padStart(2, '0')}-${day}`;
}

/**
 * The date window of two consecutive quarters the cohort covers whole, or null.
 * Narrowing the cohort to the window must not take in days its filters left out.
 */
export function quarterWindow(
  groups: readonly string[] | null | undefined,
  filters: Filters,
): QuarterWindow | null {
  if (!groups || groups.length !== 2) return null;
  const numbers = groups.map(quarterNumber);
  if (numbers.some((n) => n === null)) return null;
  const [earlier, later] = (numbers as number[]).sort((a, b) => a - b);
  if (later - earlier !== 1) return null;
  const from = firstDay(earlier);
  const to = lastDay(later);
  if (filters.date_from && filters.date_from > from) return null;
  if (filters.date_to && filters.date_to < to) return null;
  const label = (n: number) => `${Math.floor(n / 4)}-Q${(n % 4) + 1}`;
  return { labels: [label(earlier), label(later)], from, to };
}
