import type { components } from '../../api/types';
import { useDashboardStore } from '../../state/lens';
import { CheckCallout } from './CheckCallout';
import { ColumnCard } from './ColumnCard';
import { hasSmallValues } from './smallValues';

type DatasetOverviewResponse = components['schemas']['DatasetOverviewResponse'];
type SqlTraceEntry = components['schemas']['SqlTraceEntry'];
type StatLabPreset = components['schemas']['StatLabPreset'];

export interface DatasetOverviewProps {
  datasetName: string;
  overview: DatasetOverviewResponse | null;
  loading: boolean;
  error: string | null;
  onRetry: () => void;
  /** Return to the built-in dataset, e.g. when this upload no longer exists. */
  onLeave: () => void;
  onInspectSql: (title: string, traces: SqlTraceEntry[]) => void;
  onInvestigate: (preset: StatLabPreset) => void;
}

/** Up to this many cards, every chart is drawn at once (printing and full-page captures). */
const EAGER_CHART_CARDS = 12;

export function DatasetOverview({
  datasetName,
  overview,
  loading,
  error,
  onRetry,
  onLeave,
  onInspectSql,
  onInvestigate,
}: DatasetOverviewProps) {
  const lens = useDashboardStore((s) => s.lens);
  const filters = useDashboardStore((s) => s.filters);
  const isStatistical = lens === 'statistical';

  if (!overview && !error) {
    return (
      <div
        data-testid="dataset-overview"
        className="space-y-4"
        aria-busy="true"
        aria-label="Loading uploaded dataset overview"
      >
        <div className="h-20 animate-pulse rounded-lg border border-border bg-surface p-5 shadow-card" />
        <div className="grid grid-cols-1 gap-grid-gap lg:grid-cols-2">
          {[0, 1, 2, 3].map((idx) => (
            <div
              key={idx}
              className="h-72 animate-pulse rounded-lg border border-border bg-surface p-5 shadow-card"
            />
          ))}
        </div>
      </div>
    );
  }

  if (!overview) {
    return (
      <div
        data-testid="dataset-overview"
        role="alert"
        className="rounded-lg border border-critical/30 bg-critical-subtle p-5 text-xs shadow-card"
      >
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <p className="font-semibold text-critical">
              Unable to load dataset overview
            </p>
            <p className="mt-1 text-ink">{error}</p>
          </div>
          <div className="flex gap-2">
            <button
              type="button"
              onClick={onRetry}
              className="rounded-sm border border-critical/30 bg-surface px-3 py-1.5 font-medium text-critical hover:bg-surface-subtle focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
            >
              Retry
            </button>
            <button
              type="button"
              onClick={onLeave}
              className="rounded-sm border border-border bg-surface px-3 py-1.5 font-medium text-ink-secondary hover:border-border-strong hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
            >
              Back to NovaCart
            </button>
          </div>
        </div>
      </div>
    );
  }

  const checks = isStatistical ? (overview.checks ?? []) : [];
  const cardColumns = new Set(overview.cards.map((c) => c.column));
  const unmatchedChecks = checks.filter((ch) => !cardColumns.has(ch.column));
  // A traditional response carries no `checks`; the lens refetch is still on its way.
  const checksPending = isStatistical && !overview.checks;
  const sqlDisabled = loading || overview.sql.length === 0;
  // The API can send no check while a card still shows rare values: no all-clear then.
  const allClear = checks.length === 0 && !overview.cards.some(hasSmallValues);
  const hasDateFilter = Boolean(filters.date_from || filters.date_to);

  return (
    <div data-testid="dataset-overview" className="space-y-5">
      {/* Overview Summary Strip */}
      <section className="flex flex-wrap items-center justify-between gap-4 rounded-lg border border-border bg-surface px-5 py-4 shadow-card">
        <div className="min-w-0 space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <span className="rounded-sm bg-accent-subtle px-2 py-0.5 font-mono text-[11px] font-semibold text-accent-ink">
              Uploaded CSV
            </span>
            <h2 className="truncate text-base font-semibold tracking-tight text-ink">
              {datasetName}
            </h2>
            {loading && (
              <span className="rounded-sm bg-accent-subtle px-2 py-0.5 text-[11px] font-medium text-accent-ink">
                Updating…
              </span>
            )}
          </div>
          <div className="flex flex-wrap items-center gap-x-4 gap-y-1 tabular-nums text-xs text-ink-muted">
            <span>
              Table:{' '}
              <span className="font-mono text-ink-secondary">
                {overview.table}
              </span>
            </span>
            <span>
              Rows:{' '}
              <span className="font-semibold text-ink">
                {overview.n_rows.toLocaleString()}
              </span>
            </span>
            <span>
              Profiled columns:{' '}
              <span className="font-semibold text-ink">
                {overview.cards.length}
              </span>
            </span>
            <span>
              Date column:{' '}
              <span className="font-mono text-ink-secondary">
                {overview.date_column ?? 'none'}
              </span>
            </span>
          </div>
          {hasDateFilter && overview.date_column && (
            <p className="text-[11px] text-ink-muted">
              These cards profile the whole table. The date range filters Stat Lab
              analyses.
            </p>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          {checksPending && (
            <span
              aria-live="polite"
              className="rounded-sm border border-border bg-surface-subtle px-2.5 py-1 text-xs font-medium text-ink-muted"
            >
              Running checks…
            </span>
          )}

          {isStatistical && !checksPending && (
            <span
              data-testid="overview-check-count"
              aria-live="polite"
              className={`inline-flex items-center gap-1.5 rounded-sm border px-2.5 py-1 text-xs font-medium ${
                allClear
                  ? 'border-signal/25 bg-signal-subtle text-signal'
                  : 'border-warning/30 bg-warning-subtle text-warning'
              }`}
            >
              <span aria-hidden="true">{allClear ? '✓' : '▲'}</span>
              {checks.length}{' '}
              {checks.length === 1 ? 'Lens check' : 'Lens checks'}
              {checks.length === 0 && !allClear ? ' · some values are rare' : ''}
            </span>
          )}

          <button
            type="button"
            data-testid="overview-view-sql"
            disabled={sqlDisabled}
            onClick={() =>
              onInspectSql(`Dataset Overview · ${overview.table}`, overview.sql)
            }
            className="inline-flex items-center gap-1.5 rounded-sm border border-border bg-surface-subtle px-3 py-1.5 text-xs font-medium text-ink-secondary transition-colors hover:border-border-strong hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:cursor-not-allowed disabled:opacity-50"
          >
            View SQL
          </button>
        </div>
      </section>

      {/* Fallback for any check whose column isn't among the cards */}
      {unmatchedChecks.length > 0 && (
        <div className="space-y-2">
          {unmatchedChecks.map((check) => (
            <CheckCallout
              key={`${check.kind}-${check.column}`}
              check={check}
              onInvestigate={onInvestigate}
            />
          ))}
        </div>
      )}

      {/* Column Profile Cards */}
      {overview.cards.length === 0 ? (
        <div className="rounded-lg border border-dashed border-border-strong bg-surface-subtle p-8 text-center text-xs text-ink-muted">
          This CSV has only ID columns, so there is nothing to profile.
        </div>
      ) : (
        <div className="grid grid-cols-1 items-start gap-grid-gap lg:grid-cols-2">
          {overview.cards.map((card) => (
            <ColumnCard
              key={card.column}
              card={card}
              nRows={overview.n_rows}
              checks={checks.filter((ch) => ch.column === card.column)}
              isStatistical={isStatistical}
              onInvestigate={onInvestigate}
              eagerCharts={overview.cards.length <= EAGER_CHART_CARDS}
            />
          ))}
        </div>
      )}
    </div>
  );
}
