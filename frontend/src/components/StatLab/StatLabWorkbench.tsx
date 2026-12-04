import { useEffect, useId, useMemo, useRef, useState, type KeyboardEvent } from 'react';
import { DistributionModule } from './DistributionModule';
import { HypothesisModule } from './HypothesisModule';
import { RegressionModule } from './RegressionModule';
import { TimeSeriesModule } from './TimeSeriesModule';
import {
  DEFAULT_NOVACART_OPTIONS,
  type DatasetOverviewResponse,
  type FilterOptionsResponse,
  type Filters,
  type SqlTraceEntry,
  type StatLabModuleId,
  type StatLabOptionsResponse,
  type StatLabPreset,
} from './types';

export interface StatLabWorkbenchProps {
  preset: StatLabPreset | null;
  filters: Filters;
  filterOptions: FilterOptionsResponse | null;
  statLabOptions?: StatLabOptionsResponse | null;
  loadingOptions?: boolean;
  overviewData?: DatasetOverviewResponse | null;
  onClearPreset: () => void;
  onInspectSql: (title: string, traces: SqlTraceEntry[]) => void;
}

const MODULE_TABS: readonly {
  id: StatLabModuleId;
  label: string;
  shortDescription: string;
}[] = [
  {
    id: 'hypothesis',
    label: 'Hypothesis & A/B',
    shortDescription: 'Auto-selected tests, bootstrap CIs, power & BH-FDR',
  },
  {
    id: 'regression',
    label: 'Driver & Confounding',
    shortDescription: 'Naive vs. adjusted OLS/logit forest plots, VIF & residuals',
  },
  {
    id: 'timeseries',
    label: 'Time Series',
    shortDescription: 'STL decomposition, CUSUM changepoints & 80/95% forecast',
  },
  {
    id: 'distribution',
    label: 'Distribution',
    shortDescription: 'Histogram + KDE, Q-Q diagnostics & live trim sensitivity',
  },
];

function summarizePresetParams(preset: StatLabPreset): string {
  const parts: string[] = [];
  for (const [key, value] of Object.entries(preset.params)) {
    if (Array.isArray(value)) {
      parts.push(`${key}: ${value.join(', ')}`);
    } else if (value !== null && value !== undefined) {
      parts.push(`${key}: ${String(value)}`);
    }
  }
  return parts.join(' · ');
}

function activeFilterChips(
  filters: Filters,
  options: StatLabOptionsResponse | null,
): string[] {
  const allowed = new Set(
    options?.filters ??
      (filters.dataset === 'novacart'
        ? ['date', 'channels', 'regions', 'devices', 'tiers']
        : ['date']),
  );
  const chips: string[] = [];
  if (allowed.has('date') && (filters.date_from || filters.date_to)) {
    chips.push(`${filters.date_from ?? 'start'} → ${filters.date_to ?? 'end'}`);
  }
  if (allowed.has('channels') && filters.channels?.length) {
    chips.push(`Channels: ${filters.channels.join(', ')}`);
  }
  if (allowed.has('regions') && filters.regions?.length) {
    chips.push(`Regions: ${filters.regions.join(', ')}`);
  }
  if (allowed.has('devices') && filters.devices?.length) {
    chips.push(`Devices: ${filters.devices.join(', ')}`);
  }
  if (allowed.has('tiers') && filters.tiers?.length) {
    chips.push(`Tiers: ${filters.tiers.join(', ')}`);
  }
  return chips;
}

