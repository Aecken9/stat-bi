import { useEffect, useId, useState, type ReactNode } from 'react';
import type { components } from '../../api/types';
import type { TermId } from '../../explain/glossary';
import { EvidenceBadge, Term } from '../explain';

type Blindspot = components['schemas']['Blindspot'];
type StatLabPreset = components['schemas']['StatLabPreset'];

export interface BlindspotPanelProps {
  items: Blindspot[];
  isStatistical: boolean;
  variant?: 'pills' | 'banners';
  onInvestigate?: (preset: StatLabPreset) => void;
  /**
   * Pills only (stats-audit D15): how many findings show as pills; the rest sit behind an
   * "n more findings" toggle. Default: all.
   */
  maxVisible?: number;
  /** Pills only: a pill shown first in the row, e.g. the card's verdict. */
  leading?: ReactNode;
}

const SEVERITY_ORDER: Record<Blindspot['severity'], number> = {
  critical: 0,
  warn: 1,
  info: 2,
};

function EvidenceLevel({ item }: { item: Blindspot }) {
  return item.evidence_level ? <EvidenceBadge level={item.evidence_level} /> : null;
}

function severityMeta(severity: Blindspot['severity']): {
  symbol: string;
  label: string;
  badgeClasses: string;
  panelClasses: string;
} {
  switch (severity) {
    case 'critical':
      return {
        symbol: '●',
        label: 'Critical',
        badgeClasses: 'border-critical/30 bg-critical-subtle text-critical',
        panelClasses: 'border-critical/25 bg-critical-subtle/45',
      };
    case 'warn':
      return {
        symbol: '▲',
        label: 'Warning',
        badgeClasses: 'border-warning/30 bg-warning-subtle text-warning',
        panelClasses: 'border-warning/25 bg-warning-subtle/50',
      };
    case 'info':
    default:
      return {
        symbol: '○',
        label: 'Audit Note',
        badgeClasses: 'border-accent/25 bg-accent-subtle text-accent-ink',
        panelClasses: 'border-accent/20 bg-accent-subtle/40',
      };
  }
}

const EVIDENCE_LABELS: Record<string, string> = {
  p_value: 'p',
  z: 'z',
  delta_pct: 'change',
  rate_effect_pp: 'rate effect',
  mix_effect_pp: 'mix effect',
  paid_social_share_change_pp: 'Paid Social share',
  shifted_channel: 'largest shift',
  shifted_channel_share_change_pp: 'its share',
  campaign: 'campaign',
  n_sessions: 'sessions',
  raw_pct: 'raw rate',
  shrunk_pct: 'adjusted rate',
  shrunk_rank: 'adjusted rank',
  mean_change_pct: 'mean change',
  mean_change_excl_top1pct: 'mean change without top 1%',
  mean_change_excl_wholesale_pct: 'mean change without wholesale',
  median_change_pct: 'median change',
  skew: 'skew',
  wholesale_orders: 'wholesale orders',
  naive_effect_usd: 'raw effect',
  adjusted_effect_usd: 'adjusted effect',
  naive_p_value: 'raw p',
  adjusted_p_value: 'adjusted p',
  date: 'date',
  shift_ms: 'shift',
  shift_pct: 'relative shift',
  device: 'device',
  campaigns_tested: 'campaigns tested',
  significant_after_bh: 'significant after BH',
  min_q_value: 'smallest q',
  channels_up: 'channels up',
  sign_test_p_value: 'sign test p',
  cmh_p_value: 'CMH p',
  z_p_value: 'z-test p',
};

const EVIDENCE_TERMS: Partial<Record<string, TermId>> = {
  p_value: 'p_value',
  naive_p_value: 'p_value',
  adjusted_p_value: 'p_value',
  sign_test_p_value: 'p_value',
  cmh_p_value: 'p_value',
  z_p_value: 'p_value',
  rate_effect_pp: 'kitagawa',
  mix_effect_pp: 'kitagawa',
  shrunk_pct: 'eb_shrinkage',
  shrunk_rank: 'eb_shrinkage',
  mean_change_pct: 'median_vs_mean',
  median_change_pct: 'median_vs_mean',
  skew: 'skewness',
  naive_effect_usd: 'adjusted_association',
  adjusted_effect_usd: 'adjusted_association',
  significant_after_bh: 'bh_fdr',
  min_q_value: 'bh_fdr',
  shift_ms: 'changepoint',
};

