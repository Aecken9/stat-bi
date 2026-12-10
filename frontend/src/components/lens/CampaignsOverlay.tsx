import {
  formatRankInterval,
  hasAdjustedRates,
  hasAdjustedRevenue,
  mergeCampaigns,
  type CampaignLensMode,
} from '../../charts/lensBuilders';
import { Term } from '../explain';
import { formatSig, type CampaignsChartData, type CampaignsLensOverlay } from './types';

const MODES: {
  id: CampaignLensMode;
  label: string;
  testId: string;
  needs: 'funnel' | 'adjusted' | 'revenue' | null;
}[] = [
  { id: 'funnel', label: 'Funnel Plot', testId: 'campaigns-view-funnel', needs: 'funnel' },
  { id: 'shrinkage', label: 'Adjusted ranking', testId: 'campaigns-view-adjusted', needs: null },
  { id: 'revenue', label: 'Revenue / session', testId: 'campaigns-view-revenue', needs: 'revenue' },
];

export function CampaignsLensBanner({
  data,
  overlay,
  mode,
  onModeChange,
}: {
  data: CampaignsChartData;
  overlay: CampaignsLensOverlay | null;
  /** The mode being drawn (already resolved against what the data supports). */
  mode: CampaignLensMode;
  onModeChange: (mode: CampaignLensMode) => void;
}) {
  if (!overlay) return null;

  const nSig = overlay.n_significant;
  const merged = mergeCampaigns(data, overlay);
  const total = merged.length || overlay.rows.length;
  const idle = data.rows.filter((r) => r.conversion_pct === null);
  const available = {
    funnel: Boolean(overlay.funnel),
    adjusted: hasAdjustedRates(merged),
    revenue: hasAdjustedRevenue(merged),
  };
  const hierarchy = overlay.hierarchy;
  const rawLeader = merged[0];
  const leaderLens = rawLeader?.lens ?? null;

  return (
    <div
      data-lens-banner="campaigns"
      className="space-y-1.5 rounded-md border border-border bg-surface-subtle px-3 py-2 text-[13px]"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div
          role="group"
          aria-label="Campaign statistical view"
          className="inline-flex rounded-sm border border-border bg-surface-muted p-0.5 text-[13px]"
        >
          {MODES.map((m) => {
            const disabled = m.needs !== null && !available[m.needs];
            const active = mode === m.id && !disabled;
            return (
              <button
                key={m.id}
                data-testid={m.testId}
                type="button"
                disabled={disabled}
                aria-pressed={active}
                onClick={() => onModeChange(m.id)}
                className={`rounded-sm px-2 py-0.5 font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:cursor-not-allowed disabled:opacity-50 ${
                  active ? 'bg-surface text-ink shadow-card' : 'text-ink-secondary hover:text-ink'
                }`}
              >
                {m.label}
              </button>
            );
          })}
        </div>

        {nSig !== null && (
          <span data-fdr-indicator="true" className="tabular-nums text-ink-secondary">
            {nSig} / {total} significant
            {overlay.fdr_q !== null && (
              <>
                {' '}
                after the <Term id="bh_fdr">multiple-comparisons adjustment</Term>
              </>
            )}
          </span>
        )}
      </div>

      {idle.length > 0 && (
        <p data-testid="campaigns-idle" className="text-ink-secondary">
          {idle.length === 1 ? '1 campaign' : `${idle.length} campaigns`} spent without a
          session in this window: conversion n/a, not ranked or tested.
        </p>
      )}

      {hierarchy && (
        <p data-testid="campaigns-hierarchy" className="leading-relaxed text-ink-secondary">
          <Term id="eb_shrinkage">Small-sample adjusted rates</Term> pull each campaign toward
          its own channel. Spread between campaigns of the same channel:{' '}
          <strong className="tabular-nums text-ink">{formatSig(hierarchy.tau_pp, 'pp', false)}</strong>
          {hierarchy.tau_ci_pp && (
            <span className="tabular-nums">
              {' '}
              (95% CI {formatSig(hierarchy.tau_ci_pp[0], '', false)}–
              {formatSig(hierarchy.tau_ci_pp[1], 'pp', false)})
            </span>
          )}
          {hierarchy.tau_at_zero || (hierarchy.tau_ci_pp && hierarchy.tau_ci_pp[0] === 0)
            ? ', so the data cannot tell campaigns of one channel apart; their adjusted rates sit near the channel’s rate.'
            : '.'}
        </p>
      )}

      {mode === 'revenue' && available.revenue && (
        <p data-testid="campaigns-revenue-note" className="text-ink-secondary">
          Ranked by small-sample adjusted revenue per session (adjusted conversion × order value
          pulled toward the channel&apos;s), with its{' '}
          <Term id="credible_interval">95% credible interval</Term>; hollow dots are raw.
          {hierarchy?.revenue_min_sessions != null && (
            <>
              {' '}
              Campaigns under {hierarchy.revenue_min_sessions} sessions are not ranked.
            </>
          )}
        </p>
      )}

      {rawLeader && leaderLens && (
        <p className="border-t border-border/70 pt-1.5 text-ink-secondary">
          Raw leader <strong className="text-ink">{rawLeader.row.campaign_name}</strong>{' '}
          <span className="tabular-nums">
            {rawLeader.row.conversion_pct.toFixed(1)}% on{' '}
            {rawLeader.row.sessions.toLocaleString()} sessions
            {leaderLens.adjusted_pct !== null &&
            leaderLens.rank_low !== null &&
            leaderLens.rank_high !== null
              ? ` → adjusted ${leaderLens.adjusted_pct.toFixed(1)}%, ${formatRankInterval(
                  leaderLens.rank_low,
                  leaderLens.rank_high,
                )} of ${total}`
              : ` → adjusted ${leaderLens.shrunk_pct.toFixed(1)}%, rank ${leaderLens.shrunk_rank}`}
          </span>
        </p>
      )}
    </div>
  );
}
