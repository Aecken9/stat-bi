import {
  mergeCampaigns,
  type CampaignLensMode,
} from '../../charts/lensBuilders';
import { Term } from '../explain';
import type { CampaignsChartData, CampaignsLensOverlay } from './types';

export function CampaignsLensBanner({
  data,
  overlay,
  mode,
  onModeChange,
}: {
  data: CampaignsChartData;
  overlay: CampaignsLensOverlay | null;
  mode: CampaignLensMode;
  onModeChange: (mode: CampaignLensMode) => void;
}) {
  if (!overlay) return null;

  const total = data.rows.length || overlay.rows.length;
  const nSig = overlay.n_significant;
  const fdrQ = overlay.fdr_q;
  const hasFunnel = Boolean(overlay.funnel);
  const merged = mergeCampaigns(data, overlay);

  const biggestDrop = [...merged]
    .filter((m) => m.lens && m.lens.shrunk_rank > m.lens.raw_rank)
    .sort(
      (a, b) =>
        b.lens!.shrunk_rank -
        b.lens!.raw_rank -
        (a.lens!.shrunk_rank - a.lens!.raw_rank),
    )[0];

  const isAnySig = nSig !== null && nSig > 0;

  return (
    <div
      data-lens-banner="campaigns"
      className="space-y-2 rounded-md border border-border bg-surface-subtle px-3 py-2 text-[11px]"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div
          role="group"
          aria-label="Campaign statistical view"
          className="inline-flex rounded-sm border border-border bg-surface-muted p-0.5 text-[11px]"
        >
          <button
            type="button"
            aria-pressed={mode === 'shrinkage' || !hasFunnel}
            onClick={() => onModeChange('shrinkage')}
            className={`rounded-sm px-2 py-0.5 font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent ${
              mode === 'shrinkage' || !hasFunnel
                ? 'bg-surface text-ink shadow-card'
                : 'text-ink-secondary hover:text-ink'
            }`}
          >
            Small-sample adjusted
          </button>
          <button
            data-testid="campaigns-view-funnel"
            type="button"
            disabled={!hasFunnel}
            aria-pressed={mode === 'funnel' && hasFunnel}
            onClick={() => onModeChange('funnel')}
            className={`rounded-sm px-2 py-0.5 font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:cursor-not-allowed disabled:opacity-50 ${
              mode === 'funnel' && hasFunnel
                ? 'bg-surface text-ink shadow-card'
                : 'text-ink-secondary hover:text-ink'
            }`}
          >
            Funnel Plot
          </button>
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          {nSig !== null && (
            <span
              data-fdr-indicator="true"
              className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 tabular-nums font-medium ${
                isAnySig
                  ? 'border-signal/30 bg-signal-subtle text-signal'
                  : 'border-border-strong bg-noise-subtle text-noise'
              }`}
            >
              <span aria-hidden="true" className="text-[9px]">
                {isAnySig ? '●' : '○'}
              </span>
              <span>
                {nSig} / {total} significant
              </span>
              {fdrQ !== null && (
                <span className="font-mono text-[10px] opacity-80">
                  · <Term id="bh_fdr">BH FDR</Term> q &lt; {fdrQ}
                </span>
              )}
            </span>
          )}
        </div>
      </div>

      {biggestDrop && biggestDrop.lens && (
        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-border/70 pt-1.5 text-[11px] text-ink-secondary">
          <span>
            Largest{' '}
            <Term id="eb_shrinkage">small-sample adjustment</Term>:{' '}
            <strong className="text-ink">{biggestDrop.row.campaign_name}</strong>{' '}
            <span className="tabular-nums">
              {biggestDrop.row.conversion_pct.toFixed(1)}% →{' '}
              {biggestDrop.lens.shrunk_pct.toFixed(1)}% (rank #
              {biggestDrop.lens.raw_rank} → #{biggestDrop.lens.shrunk_rank}, n ={' '}
              {biggestDrop.row.sessions.toLocaleString()})
            </span>
          </span>
          {overlay.pooled_rate_pct !== null && (
            <span className="tabular-nums font-mono text-[10px] text-ink-muted">
              Pooled {overlay.pooled_rate_pct.toFixed(2)}%
            </span>
          )}
        </div>
      )}
    </div>
  );
}
