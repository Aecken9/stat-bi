/**
 * Number formatting shared by the KPI strip and the revenue bridge card (L-KPI).
 * Cards use 3 significant figures; Statistical Details use full precision
 * (frontend/src/explain/LANGUAGE.md §3). Minus signs are U+2212.
 */
import type { components } from '../api/types';

export type Verdict = components['schemas']['Verdict'];
export type VerdictUnit = Verdict['unit'];

const MINUS = '−';

/** Round to `digits` significant figures, as a plain string (no exponent). */
export function sig(value: number, digits = 3): string {
  if (!Number.isFinite(value)) return 'n/a';
  if (value === 0) return '0';
  // Round first: 9.996 rounds to 10, whose magnitude (not 9.996's) sets the decimals ("10.0").
  const rounded = Number(value.toPrecision(digits));
  const magnitude = Math.floor(Math.log10(Math.abs(rounded)));
  const decimals = Math.max(0, digits - 1 - magnitude);
  return rounded.toFixed(Math.min(decimals, 20));
}

function withSign(text: string, value: number, signed: boolean): string {
  const bare = text.replace('-', '');
  if (value < 0 && Number(bare) !== 0) return `${MINUS}${bare}`;
  if (signed && value > 0 && Number(bare) !== 0) return `+${bare}`;
  return bare;
}

/** "+0.202%" / "−7.55%" (3 significant figures). */
export function fmtPct(value: number, signed = true): string {
  return `${withSign(sig(value), value, signed)}%`;
}

/** "−0.710 pp". */
export function fmtPp(value: number, signed = true): string {
  return `${withSign(sig(value), value, signed)} pp`;
}

/** "$66.3k", "$121", "−$2.30k". */
export function fmtUsd(value: number, signed = false): string {
  const abs = Math.abs(value);
  // Pick the suffix from the rounded value, so $999.6 reads "$1.00k", not "$1000".
  const shown = Number(abs.toPrecision(3));
  let body: string;
  if (shown >= 1e6) body = `${sig(abs / 1e6)}M`;
  else if (shown >= 1e3) body = `${sig(abs / 1e3)}k`;
  else body = sig(abs);
  if (value < 0 && Number(sig(abs)) !== 0) return `${MINUS}$${body}`;
  if (signed && value > 0) return `+$${body}`;
  return `$${body}`;
}

/** "4.48k" sessions, "149" sessions per day. */
export function fmtCount(value: number): string {
  const abs = Math.abs(value);
  const body = abs >= 1e6 ? `${sig(abs / 1e6)}M` : abs >= 1e4 ? `${sig(abs / 1e3)}k` : sig(abs);
  return value < 0 ? `${MINUS}${body}` : body;
}

/** A verdict quantity in its own unit, 3 significant figures. */
export function fmtVerdictValue(value: number, unit: VerdictUnit, signed = true): string {
  switch (unit) {
    case 'pp':
      return fmtPp(value, signed);
    case 'pct':
      return fmtPct(value, signed);
    case 'usd':
      return fmtUsd(value, signed);
    default:
      return withSign(sig(value), value, signed);
  }
}

/** Full precision for Statistical Details: 4 decimals, scientific below 1e-4. */
export function fmtFull(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return 'n/a';
  if (value !== 0 && Math.abs(value) < 1e-4) return value.toExponential(2).replace('-', MINUS);
  return withSign(value.toFixed(4), value, false);
}

/** "p = 0.31", "p = 0.004", "p < 0.001". */
export function fmtP(p: number | null | undefined, name = 'p'): string {
  if (p === null || p === undefined || !Number.isFinite(p)) return `${name} = n/a`;
  if (p < 0.001) return `${name} < 0.001`;
  if (p < 0.01) return `${name} = ${p.toFixed(3)}`;
  return `${name} = ${p.toFixed(2)}`;
}

export function verdictDirection(verdict: Verdict): 'up' | 'down' | 'neutral' {
  const estimate = verdict.estimate ?? 0;
  if (verdict.state === 'no_meaningful_change' || verdict.state === 'insufficient_data') {
    return 'neutral';
  }
  return estimate > 0 ? 'up' : estimate < 0 ? 'down' : 'neutral';
}

/** One sentence for the verdict pill's popover: interval, threshold and tests. */
export function verdictDetail(verdict: Verdict, perDay = false): string {
  if (verdict.estimate == null || verdict.ci_low == null || verdict.ci_high == null) {
    return verdict.method;
  }
  const unit = verdict.unit;
  const level = Math.round(verdict.ci_level * 100);
  const suffix = perDay ? ' per day' : '';
  const parts = [
    `Change ${fmtVerdictValue(verdict.estimate, unit)}${suffix}, ${level}% CI ` +
      `[${fmtVerdictValue(verdict.ci_low, unit)}, ${fmtVerdictValue(verdict.ci_high, unit)}]`,
  ];
  if (verdict.threshold != null) {
    parts.push(
      `smallest change worth acting on ±${fmtVerdictValue(verdict.threshold, unit, false)}`,
    );
  }
  parts.push(fmtP(verdict.p_value));
  if (verdict.tost_p != null) parts.push(fmtP(verdict.tost_p, 'TOST p'));
  return parts.join(' · ');
}
