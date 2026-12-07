import type { ReactNode } from 'react';
import type { components } from '../api/types';
import type { Notice } from '../state/coverage';
import { countActiveFilters, useDashboardStore } from '../state/lens';
import { Term } from './explain';
import { BlindspotPanel, formatPValue } from './lens';
import { EmptyPanel, ErrorPanel } from './PanelMessage';

type Kpi = components['schemas']['Kpi'];
type KpiLens = components['schemas']['KpiLens'];
type SqlTraceEntry = components['schemas']['SqlTraceEntry'];
type Blindspot = components['schemas']['Blindspot'];
type StatLabPreset = components['schemas']['StatLabPreset'];

export interface KpiStripProps {
  kpis: Kpi[];
  sql: SqlTraceEntry[];
  blindspots?: Blindspot[];
  blindspotsLoading?: boolean;
  blindspotsError?: string | null;
  loading?: boolean;
  error?: string | null;
  notice?: Notice | null;
  onRetry?: () => void;
  onInspectSql: (title: string, traces: SqlTraceEntry[]) => void;
  onInvestigate?: (preset: StatLabPreset) => void;
  renderBlindspotSlot?: (items: Blindspot[]) => ReactNode;
}

function formatKpiValue(value: number, unit: Kpi['unit'], compact = false): string {
  if (unit === 'pct') {
    return `${value.toFixed(2)}%`;
  }
  if (unit === 'usd') {
    if (compact && Math.abs(value) >= 1000) {
      const sign = value < 0 ? '-' : '';
      return `${sign}$${(Math.abs(value) / 1000).toFixed(1)}k`;
    }
    const maxFractionDigits = Math.abs(value) >= 1000 ? 0 : 2;
    return new Intl.NumberFormat('en-US', {
      style: 'currency',
      currency: 'USD',
      minimumFractionDigits: maxFractionDigits,
      maximumFractionDigits: maxFractionDigits,
    }).format(value);
  }
  if (compact && Math.abs(value) >= 10000) {
    const sign = value < 0 ? '-' : '';
    return `${sign}${(Math.abs(value) / 1000).toFixed(1)}k`;
  }
  return new Intl.NumberFormat('en-US', {
    maximumFractionDigits: 0,
  }).format(Math.round(value));
}

function formatDeltaPct(deltaPct: number): string {
  const sign = deltaPct > 0 ? '+' : '';
  return `${sign}${deltaPct.toFixed(1)}%`;
}

/** The change chip. Without a previous value there is no percentage and no direction. */
function deltaMeta(kpi: Kpi): { text: string; label: string; arrow: string | null } {
  if (kpi.delta_pct === null) {
    return kpi.value === 0
      ? { text: '—', label: 'No change to report: the previous period was 0', arrow: null }
      : { text: 'new', label: 'New: the previous period was 0', arrow: null };
  }
  const text = formatDeltaPct(kpi.delta_pct);
  const arrow = kpi.delta_pct > 0 ? '▲' : kpi.delta_pct < 0 ? '▼' : '—';
  return { text, label: `Change ${text}`, arrow };
}

function badgeMeta(badge: KpiLens['badge']): {
  label: string;
  symbol: string;
  classes: string;
} {
  switch (badge) {
    case 'signal':
      return {
        label: 'Signal',
        symbol: '●',
        classes: 'bg-signal-subtle text-signal border-signal/25',
      };
    case 'warning':
      return {
        label: 'Too few to test',
        symbol: '▲',
        classes: 'bg-warning-subtle text-warning border-warning/25',
      };
    case 'noise':
    default:
      return {
        label: 'Noise',
        symbol: '○',
        classes: 'bg-noise-subtle text-noise border-border-strong',
      };
  }
}

