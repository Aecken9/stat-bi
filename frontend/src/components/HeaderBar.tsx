import { useEffect, useId, useMemo, useRef, useState } from 'react';
import type { components } from '../api/types';
import { datasetLabel } from '../state/datasetLabel';
import { DEFAULT_DATASET, hasReversedDates, syncStateToUrl } from '../state/urlSync';
import {
  isValidIsoDate,
  useDashboardStore,
  type ComparisonMode,
  type ComparisonWindowSpec,
  type MultiFilterKey,
} from '../state';
import { SessionBudgetPill } from './insights';

type Dataset = components['schemas']['Dataset'];
type FilterOptionsResponse = components['schemas']['FilterOptionsResponse'];
type StatLabOptionsResponse = components['schemas']['StatLabOptionsResponse'];
type AllowedFilter = StatLabOptionsResponse['filters'][number];

export interface HeaderBarProps {
  datasets: Dataset[];
  filterOptions: FilterOptionsResponse | null;
  statLabOptions?: StatLabOptionsResponse | null;
  /** First and last date of the active dataset, once known. */
  dateBounds?: { min?: string | null; max?: string | null };
  isLoadingOptions?: boolean;
  onOpenUpload?: () => void;
  onOpenSqlWorkbench?: () => void;
}

interface FilterDropdownProps {
  label: string;
  filterKey: MultiFilterKey;
  options: string[];
  selected: string[];
  formatOption?: (value: string) => string;
  onToggle: (value: string) => void;
  onClear: () => void;
  disabled?: boolean;
}

function formatDeviceLabel(value: string): string {
  if (!value) return value;
  return value.charAt(0).toUpperCase() + value.slice(1);
}

const DEFAULT_CUSTOM_WINDOW: ComparisonWindowSpec = {
  current_from: '2026-08-12',
  current_to: '2026-11-30',
  previous_from: '2026-04-23',
  previous_to: '2026-08-11',
};

