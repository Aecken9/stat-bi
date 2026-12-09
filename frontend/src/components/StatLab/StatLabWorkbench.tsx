import { useEffect, useId, useMemo, useRef, useState, type KeyboardEvent } from 'react';
import type { ConceptId } from '../../explain/concepts';
import { ConceptButton } from '../explain';
import { DistributionModule } from './DistributionModule';
import { EventImpactModule } from './EventImpactModule';
import { HypothesisModule } from './HypothesisModule';
import { ModuleErrorBanner } from './ModuleErrorBanner';
import { RegressionModule } from './RegressionModule';
import { TimeSeriesModule } from './TimeSeriesModule';
import {
  type DatasetOverviewResponse,
  type FilterOptionsResponse,
  type Filters,
  type ModuleErrorState,
  type SqlTraceEntry,
  type StatLabModuleId,
  type StatLabOptionsResponse,
  type StatLabPreset,
} from './types';
import { describePreset, isNovaCart } from './vocabulary';

export interface StatLabWorkbenchProps {
  preset: StatLabPreset | null;
  filters: Filters;
  /** The name the header gives `filters.dataset`. */
  datasetName: string;
  filterOptions: FilterOptionsResponse | null;
  /** `/api/statlab/options` for `filters.dataset`; null until it arrives. */
  options: StatLabOptionsResponse | null;
  optionsError: ModuleErrorState | null;
  onRetryOptions: () => void;
  /** Uploads only. */
  overview: DatasetOverviewResponse | null;
  overviewError: string | null;
  onClearPreset: () => void;
  onInspectSql: (title: string, traces: SqlTraceEntry[]) => void;
}

const MODULE_TABS: readonly {
  id: StatLabModuleId;
  label: string;
  shortDescription: string;
  conceptId: ConceptId;
}[] = [
  {
    id: 'hypothesis',
    label: 'Hypothesis & A/B',
    shortDescription: 'Verdicts, bootstrap CIs, MDE & BH-FDR',
    conceptId: 'hypothesis_test',
  },
  {
    id: 'regression',
    label: 'Driver & Confounding',
    shortDescription: 'Naive vs. adjusted OLS/logit forest plots, VIF & residuals',
    conceptId: 'driver_vs_confounder',
  },
  {
    id: 'timeseries',
    label: 'Time Series',
    shortDescription: 'STL decomposition, CUSUM changepoints & 80/95% forecast',
    conceptId: 'changepoint',
  },
  {
    id: 'distribution',
    label: 'Distribution',
    shortDescription: 'Histogram + KDE, Q-Q diagnostics & live trim sensitivity',
    conceptId: 'mean_vs_median',
  },
  {
    id: 'event_impact',
    label: 'Event Impact',
    shortDescription: 'Difference-in-differences, event study & revenue at stake',
    conceptId: 'before_after_vs_ab',
  },
];

function activeFilterChips(
  filters: Filters,
  options: StatLabOptionsResponse | null,
): string[] {
  const applies = (name: StatLabOptionsResponse['filters'][number]) =>
    options ? options.filters.includes(name) : isNovaCart(filters.dataset);
  const chips: string[] = [];
  if (applies('date') && (filters.date_from || filters.date_to)) {
    chips.push(`${filters.date_from ?? 'start'} → ${filters.date_to ?? 'end'}`);
  }
  if (applies('channels') && filters.channels?.length) {
    chips.push(`Channels: ${filters.channels.join(', ')}`);
  }
  if (applies('regions') && filters.regions?.length) {
    chips.push(`Regions: ${filters.regions.join(', ')}`);
  }
  if (applies('devices') && filters.devices?.length) {
    chips.push(`Devices: ${filters.devices.join(', ')}`);
  }
  if (applies('tiers') && filters.tiers?.length) {
    chips.push(`Tiers: ${filters.tiers.join(', ')}`);
  }
  return chips;
}