export function StatLabWorkbench({
  preset,
  filters,
  filterOptions,
  statLabOptions = null,
  loadingOptions = false,
  overviewData = null,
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

  const effectiveOptions = useMemo<StatLabOptionsResponse | null>(() => {
    if (statLabOptions && statLabOptions.dataset === filters.dataset) {
      return statLabOptions;
    }
    if (filters.dataset === 'novacart') {
      return DEFAULT_NOVACART_OPTIONS;
    }
    return null;
  }, [statLabOptions, filters.dataset]);

  const filterChips = useMemo(
    () => activeFilterChips(filters, effectiveOptions),
    [filters, effectiveOptions],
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
            <div className="flex items-center gap-2">
              <h2 className="text-base font-semibold tracking-tight text-ink">
                Stat Lab
              </h2>
              <span className="rounded-sm bg-accent-subtle px-2 py-0.5 text-[11px] font-medium text-accent-ink">
                {filters.dataset}
              </span>
            </div>
            <p className="mt-0.5 text-xs text-ink-muted">
              {activeMeta.shortDescription}
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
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
          className="grid grid-cols-2 gap-1.5 bg-surface-subtle p-2 lg:grid-cols-4"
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
                    className={`truncate text-xs font-semibold ${
                      isActive ? 'text-accent-ink' : 'text-ink'
                    }`}
                  >
                    {tab.label}
                  </span>
                  {isPresetTarget && (
                    <span className="shrink-0 rounded-sm bg-accent-subtle px-1.5 py-0.5 text-[10px] font-semibold text-accent-ink">
                      Preset
                    </span>
                  )}
                </div>
                <span className="mt-0.5 line-clamp-1 text-[11px] text-ink-muted">
                  {tab.shortDescription}
                </span>
              </button>
            );
          })}
        </div>
      </div>

      {/* Blindspot Preset Banner */}
      {preset && (
        <div
          data-testid="statlab-preset-banner"
          className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-accent/25 bg-accent-subtle px-4 py-3 text-xs"
        >
          <div className="min-w-0 flex-1">
            <span className="font-semibold text-accent-ink">
              Investigating Dashboard Blindspot ({preset.module}):
            </span>{' '}
            <span className="break-words font-mono text-ink-secondary">
              {summarizePresetParams(preset)}
            </span>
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

      {/* Keep all 4 module panels mounted (hidden when inactive) so switching
          tabs preserves user form edits and results without re-applying presets. */}
      <div
        id={`${tabBaseId}-panel-hypothesis`}
        role="tabpanel"
        aria-labelledby={`${tabBaseId}-tab-hypothesis`}
        hidden={activeModule !== 'hypothesis'}
        className="min-w-0"
      >
        <HypothesisModule
          filters={filters}
          filterOptions={filterOptions}
          options={effectiveOptions}
          loadingOptions={loadingOptions}
          overviewData={overviewData}
          preset={preset?.module === 'hypothesis' ? preset : null}
          onInspectSql={onInspectSql}
        />
      </div>

      <div
        id={`${tabBaseId}-panel-regression`}
        role="tabpanel"
        aria-labelledby={`${tabBaseId}-tab-regression`}
        hidden={activeModule !== 'regression'}
        className="min-w-0"
      >
        <RegressionModule
          filters={filters}
          options={effectiveOptions}
          loadingOptions={loadingOptions}
          preset={preset?.module === 'regression' ? preset : null}
          onInspectSql={onInspectSql}
        />
      </div>

      <div
        id={`${tabBaseId}-panel-timeseries`}
        role="tabpanel"
        aria-labelledby={`${tabBaseId}-tab-timeseries`}
        hidden={activeModule !== 'timeseries'}
        className="min-w-0"
      >
        <TimeSeriesModule
          filters={filters}
          filterOptions={filterOptions}
          options={effectiveOptions}
          loadingOptions={loadingOptions}
          preset={preset?.module === 'timeseries' ? preset : null}
          onInspectSql={onInspectSql}
        />
      </div>

      <div
        id={`${tabBaseId}-panel-distribution`}
        role="tabpanel"
        aria-labelledby={`${tabBaseId}-tab-distribution`}
        hidden={activeModule !== 'distribution'}
        className="min-w-0"
      >
        <DistributionModule
          filters={filters}
          options={effectiveOptions}
          loadingOptions={loadingOptions}
          preset={preset?.module === 'distribution' ? preset : null}
          onInspectSql={onInspectSql}
        />
      </div>
    </div>
  );
}
