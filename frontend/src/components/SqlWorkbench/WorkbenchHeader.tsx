import { useEffect, useId, useRef, useState } from 'react';
import type { Dataset, SqlSchemaResponse } from './types';

export const ROW_LIMIT_OPTIONS = [100, 1000, 5000, 10000] as const;

export interface WorkbenchHeaderProps {
  titleId: string;
  datasets: Dataset[];
  activeDatasetId: string;
  schema: SqlSchemaResponse | null;
  limit: number;
  running: boolean;
  exporting: boolean;
  canRun: boolean;
  onSelectDataset: (datasetId: string) => void;
  onChangeLimit: (limit: number) => void;
  onRun: () => void;
  onDownloadCsv: () => void;
  onCancelExport: () => void;
  onClose: () => void;
  closeButtonRef: React.RefObject<HTMLButtonElement>;
  dataPopoverOpenRef: React.MutableRefObject<boolean>;
}

function datasetTotalRows(ds: Dataset): number {
  return Object.values(ds.row_counts).reduce((sum, n) => sum + n, 0);
}

export function WorkbenchHeader({
  titleId,
  datasets,
  activeDatasetId,
  schema,
  limit,
  running,
  exporting,
  canRun,
  onSelectDataset,
  onChangeLimit,
  onRun,
  onDownloadCsv,
  onCancelExport,
  onClose,
  closeButtonRef,
  dataPopoverOpenRef,
}: WorkbenchHeaderProps) {
  const [dataMenuOpen, setDataMenuOpen] = useState(false);
  const menuContainerRef = useRef<HTMLDivElement>(null);
  const dataButtonRef = useRef<HTMLButtonElement>(null);
  const menuId = useId();
  const limitSelectId = useId();
  const optionRefs = useRef<(HTMLButtonElement | null)[]>([]);

  // Opening the list moves focus to the current source, so the arrow keys work at once. Only
  // the opening counts: a refetch of the dataset list must not pull focus back.
  const selectedIndexRef = useRef(0);
  selectedIndexRef.current = Math.max(
    0,
    datasets.findIndex((d) => d.id === activeDatasetId),
  );
  useEffect(() => {
    if (!dataMenuOpen) return;
    optionRefs.current[selectedIndexRef.current]?.focus();
  }, [dataMenuOpen]);

  function handleOptionKeyDown(event: React.KeyboardEvent<HTMLDivElement>) {
    const options = optionRefs.current.filter((o): o is HTMLButtonElement => o !== null);
    if (options.length === 0) return;
    const current = options.findIndex((o) => o === document.activeElement);
    let next: number | null = null;
    if (event.key === 'ArrowDown') next = (current + 1) % options.length;
    else if (event.key === 'ArrowUp') next = (current - 1 + options.length) % options.length;
    else if (event.key === 'Home') next = 0;
    else if (event.key === 'End') next = options.length - 1;
    else if (event.key === 'Tab') {
      // Leaving the list closes it; focus then moves on from the Data button.
      setDataMenuOpen(false);
      dataButtonRef.current?.focus();
      return;
    }
    if (next === null) return;
    event.preventDefault();
    options[next].focus();
  }

  useEffect(() => {
    dataPopoverOpenRef.current = dataMenuOpen;
  }, [dataMenuOpen, dataPopoverOpenRef]);

  useEffect(() => {
    if (!dataMenuOpen) return;

    function handlePointerDown(event: MouseEvent) {
      if (
        menuContainerRef.current &&
        !menuContainerRef.current.contains(event.target as Node)
      ) {
        setDataMenuOpen(false);
      }
    }

    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === 'Escape') {
        event.preventDefault();
        event.stopPropagation();
        setDataMenuOpen(false);
        dataButtonRef.current?.focus();
      }
    }

    document.addEventListener('mousedown', handlePointerDown);
    document.addEventListener('keydown', handleKeyDown, true);
    return () => {
      document.removeEventListener('mousedown', handlePointerDown);
      document.removeEventListener('keydown', handleKeyDown, true);
    };
  }, [dataMenuOpen]);

  const activeDs = datasets.find((d) => d.id === activeDatasetId);
  const displayName =
    schema?.dataset_name ?? activeDs?.name ?? activeDatasetId;
  const totalRows =
    schema?.total_rows ?? (activeDs ? datasetTotalRows(activeDs) : null);
  const sourceKind = schema?.source ?? activeDs?.source ?? 'builtin';

  return (
    <header className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-b border-border bg-surface px-4 py-2.5 lg:flex-nowrap">
      {/* Left: Title, Data switcher button, active dataset & row count */}
      <div className="flex min-w-0 flex-1 items-center gap-2">
        <div className="flex shrink-0 items-center gap-2">
          <span className="rounded-sm bg-accent-subtle px-1.5 py-0.5 font-mono text-[13px] font-semibold text-accent-ink">
            SQL
          </span>
          <h2
            id={titleId}
            className="whitespace-nowrap text-sm font-semibold tracking-tight text-ink"
          >
            SQL Workbench
          </h2>
        </div>

        <span className="hidden h-4 w-px shrink-0 bg-border sm:inline-block" aria-hidden="true" />

        {/* Data button (dataset picker) */}
        <div ref={menuContainerRef} className="relative">
          <button
            ref={dataButtonRef}
            type="button"
            data-testid="sql-data-switcher"
            aria-haspopup="listbox"
            aria-expanded={dataMenuOpen}
            aria-controls={menuId}
            onClick={() => setDataMenuOpen((prev) => !prev)}
            onKeyDown={(event) => {
              if (event.key === 'ArrowDown' && !dataMenuOpen) {
                event.preventDefault();
                setDataMenuOpen(true);
              }
            }}
            className="inline-flex items-center gap-1.5 rounded-sm border border-border bg-surface-subtle px-2.5 py-1 text-xs font-medium text-ink transition-colors hover:border-border-strong hover:bg-surface-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
          >
            <svg
              className="h-3.5 w-3.5 shrink-0 text-accent"
              viewBox="0 0 16 16"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.5"
              aria-hidden="true"
            >
              <ellipse cx="8" cy="3.5" rx="5.5" ry="1.8" />
              <path d="M2.5 3.5v4.5c0 1 2.46 1.8 5.5 1.8s5.5-.8 5.5-1.8V3.5" />
              <path d="M2.5 8v4.5c0 1 2.46 1.8 5.5 1.8s5.5-.8 5.5-1.8V8" />
            </svg>
            <span>Data</span>
            <svg
              className={`h-3 w-3 shrink-0 text-ink-muted transition-transform ${
                dataMenuOpen ? 'rotate-180' : ''
              }`}
              viewBox="0 0 12 12"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.75"
              aria-hidden="true"
            >
              <path d="M3 4.5l3 3 3-3" strokeLinecap="round" strokeLinejoin="round" />
            </svg>
          </button>

          {dataMenuOpen && (
            <div
              data-testid="sql-data-menu"
              className="absolute left-0 top-full z-40 mt-1.5 w-80 rounded-md border border-border bg-surface p-1.5 shadow-elevated"
            >
              <div aria-hidden="true" className="border-b border-border px-2 pb-1.5 pt-0.5 text-[13px] font-semibold uppercase tracking-wide text-ink-muted">
                Available data sources
              </div>
              <div
                id={menuId}
                role="listbox"
                aria-label="Choose dataset source"
                className="mt-1 max-h-64 space-y-0.5 overflow-y-auto"
                onKeyDown={handleOptionKeyDown}
              >
                {datasets.length === 0 ? (
                  <p className="px-2 py-2 text-xs text-ink-muted">
                    No datasets loaded.
                  </p>
                ) : (
                  datasets.map((ds, index) => {
                    const selected = ds.id === activeDatasetId;
                    const rows = datasetTotalRows(ds);
                    return (
                      <button
                        key={ds.id}
                        ref={(el) => {
                          optionRefs.current[index] = el;
                        }}
                        type="button"
                        tabIndex={selected ? 0 : -1}
                        role="option"
                        aria-selected={selected}
                        data-testid={`sql-data-option-${ds.id}`}
                        onClick={() => {
                          setDataMenuOpen(false);
                          dataButtonRef.current?.focus();
                          if (ds.id !== activeDatasetId) {
                            onSelectDataset(ds.id);
                          }
                        }}
                        className={`flex w-full items-start justify-between gap-2 rounded-sm px-2.5 py-2 text-left text-xs transition-colors ${
                          selected
                            ? 'bg-accent-subtle text-accent-ink'
                            : 'text-ink hover:bg-surface-muted'
                        }`}
                      >
                        <div className="min-w-0 flex-1">
                          <div className="truncate font-medium">{ds.name}</div>
                          <div className="mt-0.5 font-mono text-[13px] text-ink-muted">
                            {ds.id} · {rows.toLocaleString()} rows
                          </div>
                        </div>
                        <span
                          className={`shrink-0 rounded-sm px-1.5 py-0.5 text-[13px] font-semibold ${
                            ds.source === 'builtin'
                              ? 'bg-signal-subtle text-signal'
                              : 'bg-accent-subtle text-accent-ink'
                          }`}
                        >
                          {ds.source === 'builtin' ? 'Built-in' : 'CSV'}
                        </span>
                      </button>
                    );
                  })
                )}
              </div>
            </div>
          )}
        </div>

        {/* Active dataset name & row count */}
        <div
          data-testid="sql-active-dataset"
          className="flex min-w-0 items-center gap-1.5 text-xs"
        >
          <span className="min-w-0 max-w-[160px] truncate font-medium text-ink xl:max-w-[260px]">
            {displayName}
          </span>
          <span
            className={`shrink-0 rounded-sm px-1.5 py-0.5 text-[13px] font-medium ${
              sourceKind === 'builtin'
                ? 'bg-signal-subtle text-signal'
                : 'bg-accent-subtle text-accent-ink'
            }`}
          >
            {sourceKind === 'builtin' ? 'Built-in' : 'CSV'}
          </span>
          {totalRows !== null && (
            <span className="tabular-nums hidden shrink-0 font-mono text-[13px] text-ink-muted xl:inline">
              {totalRows.toLocaleString()} rows
            </span>
          )}
        </div>
      </div>

      {/* Right: Row cap selector, Run, Download CSV, Close */}
      <div className="flex shrink-0 items-center gap-2">
        <div className="inline-flex items-center gap-1.5 rounded-sm border border-border bg-surface-subtle px-2 py-1 text-xs">
          <label
            htmlFor={limitSelectId}
            className="text-[13px] font-medium text-ink-muted"
          >
            Limit
          </label>
          <select
            id={limitSelectId}
            data-testid="sql-limit-select"
            value={limit}
            onChange={(e) => onChangeLimit(Number(e.target.value))}
            className="tabular-nums bg-transparent font-mono text-xs font-medium text-ink focus:outline-none"
          >
            {ROW_LIMIT_OPTIONS.map((opt) => (
              <option key={opt} value={opt}>
                {opt.toLocaleString()}
              </option>
            ))}
          </select>
        </div>

        <button
          type="button"
          data-testid="sql-run-button"
          disabled={!canRun || running}
          onClick={onRun}
          className="inline-flex items-center gap-1.5 rounded-sm bg-accent px-3 py-1.5 text-xs font-medium text-surface shadow-card transition-colors hover:bg-accent-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent focus-visible:ring-offset-1 disabled:cursor-not-allowed disabled:opacity-50"
        >
          <svg
            className="h-3 w-3 shrink-0"
            viewBox="0 0 12 12"
            fill="currentColor"
            aria-hidden="true"
          >
            <path d="M2.5 2l7.5 4-7.5 4V2z" />
          </svg>
          <span>{running ? 'Running…' : 'Run'}</span>
          <kbd className="hidden rounded-sm bg-black/20 px-1 py-0.5 font-mono text-[13px] font-normal text-surface xl:inline">
            Ctrl+↵
          </kbd>
        </button>

        {exporting ? (
          <button
            type="button"
            data-testid="sql-export-cancel"
            onClick={onCancelExport}
            className="inline-flex items-center gap-1.5 rounded-sm border border-warning/40 bg-warning-subtle px-2.5 py-1.5 text-xs font-medium text-warning transition-colors hover:border-warning hover:bg-warning hover:text-surface focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
          >
            <span>Cancel export</span>
          </button>
        ) : (
          <button
            type="button"
            data-testid="sql-export-csv"
            disabled={!canRun}
            onClick={onDownloadCsv}
            className="inline-flex items-center gap-1.5 rounded-sm border border-border bg-surface px-2.5 py-1.5 text-xs font-medium text-ink-secondary transition-colors hover:border-border-strong hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:cursor-not-allowed disabled:opacity-50"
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
                d="M8 2.5v7.5m0 0L5.25 7.25M8 10l2.75-2.75"
                strokeLinecap="round"
                strokeLinejoin="round"
              />
              <path
                d="M2.5 11.5v1.25A1.25 1.25 0 003.75 14h8.5a1.25 1.25 0 001.25-1.25V11.5"
                strokeLinecap="round"
              />
            </svg>
            <span>Download CSV</span>
          </button>
        )}

        <button
          ref={closeButtonRef}
          type="button"
          data-testid="sql-workbench-close"
          onClick={onClose}
          aria-label="Close SQL Workbench"
          className="rounded-sm border border-border bg-surface p-1.5 text-ink-secondary transition-colors hover:bg-surface-muted hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
        >
          <svg
            className="h-4 w-4"
            viewBox="0 0 16 16"
            fill="none"
            stroke="currentColor"
            strokeWidth="1.75"
            aria-hidden="true"
          >
            <path d="M4 4l8 8M12 4l-8 8" strokeLinecap="round" />
          </svg>
        </button>
      </div>
    </header>
  );
}
