import { useEffect, useId, useMemo, useState } from 'react';
import { DistributionModule } from './DistributionModule';
import { HypothesisModule } from './HypothesisModule';
import { RegressionModule } from './RegressionModule';
import { TimeSeriesModule } from './TimeSeriesModule';
import type {
  FilterOptionsResponse,
  Filters,
  SqlTraceEntry,
  StatLabModuleId,
  StatLabPreset,
} from './types';

export interface StatLabWorkbenchProps {
  preset: StatLabPreset | null;
  filters: Filters;
  filterOptions: FilterOptionsResponse | null;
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

function activeFilterChips(filters: Filters): string[] {
  const chips: string[] = [];
  if (filters.date_from || filters.date_to) {
    chips.push(`${filters.date_from ?? 'start'} → ${filters.date_to ?? 'end'}`);
  }
  if (filters.channels?.length) chips.push(`Channels: ${filters.channels.join(', ')}`);
  if (filters.regions?.length) chips.push(`Regions: ${filters.regions.join(', ')}`);
  if (filters.devices?.length) chips.push(`Devices: ${filters.devices.join(', ')}`);
  if (filters.tiers?.length) chips.push(`Tiers: ${filters.tiers.join(', ')}`);
  return chips;
}

export function StatLabWorkbench({
  preset,
  filters,
  filterOptions,
  onClearPreset,
  onInspectSql,
}: StatLabWorkbenchProps) {
  const [activeModule, setActiveModule] = useState<StatLabModuleId>(
    () => preset?.module ?? 'hypothesis',
  );
  const tabBaseId = useId();

  useEffect(() => {
    if (preset) {
      setActiveModule(preset.module);
    }
  }, [preset]);

  const filterChips = useMemo(() => activeFilterChips(filters), [filters]);
  const activeMeta =
    MODULE_TABS.find((t) => t.id === activeModule) ?? MODULE_TABS[0];

  return (
    <div className="space-y-5" data-testid="statlab-workbench">
      {/* Workbench Header & Module Tabs */}
      <div className="rounded-lg border border-border bg-surface shadow-card">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border px-5 py-4">
          <div className="min-w-0">
            <div className="flex items-center gap-2">
              <h1 className="text-base font-semibold tracking-tight text-ink">
                Stat Lab
              </h1>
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
          className="grid grid-cols-2 gap-1.5 bg-surface-subtle p-2 sm:grid-cols-4"
        >
          {MODULE_TABS.map((tab) => {
            const isActive = activeModule === tab.id;
            const isPresetTarget = preset?.module === tab.id;
            return (
              <button
                key={tab.id}
                id={`${tabBaseId}-tab-${tab.id}`}
                role="tab"
                type="button"
                aria-selected={isActive}
                aria-controls={`${tabBaseId}-panel-${tab.id}`}
                data-testid={`statlab-tab-${tab.id}`}
                onClick={() => setActiveModule(tab.id)}
                className={`flex flex-col rounded-md border px-3.5 py-2.5 text-left transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent ${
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
                    <span className="rounded-sm bg-accent-subtle px-1.5 py-0.5 text-[10px] font-semibold text-accent-ink">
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
            <span className="font-mono text-ink-secondary">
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

      {/* Active Module Panel */}
      <div
        id={`${tabBaseId}-panel-${activeModule}`}
        role="tabpanel"
        aria-labelledby={`${tabBaseId}-tab-${activeModule}`}
      >
        {activeModule === 'hypothesis' && (
          <HypothesisModule
            filters={filters}
            filterOptions={filterOptions}
            preset={preset?.module === 'hypothesis' ? preset : null}
            onInspectSql={onInspectSql}
          />
        )}

        {activeModule === 'regression' && (
          <RegressionModule
            filters={filters}
            preset={preset?.module === 'regression' ? preset : null}
            onInspectSql={onInspectSql}
          />
        )}

        {activeModule === 'timeseries' && (
          <TimeSeriesModule
            filters={filters}
            filterOptions={filterOptions}
            preset={preset?.module === 'timeseries' ? preset : null}
            onInspectSql={onInspectSql}
          />
        )}

        {activeModule === 'distribution' && (
          <DistributionModule
            filters={filters}
            preset={preset?.module === 'distribution' ? preset : null}
            onInspectSql={onInspectSql}
          />
        )}
      </div>
    </div>
  );
}
