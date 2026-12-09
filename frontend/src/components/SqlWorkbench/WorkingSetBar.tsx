import {
  formatParamChipText,
  parseParamChipText,
  quoteIdentIfNeeded,
} from './sqlUtils';
import { TypeIcon } from './TypeIcon';
import type { WorkingSetItem } from './types';

export interface WorkingSetBarProps {
  workingSet: WorkingSetItem[];
  onInsertColumn: (text: string) => void;
  onRemoveColumn: (key: string) => void;
  onClearWorkingSet: () => void;
  onInsertSelect: () => void;
  hasSchema: boolean;
  /** Bound `?` parameter values sent in SqlQueryRequest.params. */
  params: unknown[];
  placeholderCount: number;
  onChangeParam: (index: number, value: unknown) => void;
  onAddParam: () => void;
  onRemoveParam: (index: number) => void;
  onClearParams: () => void;
  onInlineParams: () => void;
}

export function WorkingSetBar({
  workingSet,
  onInsertColumn,
  onRemoveColumn,
  onClearWorkingSet,
  onInsertSelect,
  hasSchema,
  params,
  placeholderCount,
  onChangeParam,
  onAddParam,
  onRemoveParam,
  onClearParams,
  onInlineParams,
}: WorkingSetBarProps) {
  const showParamsRow = params.length > 0 || placeholderCount > 0;
  const paramMismatch = params.length !== placeholderCount;

  // Detect duplicate column names across tables in working set so we qualify them cleanly.
  const nameCounts = new Map<string, number>();
  for (const item of workingSet) {
    nameCounts.set(item.column, (nameCounts.get(item.column) ?? 0) + 1);
  }

  return (
    <div className="shrink-0 divide-y divide-border border-b border-border bg-surface-subtle/70">
      {/* Working set column chip strip */}
      <div
        data-testid="sql-working-set-bar"
        className="flex flex-wrap items-center justify-between gap-2 px-3 py-2"
      >
        <div className="flex min-w-0 flex-1 flex-wrap items-center gap-1.5">
          <span className="text-[13px] font-semibold uppercase tracking-wide text-ink-muted">
            Working set
            {workingSet.length > 0 && (
              <span className="tabular-nums ml-1 font-mono text-accent-ink">
                ({workingSet.length})
              </span>
            )}
          </span>

          {workingSet.length === 0 ? (
            <span className="text-xs text-ink-muted">
              Check columns in the schema panel to pin them here and boost autocomplete.
            </span>
          ) : (
            workingSet.map((item) => {
              const duplicate = (nameCounts.get(item.column) ?? 0) > 1;
              const insertStr = duplicate
                ? `${quoteIdentIfNeeded(item.table)}.${quoteIdentIfNeeded(item.column)}`
                : quoteIdentIfNeeded(item.column);

              return (
                <span
                  key={item.key}
                  data-testid={`working-set-chip-${item.column}`}
                  className="inline-flex items-center gap-1 rounded-sm border border-accent/30 bg-surface px-1.5 py-0.5 text-xs shadow-card"
                >
                  <TypeIcon role={item.role} dtype={item.dtype} />
                  <button
                    type="button"
                    onClick={() => onInsertColumn(insertStr)}
                    title={`Insert ${insertStr} (${item.table}.${item.column})`}
                    className="font-mono text-xs font-medium text-ink hover:text-accent focus-visible:outline-none focus-visible:underline"
                  >
                    {duplicate ? `${item.table}.${item.column}` : item.column}
                  </button>
                  <button
                    type="button"
                    onClick={() => onRemoveColumn(item.key)}
                    aria-label={`Remove ${item.column} from working set`}
                    className="ml-0.5 rounded-sm p-0.5 text-ink-muted hover:bg-surface-muted hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                  >
                    <svg
                      className="h-3 w-3"
                      viewBox="0 0 12 12"
                      fill="none"
                      stroke="currentColor"
                      strokeWidth="1.75"
                      aria-hidden="true"
                    >
                      <path d="M3 3l6 6M9 3l-6 6" strokeLinecap="round" />
                    </svg>
                  </button>
                </span>
              );
            })
          )}
        </div>

        <div className="flex shrink-0 items-center gap-1.5">
          <button
            type="button"
            data-testid="sql-insert-select"
            disabled={!hasSchema}
            onClick={onInsertSelect}
            className="rounded-sm border border-accent/35 bg-accent-subtle px-2.5 py-1 text-xs font-medium text-accent-ink transition-colors hover:bg-accent hover:text-surface focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:cursor-not-allowed disabled:opacity-50"
          >
            Insert SELECT
          </button>
          {workingSet.length > 0 && (
            <button
              type="button"
              onClick={onClearWorkingSet}
              className="rounded-sm border border-border bg-surface px-2 py-1 text-xs font-medium text-ink-secondary transition-colors hover:border-border-strong hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
            >
              Clear
            </button>
          )}
        </div>
      </div>

      {/* Bound `?` parameter chips strip (Decision #1: editable chips + Inline parameters secondary action) */}
      {showParamsRow && (
        <div
          data-testid="sql-params-bar"
          className="flex flex-wrap items-center justify-between gap-2 bg-warning-subtle/40 px-3 py-1.5"
        >
          <div className="flex min-w-0 flex-1 flex-wrap items-center gap-1.5">
            <span className="text-[13px] font-semibold uppercase tracking-wide text-warning">
              Bound params ({params.length}
              {placeholderCount > 0 ? ` / ${placeholderCount} ?` : ''})
            </span>

            {params.map((val, idx) => (
              <span
                key={idx}
                data-testid={`sql-param-chip-${idx}`}
                className="inline-flex items-center gap-1 rounded-sm border border-warning/35 bg-surface px-1.5 py-0.5 font-mono text-xs"
              >
                <label className="inline-flex items-center gap-1">
                  <span className="font-semibold text-warning">?{idx + 1}</span>
                  <span className="text-ink-muted">=</span>
                  <input
                    type="text"
                    aria-label={`Parameter ${idx + 1}`}
                    value={formatParamChipText(val)}
                    onChange={(e) =>
                      onChangeParam(idx, parseParamChipText(e.target.value))
                    }
                    size={Math.max(6, Math.min(24, formatParamChipText(val).length + 1))}
                    className="bg-transparent font-mono text-xs text-ink focus:outline-none"
                  />
                </label>
                <button
                  type="button"
                  onClick={() => onRemoveParam(idx)}
                  aria-label={`Remove parameter ${idx + 1}`}
                  className="rounded-sm p-0.5 text-ink-muted hover:bg-surface-muted hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                >
                  <svg
                    className="h-3 w-3"
                    viewBox="0 0 12 12"
                    fill="none"
                    stroke="currentColor"
                    strokeWidth="1.75"
                    aria-hidden="true"
                  >
                    <path d="M3 3l6 6M9 3l-6 6" strokeLinecap="round" />
                  </svg>
                </button>
              </span>
            ))}

            {paramMismatch && (
              <span
                data-testid="sql-param-mismatch"
                role="status"
                className="text-xs font-medium text-warning"
              >
                {placeholderCount === 0
                  ? `Query has no ? placeholders (${params.length} extra bound ${params.length === 1 ? 'value' : 'values'}).`
                  : `Query expects ${placeholderCount} ${placeholderCount === 1 ? 'parameter' : 'parameters'} (have ${params.length}).`}
              </span>
            )}
          </div>

          <div className="flex shrink-0 items-center gap-1.5">
            {placeholderCount > params.length && (
              <button
                type="button"
                onClick={onAddParam}
                className="rounded-sm border border-border bg-surface px-2 py-0.5 text-xs font-medium text-ink-secondary hover:border-border-strong hover:text-ink"
              >
                + Add param
              </button>
            )}
            {params.length > 0 && placeholderCount > 0 && (
              <button
                type="button"
                data-testid="sql-inline-params"
                onClick={onInlineParams}
                title="Replace ? placeholders in the SQL editor with literal values"
                className="rounded-sm border border-border bg-surface px-2 py-0.5 text-xs font-medium text-ink-secondary transition-colors hover:border-border-strong hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
              >
                Inline parameters
              </button>
            )}
            {params.length > 0 && (
              <button
                type="button"
                data-testid="sql-clear-params"
                onClick={onClearParams}
                className="rounded-sm border border-border bg-surface px-2 py-0.5 text-xs font-medium text-ink-secondary hover:border-border-strong hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
              >
                Clear values
              </button>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