function renderEvidenceLabel(key: string) {
  const label = formatEvidenceKey(key);
  const termId = EVIDENCE_TERMS[key];
  return termId ? <Term id={termId}>{label}</Term> : label;
}

function formatEvidenceKey(key: string): string {
  const known = EVIDENCE_LABELS[key];
  if (known) return known;
  return key
    .replace(/_pp$/i, '')
    .replace(/_pct$/i, '')
    .replace(/_usd$/i, '')
    .replace(/_ms$/i, '')
    .replace(/_/g, ' ');
}

function formatEvidenceValue(key: string, value: number | string): string {
  if (typeof value === 'string') return value;
  if (!Number.isFinite(value)) return 'n/a';
  if (/p_value|q_value/i.test(key)) {
    if (value < 0.001) return '< 0.001';
    if (value < 0.095) return value.toFixed(3);
    return value.toFixed(2);
  }
  if (/_pp$/i.test(key)) {
    const sign = value > 0 ? '+' : value < 0 ? '−' : '';
    return `${sign}${Math.abs(value).toFixed(2)} pp`;
  }
  if (/_pct$|_excl_top1pct$/i.test(key)) {
    const sign = /change|delta|lift/i.test(key) && value > 0 ? '+' : '';
    return `${sign}${value.toFixed(1)}%`;
  }
  if (/_usd$/i.test(key)) {
    const sign = value > 0 ? '+' : value < 0 ? '−' : '';
    return `${sign}$${Math.abs(value).toFixed(2)}`;
  }
  if (/_ms$/i.test(key)) {
    const sign = value > 0 ? '+' : value < 0 ? '−' : '';
    return `${sign}${Math.abs(value).toFixed(0)} ms`;
  }
  if (Number.isInteger(value)) return value.toLocaleString();
  return value.toFixed(2);
}