function ComparisonModeControl({
  mode,
  windowSpec,
  dateBounds,
  onChange,
}: {
  mode: ComparisonMode | null;
  windowSpec: ComparisonWindowSpec | null;
  dateBounds?: { min?: string | null; max?: string | null };
  onChange: (mode: ComparisonMode | null, windowSpec?: ComparisonWindowSpec | null) => void;
}) {
  const [customOpen, setCustomOpen] = useState(false);
  const [draft, setDraft] = useState<ComparisonWindowSpec>(
    windowSpec ?? DEFAULT_CUSTOM_WINDOW,
  );
  const [error, setError] = useState<string | null>(null);
  const containerRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (windowSpec) setDraft(windowSpec);
  }, [windowSpec]);

  useEffect(() => {
    if (!customOpen) return;
    function onPointerDown(event: MouseEvent) {
      if (containerRef.current && !containerRef.current.contains(event.target as Node)) {
        setCustomOpen(false);
      }
    }
    function onKeyDown(event: KeyboardEvent) {
      if (event.key === 'Escape') setCustomOpen(false);
    }
    document.addEventListener('mousedown', onPointerDown);
    document.addEventListener('keydown', onKeyDown);
    return () => {
      document.removeEventListener('mousedown', onPointerDown);
      document.removeEventListener('keydown', onKeyDown);
    };
  }, [customOpen]);

  const applyCustom = () => {
    const valid =
      isValidIsoDate(draft.current_from) &&
      isValidIsoDate(draft.current_to) &&
      isValidIsoDate(draft.previous_from) &&
      isValidIsoDate(draft.previous_to);
    if (!valid) {
      setError('Enter valid YYYY-MM-DD dates for both periods.');
      return;
    }
    if (draft.current_from > draft.current_to || draft.previous_from > draft.previous_to) {
      setError('Each period start date must be on or before its end date.');
      return;
    }
    setError(null);
    setCustomOpen(false);
    onChange('custom', draft);
  };

  const options: { id: 'default' | ComparisonMode; label: string }[] = [
    { id: 'default', label: 'Default' },
    { id: 'mom', label: 'MoM' },
    { id: 'qoq', label: 'QoQ' },
    { id: 'custom', label: 'Custom' },
  ];

  const activeId: 'default' | ComparisonMode = mode ?? 'default';

  return (
    <div ref={containerRef} className="relative inline-flex items-center gap-1.5">
      <span className="text-[13px] font-medium text-ink-muted">Compare:</span>
      <div
        role="group"
        aria-label="Global comparison mode"
        data-testid="comparison-mode-group"
        className="inline-flex items-center rounded-sm border border-border bg-surface p-0.5 text-[13px]"
      >
        {options.map((opt) => {
          const isSelected = activeId === opt.id;
          return (
            <button
              key={opt.id}
              type="button"
              data-testid={`comparison-mode-${opt.id}`}
              aria-pressed={isSelected}
              onClick={() => {
                if (opt.id === 'custom') {
                  setCustomOpen((prev) => !prev);
                } else {
                  setCustomOpen(false);
                  setError(null);
                  onChange(opt.id === 'default' ? null : opt.id, null);
                }
              }}
              className={`rounded-sm px-2 py-0.5 font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent ${
                isSelected
                  ? 'bg-accent text-surface shadow-card'
                  : 'text-ink-secondary hover:text-ink'
              }`}
            >
              {opt.label}
            </button>
          );
        })}
      </div>

      {customOpen && (
        <div
          role="dialog"
          aria-label="Custom comparison periods"
          data-testid="custom-comparison-popover"
          className="absolute right-0 top-full z-30 mt-1.5 w-72 rounded-md border border-border bg-surface p-3 shadow-elevated"
        >
          <div className="mb-2 text-xs font-semibold uppercase tracking-wide text-ink-muted">
            Custom comparison window
          </div>
          <div className="space-y-2.5 text-[13px]">
            <div>
              <div className="mb-1 text-xs font-medium text-ink-secondary">Current period</div>
              <div className="flex items-center gap-1.5">
                <input
                  type="date"
                  aria-label="Current period start"
                  data-testid="custom-current-from"
                  value={draft.current_from}
                  min={dateBounds?.min ?? undefined}
                  max={dateBounds?.max ?? undefined}
                  onChange={(e) => setDraft({ ...draft, current_from: e.target.value })}
                  className="w-full rounded-sm border border-border bg-surface-subtle px-1.5 py-1 text-xs tabular-nums text-ink"
                />
                <span className="text-ink-muted">–</span>
                <input
                  type="date"
                  aria-label="Current period end"
                  data-testid="custom-current-to"
                  value={draft.current_to}
                  min={dateBounds?.min ?? undefined}
                  max={dateBounds?.max ?? undefined}
                  onChange={(e) => setDraft({ ...draft, current_to: e.target.value })}
                  className="w-full rounded-sm border border-border bg-surface-subtle px-1.5 py-1 text-xs tabular-nums text-ink"
                />
              </div>
            </div>
            <div>
              <div className="mb-1 text-xs font-medium text-ink-secondary">Previous period</div>
              <div className="flex items-center gap-1.5">
                <input
                  type="date"
                  aria-label="Previous period start"
                  data-testid="custom-previous-from"
                  value={draft.previous_from}
                  min={dateBounds?.min ?? undefined}
                  max={dateBounds?.max ?? undefined}
                  onChange={(e) => setDraft({ ...draft, previous_from: e.target.value })}
                  className="w-full rounded-sm border border-border bg-surface-subtle px-1.5 py-1 text-xs tabular-nums text-ink"
                />
                <span className="text-ink-muted">–</span>
                <input
                  type="date"
                  aria-label="Previous period end"
                  data-testid="custom-previous-to"
                  value={draft.previous_to}
                  min={dateBounds?.min ?? undefined}
                  max={dateBounds?.max ?? undefined}
                  onChange={(e) => setDraft({ ...draft, previous_to: e.target.value })}
                  className="w-full rounded-sm border border-border bg-surface-subtle px-1.5 py-1 text-xs tabular-nums text-ink"
                />
              </div>
            </div>
            {error && (
              <p role="alert" className="text-xs font-medium text-critical">
                {error}
              </p>
            )}
            <div className="flex items-center justify-end gap-2 pt-1">
              <button
                type="button"
                onClick={() => setCustomOpen(false)}
                className="rounded-sm border border-border px-2.5 py-1 text-xs font-medium text-ink-secondary hover:text-ink"
              >
                Cancel
              </button>
              <button
                type="button"
                data-testid="custom-comparison-apply"
                onClick={applyCustom}
                className="rounded-sm bg-accent px-2.5 py-1 text-xs font-medium text-surface hover:bg-accent-hover"
              >
                Apply
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

function FilterDropdown({
  label,
  filterKey,
  options,
  selected,
  formatOption = (v) => v,
  onToggle,
  onClear,
  disabled = false,
}: FilterDropdownProps) {
  const [open, setOpen] = useState(false);
  const containerRef = useRef<HTMLDivElement>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const menuId = useId();

  useEffect(() => {
    if (!open) return;

    function handlePointerDown(event: MouseEvent) {
      if (
        containerRef.current &&
        !containerRef.current.contains(event.target as Node)
      ) {
        setOpen(false);
      }
    }

    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === 'Escape') {
        event.preventDefault();
        setOpen(false);
        triggerRef.current?.focus();
      }
    }

    document.addEventListener('mousedown', handlePointerDown);
    document.addEventListener('keydown', handleKeyDown);
    return () => {
      document.removeEventListener('mousedown', handlePointerDown);
      document.removeEventListener('keydown', handleKeyDown);
    };
  }, [open]);

  const hasSelection = selected.length > 0;
  const summaryText =
    selected.length === 0
      ? 'All'
      : selected.length === 1
        ? formatOption(selected[0])
        : `${formatOption(selected[0])} +${selected.length - 1}`;

  return (
    <div ref={containerRef} className="relative" data-filter={filterKey}>
      <button
        ref={triggerRef}
        type="button"
        data-testid={`filter-${filterKey}`}
        disabled={disabled}
        aria-haspopup="dialog"
        aria-expanded={open}
        aria-controls={menuId}
        onClick={() => setOpen((prev) => !prev)}
        className={`inline-flex items-center gap-1.5 rounded-sm border px-2.5 py-1.5 text-xs transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:cursor-not-allowed disabled:opacity-50 ${
          hasSelection
            ? 'border-accent/40 bg-accent-subtle text-accent-ink'
            : 'border-border bg-surface text-ink-secondary hover:border-border-strong hover:text-ink'
        }`}
      >
        <span className="font-medium text-ink-muted">{label}:</span>
        <span className="max-w-[120px] truncate font-medium text-current">
          {summaryText}
        </span>
        <svg
          className={`h-3.5 w-3.5 shrink-0 text-ink-muted transition-transform ${
            open ? 'rotate-180' : ''
          }`}
          viewBox="0 0 16 16"
          fill="none"
          stroke="currentColor"
          strokeWidth="1.75"
          aria-hidden="true"
        >
          <path d="M4 6l4 4 4-4" strokeLinecap="round" strokeLinejoin="round" />
        </svg>
      </button>

      {open && (
        <div
          id={menuId}
          role="dialog"
          aria-label={`Filter by ${label}`}
          className="absolute left-0 top-full z-30 mt-1.5 w-56 rounded-md border border-border bg-surface p-2 shadow-elevated"
        >
          <div className="mb-1.5 flex items-center justify-between border-b border-border px-1.5 pb-1.5">
            <span className="text-[13px] font-semibold uppercase tracking-wide text-ink-muted">
              {label}
            </span>
            {hasSelection && (
              <button
                type="button"
                onClick={onClear}
                className="text-[13px] font-medium text-accent hover:text-accent-hover focus-visible:outline-none focus-visible:underline"
              >
                Clear ({selected.length})
              </button>
            )}
          </div>

          {options.length === 0 ? (
            <p className="px-2 py-1.5 text-xs text-ink-muted">No options available</p>
          ) : (
            <ul className="max-h-56 space-y-0.5 overflow-y-auto">
              {options.map((opt) => {
                const checked = selected.includes(opt);
                return (
                  <li key={opt}>
                    <label className="flex cursor-pointer items-center gap-2 rounded-sm px-2 py-1.5 text-xs text-ink hover:bg-surface-muted">
                      <input
                        type="checkbox"
                        checked={checked}
                        onChange={() => onToggle(opt)}
                        className="h-3.5 w-3.5 rounded-sm border-border-strong accent-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                      />
                      <span className="truncate">{formatOption(opt)}</span>
                    </label>
                  </li>
                );
              })}
            </ul>
          )}
        </div>
      )}
    </div>
  );
}

export function HeaderBar({
  datasets,
  filterOptions,
  statLabOptions = null,
  dateBounds,
  isLoadingOptions = false,
  onOpenUpload,
  onOpenSqlWorkbench,
}: HeaderBarProps) {
  const lens = useDashboardStore((s) => s.lens);
  const filters = useDashboardStore((s) => s.filters);
  const activeNav = useDashboardStore((s) => s.activeNav);
  const setLens = useDashboardStore((s) => s.setLens);
  const setDataset = useDashboardStore((s) => s.setDataset);
  const setDateRange = useDashboardStore((s) => s.setDateRange);
  const toggleFilterValue = useDashboardStore((s) => s.toggleFilterValue);
  const setFilterValues = useDashboardStore((s) => s.setFilterValues);
  const resetFilters = useDashboardStore((s) => s.resetFilters);
  const filterHistory = useDashboardStore((s) => s.filterHistory);
  const undoFilter = useDashboardStore((s) => s.undoFilter);
  const comparisonMode = useDashboardStore((s) => s.comparisonMode);
  const comparisonWindow = useDashboardStore((s) => s.comparisonWindow);
  const setComparisonMode = useDashboardStore((s) => s.setComparisonMode);

  const datasetSelectId = useId();
  const dateFromId = useId();
  const dateToId = useId();

  const effectiveDateFrom = filters.date_from ?? dateBounds?.min ?? '';
  const effectiveDateTo = filters.date_to ?? dateBounds?.max ?? '';

  // A link whose range ends before it begins shows every date; say so, and take it out
  // of the address bar so a copy of the URL matches what is on screen.
  const [linkRangeIgnored, setLinkRangeIgnored] = useState(() =>
    hasReversedDates(window.location.search),
  );
  useEffect(() => {
    if (linkRangeIgnored) syncStateToUrl(useDashboardStore.getState(), 'replace');
  }, [linkRangeIgnored]);

  const [draftFrom, setDraftFrom] = useState<string>(effectiveDateFrom);
  const [draftTo, setDraftTo] = useState<string>(effectiveDateTo);
  const [dateRangeError, setDateRangeError] = useState<string | null>(null);

  useEffect(() => {
    setDraftFrom(effectiveDateFrom);
    setDraftTo(effectiveDateTo);
    setDateRangeError(null);
    // The dataset too: two uploads can both have empty effective dates.
  }, [filters.dataset, effectiveDateFrom, effectiveDateTo]);

  const activeDataset = datasets.find((d) => d.id === filters.dataset);
  const isUploadDataset = filters.dataset !== DEFAULT_DATASET;
  const hasUnknownDataset =
    datasets.length > 0 && !activeDataset && filters.dataset.length > 0;

  const hasOwnOptions = statLabOptions?.dataset === filters.dataset;
  const allowedFilters = useMemo<Set<AllowedFilter>>(() => {
    if (statLabOptions && statLabOptions.dataset === filters.dataset) {
      return new Set(statLabOptions.filters);
    }
    if (!isUploadDataset) {
      return new Set<AllowedFilter>([
        'date',
        'channels',
        'regions',
        'devices',
        'tiers',
      ]);
    }
    // Which filters fit an upload is unknown until its options arrive.
    return new Set<AllowedFilter>();
  }, [statLabOptions, filters.dataset, isUploadDataset]);

  const activeFilterCount = useMemo(() => {
    let count = 0;
    if (allowedFilters.has('date') && (filters.date_from || filters.date_to)) {
      count += 1;
    }
    if (allowedFilters.has('channels') && filters.channels?.length) {
      count += filters.channels.length;
    }
    if (allowedFilters.has('regions') && filters.regions?.length) {
      count += filters.regions.length;
    }
    if (allowedFilters.has('devices') && filters.devices?.length) {
      count += filters.devices.length;
    }
    if (allowedFilters.has('tiers') && filters.tiers?.length) {
      count += filters.tiers.length;
    }
    return count;
  }, [allowedFilters, filters]);

  const commitDateRange = (nextFromDraft: string, nextToDraft: string) => {
    const fromValid = nextFromDraft === '' || isValidIsoDate(nextFromDraft);
    const toValid = nextToDraft === '' || isValidIsoDate(nextToDraft);

    if (!fromValid || !toValid) {
      // Partial year or incomplete typing: keep draft local without firing API calls.
      setDateRangeError(null);
      return;
    }

    const boundFrom = nextFromDraft || dateBounds?.min || '';
    const boundTo = nextToDraft || dateBounds?.max || '';

    if (boundFrom && boundTo && boundFrom > boundTo) {
      setDateRangeError('Start date must be on or before end date');
      return;
    }

    setDateRangeError(null);
    setLinkRangeIgnored(false);

    const normalizedFrom =
      nextFromDraft && nextFromDraft !== dateBounds?.min
        ? nextFromDraft
        : undefined;
    const normalizedTo =
      nextToDraft && nextToDraft !== dateBounds?.max
        ? nextToDraft
        : undefined;

    setDateRange(normalizedFrom, normalizedTo);
  };

  const handleDateFromChange = (nextFrom: string) => {
    setDraftFrom(nextFrom);
    commitDateRange(nextFrom, draftTo);
  };

  const handleDateToChange = (nextTo: string) => {
    setDraftTo(nextTo);
    commitDateRange(draftFrom, nextTo);
  };

  const pageTitle =
    activeNav === 'dashboard'
      ? isUploadDataset
        ? 'Uploaded Dataset Overview'
        : 'Executive BI Dashboard'
      : activeNav === 'explore'
        ? 'Explore & Root Cause'
        : activeNav === 'statlab'
          ? 'Integrated Stat Lab'
          : 'Datasets & CSV Ingestion';

  const pageSubtitle =
    activeNav === 'dashboard'
      ? isUploadDataset
        ? lens === 'statistical'
          ? 'Checks: skew, small groups, gaps, testing'
          : 'Column profiles and distributions'
        : lens === 'statistical'
          ? '95% intervals, medians and blindspot audit'
          : 'Governed KPIs and performance breakdown'
      : activeNav === 'explore'
        ? 'Dataset-wide BH-FDR scan and rate-vs-mix drivers'
        : activeNav === 'statlab'
          ? 'Models run on the filtered cohort'
          : 'Built-in demo and uploaded CSV tables';

  return (
    <header className="sticky top-0 z-20 border-b border-border bg-surface/95 backdrop-blur">
      {/* Primary Bar: Title, Dataset Switcher, Lens Toggle */}
      {/* One row from lg up, so switching lens or view never reflows the page. */}
      <div className="flex min-h-header flex-wrap items-center justify-between gap-3 px-4 py-3 lg:flex-nowrap xl:gap-4 xl:px-6">
        <div className="min-w-[9rem] flex-1">
          <div className="flex items-center gap-2.5">
            <h1 className="text-base font-semibold leading-tight tracking-tight text-ink">
              {pageTitle}
            </h1>
            {activeNav === 'dashboard' && lens === 'statistical' && (
              <span className="hidden shrink-0 items-center gap-1 rounded-full border border-accent/25 bg-accent-subtle px-2 py-0.5 text-[13px] font-medium text-accent-ink 2xl:inline-flex">
                <span
                  className="h-1.5 w-1.5 rounded-full bg-accent"
                  aria-hidden="true"
                />
                Lens Active
              </span>
            )}
          </div>
          <p className="line-clamp-2 text-xs text-ink-muted">{pageSubtitle}</p>
        </div>

        <div className="flex shrink-0 flex-wrap items-center gap-2 xl:gap-3">
          {/* Dataset Switcher */}
          <div className="flex items-center gap-2">
            <label
              htmlFor={datasetSelectId}
              className="sr-only text-xs font-medium text-ink-muted xl:not-sr-only"
            >
              Dataset
            </label>
            <select
              id={datasetSelectId}
              data-testid="dataset-select"
              value={filters.dataset}
              onChange={(e) => setDataset(e.target.value)}
              aria-label="Active dataset"
              className="w-[176px] rounded-sm xl:w-[220px] border border-border bg-surface-subtle px-2.5 py-1.5 text-xs font-medium text-ink transition-colors hover:border-border-strong focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
            >
              {datasets.length === 0 ? (
                <option value={filters.dataset}>
                  {datasetLabel(filters.dataset, datasets)}
                </option>
              ) : (
                <>
                  {hasUnknownDataset && (
                    <option value={filters.dataset}>
                      {filters.dataset} (Unknown)
                    </option>
                  )}
                  {datasets.map((ds) => (
                    <option key={ds.id} value={ds.id}>
                      {datasetLabel(ds.id, datasets)} ({ds.source === 'builtin' ? 'Built-in' : 'CSV'})
                    </option>
                  ))}
                </>
              )}
            </select>
          </div>

          {onOpenUpload && (
            <button
              type="button"
              data-testid="upload-csv-button"
              onClick={onOpenUpload}
              className="inline-flex items-center gap-1.5 rounded-sm border border-border bg-surface px-2.5 py-1.5 text-xs font-medium text-ink-secondary transition-colors hover:border-accent/40 hover:bg-accent-subtle hover:text-accent-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
            >
              <svg
                className="h-3.5 w-3.5 shrink-0"
                viewBox="0 0 16 16"
                fill="none"
                stroke="currentColor"
                strokeWidth="1.6"
                aria-hidden="true"
              >
                <path
                  d="M8 10.5V3m0 0L5.25 5.75M8 3l2.75 2.75"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                />
                <path
                  d="M2.5 10.5v1.75A1.25 1.25 0 003.75 13.5h8.5a1.25 1.25 0 001.25-1.25V10.5"
                  strokeLinecap="round"
                />
              </svg>
              Upload CSV
            </button>
          )}

          {onOpenSqlWorkbench && (
            <button
              type="button"
              data-testid="open-sql-workbench"
              onClick={onOpenSqlWorkbench}
              className="inline-flex items-center gap-1.5 rounded-sm border border-border bg-surface px-2.5 py-1.5 text-xs font-medium text-ink-secondary transition-colors hover:border-accent/40 hover:bg-accent-subtle hover:text-accent-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
            >
              <svg
                className="h-3.5 w-3.5 shrink-0"
                viewBox="0 0 16 16"
                fill="none"
                stroke="currentColor"
                strokeWidth="1.6"
                aria-hidden="true"
              >
                <path
                  d="M2.5 4.5L6 8l-3.5 3.5M7.5 11.5h6"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                />
              </svg>
              SQL
            </button>
          )}

          {/* Session Multiplicity Budget Pill (L-INSIGHTS) */}
          <SessionBudgetPill />

          {/* Traditional BI <-> Statistical Lens Toggle */}
          <div
            role="group"
            aria-label="Analysis lens mode"
            className="inline-flex items-center rounded-md border border-border bg-surface-muted p-0.5"
          >
            <button
              type="button"
              data-testid="lens-toggle-traditional"
              onClick={() => setLens('traditional')}
              aria-pressed={lens === 'traditional'}
              className={`inline-flex items-center gap-1.5 rounded-sm px-3 py-1.5 text-xs font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent ${
                lens === 'traditional'
                  ? 'bg-surface text-ink shadow-card'
                  : 'text-ink-secondary hover:text-ink'
              }`}
            >
              <svg
                className="h-3.5 w-3.5 shrink-0"
                viewBox="0 0 16 16"
                fill="none"
                stroke="currentColor"
                strokeWidth="1.6"
                aria-hidden="true"
              >
                <path d="M2.5 13.5h11" strokeLinecap="round" />
                <rect x="3.5" y="7.5" width="2" height="4" rx="0.4" />
                <rect x="7" y="4.5" width="2" height="7" rx="0.4" />
                <rect x="10.5" y="2.5" width="2" height="9" rx="0.4" />
              </svg>
              Traditional BI
            </button>
            <button
              type="button"
              data-testid="lens-toggle-statistical"
              onClick={() => setLens('statistical')}
              aria-pressed={lens === 'statistical'}
              className={`inline-flex items-center gap-1.5 rounded-sm px-3 py-1.5 text-xs font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent ${
                lens === 'statistical'
                  ? 'bg-accent text-surface shadow-card'
                  : 'text-ink-secondary hover:text-ink'
              }`}
            >
              <svg
                className="h-3.5 w-3.5 shrink-0"
                viewBox="0 0 16 16"
                fill="none"
                stroke="currentColor"
                strokeWidth="1.6"
                aria-hidden="true"
              >
                <path d="M2 12.5h12" strokeLinecap="round" />
                <path
                  d="M2.5 11.5c1.8 0 2.7-7 5.5-7s3.7 7 5.5 7"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                />
              </svg>
              Statistical Lens
            </button>
          </div>
        </div>
      </div>

      {/* Global Filter Bar (Dashboard & Stat Lab) */}
      {activeNav !== 'data' && (
        <div
          aria-label="Global dashboard filters"
          className="flex flex-wrap items-center justify-between gap-3 border-t border-border bg-surface-subtle/80 px-4 py-2.5 xl:px-6"
        >
          <div className="flex flex-wrap items-center gap-2">
            {/* Date Range */}
            {allowedFilters.has('date') && (
              <div
                data-testid="filter-date-range"
                className={`inline-flex items-center gap-1.5 rounded-sm border bg-surface px-2.5 py-1 text-xs ${
                  dateRangeError ? 'border-critical' : 'border-border'
                }`}
              >
                <span className="font-medium text-ink-muted">Date:</span>
                <label htmlFor={dateFromId} className="sr-only">
                  Start date
                </label>
                <input
                  id={dateFromId}
                  data-testid="filter-date-from"
                  type="date"
                  value={draftFrom}
                  min={dateBounds?.min ?? undefined}
                  max={dateBounds?.max ?? undefined}
                  disabled={isLoadingOptions}
                  aria-invalid={dateRangeError !== null}
                  onChange={(e) => handleDateFromChange(e.target.value)}
                  className="bg-transparent tabular-nums text-xs font-medium text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                />
                <span className="text-ink-muted" aria-hidden="true">
                  –
                </span>
                <label htmlFor={dateToId} className="sr-only">
                  End date
                </label>
                <input
                  id={dateToId}
                  data-testid="filter-date-to"
                  type="date"
                  value={draftTo}
                  min={dateBounds?.min ?? undefined}
                  max={dateBounds?.max ?? undefined}
                  disabled={isLoadingOptions}
                  aria-invalid={dateRangeError !== null}
                  onChange={(e) => handleDateToChange(e.target.value)}
                  className="bg-transparent tabular-nums text-xs font-medium text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                />
              </div>
            )}

            {linkRangeIgnored && !dateRangeError && (
              <span role="status" className="text-xs font-medium text-warning">
                Link dates were reversed: showing all.
              </span>
            )}

            {dateRangeError && (
              <span
                role="status"
                aria-live="polite"
                className="text-xs font-medium text-critical"
              >
                {dateRangeError}
              </span>
            )}

            {allowedFilters.has('channels') && (
              <FilterDropdown
                label="Channel"
                filterKey="channels"
                options={filterOptions?.channels ?? []}
                selected={filters.channels ?? []}
                onToggle={(val) => toggleFilterValue('channels', val)}
                onClear={() => setFilterValues('channels', [])}
                disabled={isLoadingOptions}
              />
            )}

            {allowedFilters.has('regions') && (
              <FilterDropdown
                label="Region"
                filterKey="regions"
                options={filterOptions?.regions ?? []}
                selected={filters.regions ?? []}
                onToggle={(val) => toggleFilterValue('regions', val)}
                onClear={() => setFilterValues('regions', [])}
                disabled={isLoadingOptions}
              />
            )}

            {allowedFilters.has('devices') && (
              <FilterDropdown
                label="Device"
                filterKey="devices"
                options={filterOptions?.devices ?? []}
                selected={filters.devices ?? []}
                formatOption={formatDeviceLabel}
                onToggle={(val) => toggleFilterValue('devices', val)}
                onClear={() => setFilterValues('devices', [])}
                disabled={isLoadingOptions}
              />
            )}

            {allowedFilters.has('tiers') && (
              <FilterDropdown
                label="Customer Tier"
                filterKey="tiers"
                options={filterOptions?.tiers ?? []}
                selected={filters.tiers ?? []}
                onToggle={(val) => toggleFilterValue('tiers', val)}
                onClear={() => setFilterValues('tiers', [])}
                disabled={isLoadingOptions}
              />
            )}

            {hasOwnOptions && allowedFilters.size === 0 && (
              <span className="text-xs text-ink-muted">
                No global date or segment filters apply to this CSV
              </span>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {!isUploadDataset && activeNav === 'dashboard' && (
              <ComparisonModeControl
                mode={comparisonMode}
                windowSpec={comparisonWindow}
                dateBounds={dateBounds}
                onChange={setComparisonMode}
              />
            )}
            {filterHistory.length > 0 && (
              <button
                type="button"
                data-testid="filter-undo"
                onClick={undoFilter}
                className="inline-flex items-center gap-1 rounded-sm border border-accent/40 bg-accent-subtle px-2.5 py-1 text-[13px] font-medium text-accent-ink transition-colors hover:bg-accent hover:text-surface focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
              >
                <span aria-hidden="true">↩</span>
                Undo filter
              </button>
            )}
            {activeFilterCount > 0 ? (
              <button
                type="button"
                data-testid="filter-reset"
                onClick={resetFilters}
                className="inline-flex items-center gap-1 rounded-sm border border-border bg-surface px-2.5 py-1 text-[13px] font-medium text-ink-secondary transition-colors hover:border-border-strong hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
              >
                Reset filters ({activeFilterCount})
              </button>
            ) : (
              <span className="hidden text-[13px] text-ink-muted xl:inline">
                {!isUploadDataset
                  ? 'All segments · URL-synced'
                  : allowedFilters.has('date')
                    ? 'Date-filterable · URL-synced'
                    : 'URL-synced'}
              </span>
            )}
          </div>
        </div>
      )}
    </header>
  );
}