export function StatLabWorkbench({
  preset,
  filters,
  datasetName,
  filterOptions,
  options,
  optionsError,
  onRetryOptions,
  overview,
  overviewError,
  onClearPreset,
  onInspectSql,
}: StatLabWorkbenchProps) {
  const [activeModule, setActiveModule] = useState<StatLabModuleId>(
    () => preset?.module ?? 'hypothesis',
  );
  const tabBaseId = useId();
  const tabRefs = useRef<Partial<Record<StatLabModuleId, HTMLButtonElement | null>>>({});

  useEffect(() => {
    if (preset) {
      setActiveModule(preset.module);
    }
  }, [preset]);

  const filterChips = useMemo(
    () => activeFilterChips(filters, options),
    [filters, options],
  );
  const activeMeta =
    MODULE_TABS.find((t) => t.id === activeModule) ?? MODULE_TABS[0];

  const handleModuleTabKeyDown = (
    event: KeyboardEvent<HTMLButtonElement>,
    idx: number,
  ) => {
    let nextIdx: number | null = null;
    if (event.key === 'ArrowRight') {
      nextIdx = (idx + 1) % MODULE_TABS.length;
    } else if (event.key === 'ArrowLeft') {
      nextIdx = (idx - 1 + MODULE_TABS.length) % MODULE_TABS.length;
    } else if (event.key === 'Home') {
      nextIdx = 0;
    } else if (event.key === 'End') {
      nextIdx = MODULE_TABS.length - 1;
    }
    if (nextIdx === null) return;
    event.preventDefault();
    const nextTab = MODULE_TABS[nextIdx];
    setActiveModule(nextTab.id);
    tabRefs.current[nextTab.id]?.focus();
  };

  return (
    <div className="min-w-0 space-y-5" data-testid="statlab-workbench">
      {/* Workbench Header & Module Tabs */}
      <div className="min-w-0 rounded-lg border border-border bg-surface shadow-card">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border px-5 py-4">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="text-base font-semibold tracking-tight text-ink">
                Stat Lab
              </h2>
              <span className="text-xs text-ink-muted" aria-hidden="true">
                ·
              </span>
              <span className="inline-flex items-center gap-1.5 text-sm font-semibold text-ink">
                {activeMeta.label}
                <ConceptButton
                  id={activeMeta.conceptId}
                  label={`Explain ${activeMeta.label}`}
                  size="md"
                />
              </span>
              <span
                title={filters.dataset}
                className="max-w-[220px] truncate rounded-sm bg-accent-subtle px-2 py-0.5 text-[13px] font-medium text-accent-ink"
              >
                {datasetName}
              </span>
            </div>
            <p className="mt-0.5 text-xs text-ink-muted">
              {activeMeta.shortDescription}
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-1.5 text-[13px]">
            <span className="font-medium text-ink-muted">Cohort:</span>
            {filterChips.length === 0 ? (
              <span className="rounded-sm border border-border bg-surface-subtle px-2 py-0.5 text-ink-secondary">
                All records
              </span>
            ) : (
              filterChips.map((chip) => (
                <span
                  key={chip}
                  className="rounded-sm border border-accent/25 bg-accent-subtle px-2 py-0.5 font-medium text-accent-ink"
                >
                  {chip}
                </span>
              ))
            )}
          </div>
        </div>

        <div
          role="tablist"
          aria-label="Stat Lab modules"
          className="grid grid-cols-2 gap-1.5 bg-surface-subtle p-2 lg:grid-cols-5"
        >
          {MODULE_TABS.map((tab, idx) => {
            const isActive = activeModule === tab.id;
            const isPresetTarget = preset?.module === tab.id;
            return (
              <button
                key={tab.id}
                ref={(el) => {
                  tabRefs.current[tab.id] = el;
                }}
                id={`${tabBaseId}-tab-${tab.id}`}
                role="tab"
                type="button"
                tabIndex={isActive ? 0 : -1}
                aria-selected={isActive}
                aria-controls={`${tabBaseId}-panel-${tab.id}`}
                data-testid={`statlab-tab-${tab.id}`}
                onClick={() => setActiveModule(tab.id)}
                onKeyDown={(e) => handleModuleTabKeyDown(e, idx)}
                className={`min-w-0 flex flex-col rounded-md border px-3.5 py-2.5 text-left transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent ${
                  isActive
                    ? 'border-accent bg-surface text-ink shadow-card'
                    : 'border-transparent bg-transparent text-ink-secondary hover:border-border hover:bg-surface/70 hover:text-ink'
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <span
                    className={`text-xs font-semibold ${
                      isActive ? 'text-accent-ink' : 'text-ink'
                    }`}
                  >
                    {tab.label}
                  </span>
                  {isPresetTarget && (
                    <span className="shrink-0 rounded-sm bg-accent-subtle px-1.5 py-0.5 text-[13px] font-semibold text-accent-ink">
                      Preset
                    </span>
                  )}
                </div>
                <span className="mt-0.5 text-[13px] leading-snug text-ink-muted">
                  {tab.shortDescription}
                </span>
              </button>
            );
          })}
        </div>
      </div>

      {/* Blindspot Preset Banner */}
      {preset && preset.module === activeModule && (
        <div
          data-testid="statlab-preset-banner"
          className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-accent/25 bg-accent-subtle px-4 py-3 text-xs"
        >
          <div className="min-w-0 flex-1">
            <span className="font-semibold text-accent-ink">
              {isNovaCart(preset.filters.dataset)
                ? 'Investigating Dashboard Blindspot'
                : 'Investigating Overview Check'}{' '}
              ({preset.module}):
            </span>{' '}
            <span className="break-words text-ink-secondary">{describePreset(preset)}</span>
          </div>
          <button
            type="button"
            data-testid="statlab-clear-preset"
            onClick={onClearPreset}
            className="shrink-0 rounded-sm border border-accent/25 bg-surface px-2.5 py-1 font-medium text-accent-ink transition-colors hover:bg-surface-subtle focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
          >
            Clear preset
          </button>
        </div>
      )}

      {!options &&
        (optionsError ? (
          <ModuleErrorBanner error={optionsError} onRetry={onRetryOptions} />
        ) : (
          <div
            aria-busy="true"
            className="rounded-lg border border-border bg-surface p-8 text-center text-xs text-ink-muted shadow-card"
          >
            Loading the Stat Lab vocabulary…
          </div>
        ))}

      {/* All 5 module panels stay mounted (hidden when inactive) so switching
          tabs preserves form edits and results without re-applying presets. The
          dataset key gives every dataset fresh forms. */}
      {options &&
        MODULE_TABS.map((tab) => (
          <div
            key={`${options.dataset}-${tab.id}`}
            id={`${tabBaseId}-panel-${tab.id}`}
            role="tabpanel"
            aria-labelledby={`${tabBaseId}-tab-${tab.id}`}
            hidden={activeModule !== tab.id}
            className="min-w-0"
          >
            {tab.id === 'hypothesis' && (
              <HypothesisModule
                filters={filters}
                options={options}
                overview={overview}
                overviewError={overviewError}
                preset={preset?.module === 'hypothesis' ? preset : null}
                onInspectSql={onInspectSql}
              />
            )}
            {tab.id === 'regression' && (
              <RegressionModule
                filters={filters}
                options={options}
                preset={preset?.module === 'regression' ? preset : null}
                onInspectSql={onInspectSql}
              />
            )}
            {tab.id === 'timeseries' && (
              <TimeSeriesModule
                filters={filters}
                filterOptions={filterOptions}
                options={options}
                preset={preset?.module === 'timeseries' ? preset : null}
                onInspectSql={onInspectSql}
              />
            )}
            {tab.id === 'distribution' && (
              <DistributionModule
                filters={filters}
                options={options}
                preset={preset?.module === 'distribution' ? preset : null}
                onInspectSql={onInspectSql}
              />
            )}
            {tab.id === 'event_impact' && (
              <EventImpactModule
                filters={filters}
                options={options}
                preset={preset?.module === 'event_impact' ? preset : null}
                onInspectSql={onInspectSql}
              />
            )}
          </div>
        ))}
    </div>
  );
}