export function BlindspotPanel({
  items,
  isStatistical,
  variant = 'pills',
  onInvestigate,
  maxVisible,
  leading,
}: BlindspotPanelProps) {
  const [expandedId, setExpandedId] = useState<string | null>(null);
  const [showMore, setShowMore] = useState(false);
  const moreId = useId();

  // Reset open badge panel when toggling out of Statistical Lens so no stale drawer lingers.
  useEffect(() => {
    if (!isStatistical) {
      setExpandedId(null);
      setShowMore(false);
    }
  }, [isStatistical]);

  if (!isStatistical || (items.length === 0 && !leading)) {
    return null;
  }

  if (variant === 'banners') {
    return (
      <div className="space-y-2">
        {items.map((bs) => {
          const meta = severityMeta(bs.severity);
          const evidenceEntries = Object.entries(bs.evidence ?? {}).slice(0, 4);
          return (
            <div
              key={bs.id}
              data-blindspot-id={bs.id}
              className={`flex flex-wrap items-center justify-between gap-3 rounded-md border px-3.5 py-2.5 text-xs ${meta.badgeClasses}`}
            >
              <div className="min-w-0 flex-1 space-y-1">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="inline-flex items-center gap-1 rounded-sm bg-surface/90 px-1.5 py-0.5 text-[13px] font-semibold uppercase tracking-wide">
                    <span aria-hidden="true" className="text-[13px]">
                      {meta.symbol}
                    </span>
                    {meta.label}
                  </span>
                  <span className="font-semibold text-ink">{bs.title}</span>
                  <EvidenceLevel item={bs} />
                  {evidenceEntries.length > 0 && (
                    <span className="hidden flex-wrap items-center gap-1 sm:inline-flex">
                      {evidenceEntries.map(([k, v]) => (
                        <span
                          key={k}
                          className="tabular-nums rounded-sm border border-border/80 bg-surface/90 px-1.5 py-0.5 font-mono text-[13px] text-ink-secondary"
                        >
                          {renderEvidenceLabel(k)}: {formatEvidenceValue(k, v)}
                        </span>
                      ))}
                    </span>
                  )}
                </div>
                <p className="text-ink-secondary">{bs.summary}</p>
              </div>
              {onInvestigate && (
                <button
                  type="button"
                  onClick={() => onInvestigate(bs.investigate)}
                  className="shrink-0 rounded-sm border border-accent/30 bg-surface px-2.5 py-1 text-xs font-medium text-accent-ink transition-colors hover:bg-accent-subtle focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                >
                  Investigate in Stat Lab →
                </button>
              )}
            </div>
          );
        })}
      </div>
    );
  }

  const expandedItem = items.find((bs) => bs.id === expandedId) ?? null;
  const ordered = [...items].sort(
    (a, b) => SEVERITY_ORDER[a.severity] - SEVERITY_ORDER[b.severity],
  );
  const shownCount = Math.min(ordered.length, maxVisible ?? ordered.length);
  const hiddenCount = ordered.length - shownCount;

  const renderPill = (bs: Blindspot, hidden: boolean) => {
    const meta = severityMeta(bs.severity);
    const isExpanded = expandedId === bs.id;
    return (
      <button
        hidden={hidden}
        key={bs.id}
        type="button"
        data-blindspot-id={bs.id}
        aria-expanded={isExpanded}
        onClick={() =>
          setExpandedId((prev) => (prev === bs.id ? null : bs.id))
        }
        className={`${hidden ? 'hidden' : 'inline-flex'} max-w-full items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-[13px] font-medium transition-all hover:opacity-95 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent ${
          meta.badgeClasses
        } ${isExpanded ? 'ring-1 ring-current' : ''}`}
      >
        <span aria-hidden="true" className="text-[13px]">
          {meta.symbol}
        </span>
        <span className="sr-only">{meta.label}: </span>
        <span className="truncate">{bs.title}</span>
        <span aria-hidden="true" className="text-[13px] opacity-75">
          {isExpanded ? '▾' : '▸'}
        </span>
      </button>
    );
  };

  return (
    <div className="mt-2.5 space-y-2">
      <div className="flex flex-wrap items-center gap-1.5">
        {leading}
        {ordered.slice(0, shownCount).map((bs) => renderPill(bs, false))}
        {hiddenCount > 0 && (
          <button
            type="button"
            data-testid="more-findings"
            aria-expanded={showMore}
            aria-controls={moreId}
            onClick={() => {
              setShowMore((prev) => !prev);
              if (showMore && expandedItem && ordered.indexOf(expandedItem) >= shownCount) {
                setExpandedId(null);
              }
            }}
            className="inline-flex items-center gap-1 rounded-full border border-dashed border-border-strong bg-surface px-2.5 py-0.5 text-[13px] font-medium text-ink-secondary transition-colors hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
          >
            {showMore
              ? 'Fewer findings'
              : `${hiddenCount} more finding${hiddenCount === 1 ? '' : 's'}`}
            <span aria-hidden="true" className="text-[13px] opacity-75">
              {showMore ? '▴' : '▾'}
            </span>
          </button>
        )}
      </div>
      {hiddenCount > 0 && (
        <div
          id={moreId}
          hidden={!showMore}
          // The class, not only the attribute: Tailwind's `flex` would override `hidden`.
          className={showMore ? 'flex flex-wrap items-center gap-1.5' : 'hidden'}
        >
          {ordered.slice(shownCount).map((bs) => renderPill(bs, !showMore))}
        </div>
      )}

      {expandedItem && (
        <div
          className={`space-y-2 rounded-md border px-3 py-2.5 text-xs ${
            severityMeta(expandedItem.severity).panelClasses
          }`}
        >
          <div className="flex flex-wrap items-start justify-between gap-2">
            <div className="min-w-0 flex-1 space-y-1">
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-semibold text-ink">{expandedItem.title}</span>
                <EvidenceLevel item={expandedItem} />
              </div>
              <p className="leading-relaxed text-ink">{expandedItem.summary}</p>
            </div>
            {onInvestigate && (
              <button
                type="button"
                onClick={() => onInvestigate(expandedItem.investigate)}
                className="shrink-0 rounded-sm border border-accent/30 bg-surface px-2.5 py-1 text-xs font-medium text-accent-ink transition-colors hover:bg-accent-subtle focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
              >
                Investigate in Stat Lab →
              </button>
            )}
          </div>
          {Object.keys(expandedItem.evidence ?? {}).length > 0 && (
            <div className="flex flex-wrap items-center gap-1.5">
              {Object.entries(expandedItem.evidence).map(([k, v]) => (
                <span
                  key={k}
                  className="tabular-nums rounded-sm border border-border bg-surface/90 px-1.5 py-0.5 font-mono text-[13px] text-ink-secondary"
                >
                  {renderEvidenceLabel(k)}: {formatEvidenceValue(k, v)}
                </span>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