export function KpiStrip({
  kpis,
  sql,
  blindspots = [],
  blindspotsLoading = false,
  blindspotsError = null,
  loading = false,
  error = null,
  notice = null,
  onRetry,
  onInspectSql,
  onInvestigate,
  renderBlindspotSlot,
}: KpiStripProps) {
  const lens = useDashboardStore((s) => s.lens);
  const isStatistical = lens === 'statistical';
  const resetFilters = useDashboardStore((s) => s.resetFilters);
  const hasFilters = useDashboardStore((s) => countActiveFilters(s.filters) > 0);
  const isRefetching = loading && kpis.length > 0;
  const sqlDisabled = loading || Boolean(error) || sql.length === 0;

  return (
    <section
      aria-label="KPI summary strip"
      aria-busy={loading}
      className="space-y-3"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2.5">
          <h2 className="text-xs font-semibold uppercase tracking-wider text-ink-muted">
            Key Performance Indicators
          </h2>
          <span className="text-xs text-ink-muted">
            Latest period vs. previous ·{' '}
            <span className="font-medium text-ink-secondary">
              {isStatistical ? 'Statistical Lens' : 'Traditional BI'}
            </span>
          </span>
          {isRefetching && (
            <span className="rounded-sm bg-accent-subtle px-2 py-0.5 text-[11px] font-medium text-accent-ink">
              Updating…
            </span>
          )}
        </div>

        <button
          type="button"
          disabled={sqlDisabled}
          onClick={() => onInspectSql('KPI Summary', sql)}
          className="inline-flex items-center gap-1.5 rounded-sm border border-border bg-surface px-2.5 py-1 text-xs font-medium text-ink-secondary transition-colors hover:border-border-strong hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:cursor-not-allowed disabled:opacity-50"
        >
          <svg
            className="h-3.5 w-3.5 text-ink-muted"
            viewBox="0 0 16 16"
            fill="none"
            stroke="currentColor"
            strokeWidth="1.6"
            aria-hidden="true"
          >
            <path
              d="M5.5 4.5L2 8l3.5 3.5M10.5 4.5L14 8l-3.5 3.5"
              strokeLinecap="round"
              strokeLinejoin="round"
            />
          </svg>
          View SQL
        </button>
      </div>

      {/* Blindspot Audit Status & KPI-targeted Blindspot Slot (L-FE-LENS hook) */}
      <div data-slot="kpi-blindspots" aria-live="polite">
        {isStatistical && blindspotsError ? (
          <div
            role="alert"
            className="flex flex-wrap items-center gap-2 rounded-md border border-warning/30 bg-warning-subtle px-3.5 py-2 text-xs text-warning"
          >
            <span className="rounded-sm bg-surface/80 px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wide">
              Audit unavailable
            </span>
            <span className="text-ink-secondary">{blindspotsError}</span>
          </div>
        ) : isStatistical && blindspotsLoading && blindspots.length === 0 ? (
          <div className="rounded-md border border-border bg-surface-subtle px-3.5 py-2 text-xs text-ink-muted">
            Auditing active cohort for statistical blindspots…
          </div>
        ) : (
          isStatistical &&
          blindspots.length > 0 &&
          (renderBlindspotSlot ? (
            renderBlindspotSlot(blindspots)
          ) : (
            <BlindspotPanel
              items={blindspots}
              isStatistical={isStatistical}
              variant="banners"
              onInvestigate={onInvestigate}
            />
          ))
        )}
      </div>

      {error ? (
        <ErrorPanel title="Unable to load KPIs" message={error} onRetry={onRetry} />
      ) : notice ? (
        <EmptyPanel
          notice={notice}
          actionLabel="Reset filters"
          onAction={hasFilters ? resetFilters : undefined}
        />
      ) : loading && kpis.length === 0 ? (
        <div className="grid grid-cols-1 gap-grid-gap sm:grid-cols-2 lg:grid-cols-5">
          {Array.from({ length: 5 }).map((_, idx) => (
            <div
              key={idx}
              className="h-32 animate-pulse rounded-lg border border-border bg-surface p-4 shadow-card"
            >
              <div className="h-3 w-24 rounded bg-surface-muted" />
              <div className="mt-4 h-7 w-28 rounded bg-surface-muted" />
              <div className="mt-4 h-3 w-36 rounded bg-surface-muted" />
            </div>
          ))}
        </div>
      ) : (
        <div
          className={`grid grid-cols-1 gap-grid-gap transition-opacity sm:grid-cols-2 lg:grid-cols-5 ${
            isRefetching ? 'opacity-65' : 'opacity-100'
          }`}
        >
          {kpis.map((kpi) => {
            const isPositive = (kpi.delta_pct ?? 0) > 0;
            const isNegative = (kpi.delta_pct ?? 0) < 0;
            const delta = deltaMeta(kpi);
            const lensInfo = kpi.lens ?? null;

            const deltaToneClasses =
              isStatistical && lensInfo?.badge === 'noise' && delta.arrow !== null
                ? 'border-border bg-noise-subtle text-noise'
                : isPositive
                  ? 'border-signal/25 bg-signal-subtle text-signal'
                  : isNegative
                    ? 'border-critical/25 bg-critical-subtle text-critical'
                    : 'border-border bg-surface-muted text-ink-secondary';

            const badge = lensInfo ? badgeMeta(lensInfo.badge) : null;

            return (
              <article
                key={kpi.id}
                data-kpi-id={kpi.id}
                className={`flex flex-col justify-between rounded-lg border bg-surface p-4 shadow-card transition-colors ${
                  isStatistical ? 'border-accent/25' : 'border-border'
                }`}
              >
                <div>
                  <div className="flex items-start justify-between gap-2">
                    <span className="text-xs font-medium text-ink-secondary">
                      {kpi.label}
                    </span>
                    <span
                      aria-label={delta.label}
                      title={kpi.delta_pct === null ? delta.label : undefined}
                      data-testid={`kpi-delta-${kpi.id}`}
                      className={`inline-flex shrink-0 items-center gap-0.5 rounded-sm border px-1.5 py-0.5 tabular-nums text-[11px] font-medium ${deltaToneClasses}`}
                    >
                      {delta.arrow !== null && (
                        <span aria-hidden="true" className="text-[9px]">
                          {delta.arrow}
                        </span>
                      )}
                      {delta.text}
                    </span>
                  </div>

                  <div className="mt-2 tabular-nums text-kpi font-semibold tracking-tight text-ink">
                    {formatKpiValue(kpi.value, kpi.unit)}
                  </div>

                  <div className="mt-1 tabular-nums text-xs text-ink-muted">
                    Prev: {formatKpiValue(kpi.previous, kpi.unit)}
                  </div>
                </div>

                {isStatistical && lensInfo ? (
                  <div className="mt-3 space-y-1.5 border-t border-border pt-2.5">
                    {Number.isFinite(lensInfo.ci_low) &&
                      Number.isFinite(lensInfo.ci_high) && (
                        <div className="tabular-nums text-[11px] text-ink-secondary">
                          <span className="font-medium text-ink-muted">
                            <Term id="confidence_interval">95% CI</Term>{' '}
                          </span>
                          [{formatKpiValue(lensInfo.ci_low, kpi.unit, true)},{' '}
                          {formatKpiValue(lensInfo.ci_high, kpi.unit, true)}]
                        </div>
                      )}

                    {lensInfo.median != null && Number.isFinite(lensInfo.median) && (
                      <div className="flex items-center justify-between gap-1 rounded-sm border border-warning/25 bg-warning-subtle px-2 py-0.5 tabular-nums text-[11px] font-medium text-warning">
                        <Term id="median_vs_mean">Median</Term>
                        <span>{formatKpiValue(lensInfo.median, kpi.unit)}</span>
                      </div>
                    )}

                    {badge && (
                      <div className="pt-0.5">
                        <span
                          className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 tabular-nums text-[11px] font-medium ${badge.classes}`}
                        >
                          <span aria-hidden="true" className="text-[9px]">
                            {badge.symbol}
                          </span>
                          <span>{badge.label}</span>
                          {lensInfo.badge !== 'warning' && Number.isFinite(lensInfo.p_value) && (
                            <>
                              <span className="opacity-70">·</span>
                              <span>{formatPValue(lensInfo.p_value)}</span>
                            </>
                          )}
                        </span>
                      </div>
                    )}
                  </div>
                ) : (
                  <div className="mt-3 flex flex-wrap items-center justify-between gap-x-2 border-t border-border pt-2.5 text-[11px] text-ink-muted">
                    <span>vs. prior month</span>
                    <span className="font-medium text-ink-secondary">Point est.</span>
                  </div>
                )}
              </article>
            );
          })}
        </div>
      )}
    </section>
  );
}
