import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type KeyboardEvent as ReactKeyboardEvent,
  type MouseEvent as ReactMouseEvent,
} from 'react';
import { useAnnounce } from '../../state/announce';
import { TypeIcon } from './TypeIcon';
import type { SqlQueryResponse, SqlResultColumn } from './types';

export interface ResultsGridProps {
  result: SqlQueryResponse | null;
  running: boolean;
  exportNotice: string | null;
}

type SortDirection = 'asc' | 'desc';

interface SortState {
  columnIndex: number;
  direction: SortDirection;
}

const PAGE_SIZE_OPTIONS = [100, 250, 500] as const;
const MIN_COL_WIDTH = 72;
const MAX_COL_WIDTH = 640;
const KEY_RESIZE_STEP = 16;
const INTEGER_FORMATTER = new Intl.NumberFormat('en-US', {
  maximumFractionDigits: 0,
});

function computeColumnFractionDigits(
  rows: unknown[][],
  colIdx: number,
  col: SqlResultColumn,
): number | null {
  if (col.role !== 'numeric') return null;
  let maxDecimals = 0;
  let hasFraction = false;
  const sampleLimit = Math.min(rows.length, 200);
  for (let i = 0; i < sampleLimit; i += 1) {
    const val = rows[i]?.[colIdx];
    if (typeof val !== 'number' || !Number.isFinite(val)) continue;
    const abs = Math.abs(val);
    if (abs > 0 && abs < 1e-4) continue;
    if (!Number.isInteger(val)) {
      hasFraction = true;
      const parts = String(val).split('.');
      if (parts[1]) {
        maxDecimals = Math.max(maxDecimals, Math.min(4, parts[1].length));
      }
    }
  }
  return hasFraction ? Math.max(2, maxDecimals) : 0;
}

function formatNumericValue(num: number, fixedDecimals: number | null): string {
  const abs = Math.abs(num);
  // Never round non-zero tiny values (e.g. p-values like 6.56e-19) down to "0".
  if (abs > 0 && abs < 1e-4) {
    return num.toExponential(2);
  }
  if (abs >= 1e12) {
    return num.toPrecision(4);
  }
  if (fixedDecimals === 0 && Number.isInteger(num)) {
    return INTEGER_FORMATTER.format(num);
  }
  const digits = fixedDecimals ?? 2;
  return num.toLocaleString('en-US', {
    minimumFractionDigits: digits,
    maximumFractionDigits: Math.max(digits, 6),
  });
}

function defaultColWidth(col: SqlResultColumn): number {
  const headerEstimate = col.name.length * 8 + 68;
  if (col.role === 'numeric' || col.role === 'id') {
    return Math.max(110, Math.min(200, headerEstimate));
  }
  if (col.role === 'date') {
    return Math.max(130, Math.min(220, headerEstimate));
  }
  if (col.role === 'boolean') {
    return Math.max(100, Math.min(160, headerEstimate));
  }
  return Math.max(140, Math.min(260, headerEstimate));
}

function formatCellValue(
  value: unknown,
  col: SqlResultColumn,
  fixedDecimals: number | null,
): { text: string; isNull: boolean; alignRight: boolean; mono: boolean } {
  if (value === null || value === undefined) {
    return { text: 'NULL', isNull: true, alignRight: col.role === 'numeric' || col.role === 'id', mono: true };
  }

  if (col.role === 'boolean' || typeof value === 'boolean') {
    return {
      text: String(value),
      isNull: false,
      alignRight: false,
      mono: true,
    };
  }

  if (col.role === 'id') {
    return {
      text: String(value),
      isNull: false,
      alignRight: typeof value === 'number',
      mono: true,
    };
  }

  if (col.role === 'numeric' || typeof value === 'number') {
    const num = typeof value === 'number' ? value : Number(value);
    if (Number.isFinite(num)) {
      return {
        text: formatNumericValue(num, fixedDecimals),
        isNull: false,
        alignRight: true,
        mono: true,
      };
    }
    return { text: String(value), isNull: false, alignRight: true, mono: true };
  }

  if (col.role === 'date') {
    const str = String(value);
    return { text: str, isNull: false, alignRight: false, mono: true };
  }

  return {
    text: typeof value === 'string' ? value : JSON.stringify(value),
    isNull: false,
    alignRight: false,
    mono: false,
  };
}

function compareCells(
  a: unknown,
  b: unknown,
  role: SqlResultColumn['role'],
): number {
  const aNull = a === null || a === undefined;
  const bNull = b === null || b === undefined;
  if (aNull && bNull) return 0;
  if (aNull) return 1;
  if (bNull) return -1;

  if (
    role === 'numeric' ||
    role === 'id' ||
    (typeof a === 'number' && typeof b === 'number')
  ) {
    const na = typeof a === 'number' ? a : Number(a);
    const nb = typeof b === 'number' ? b : Number(b);
    if (Number.isFinite(na) && Number.isFinite(nb)) {
      return na - nb;
    }
  }

  if (typeof a === 'boolean' && typeof b === 'boolean') {
    return Number(a) - Number(b);
  }

  return String(a).localeCompare(String(b), undefined, {
    numeric: true,
    sensitivity: 'base',
  });
}

export function ResultsGrid({
  result,
  running,
  exportNotice,
}: ResultsGridProps) {
  const [sort, setSort] = useState<SortState | null>(null);
  const [pageSize, setPageSize] = useState<number>(100);
  const [page, setPage] = useState<number>(0);
  const [colWidths, setColWidths] = useState<Record<number, number>>({});
  useAnnounce(
    result
      ? `Query returned ${result.row_count.toLocaleString()} ${result.row_count === 1 ? 'row' : 'rows'}${result.truncated ? ', truncated' : ''}.`
      : null,
    result,
  );

  // Reset sorting, page, and column widths when a new query result arrives.
  useEffect(() => {
    setSort(null);
    setPage(0);
    if (!result) {
      setColWidths({});
      return;
    }
    const nextWidths: Record<number, number> = {};
    result.columns.forEach((col, idx) => {
      nextWidths[idx] = defaultColWidth(col);
    });
    setColWidths(nextWidths);
  }, [result]);

  const resizeRef = useRef<{
    colIdx: number;
    startX: number;
    startWidth: number;
  } | null>(null);

  const handleResizeStart = useCallback(
    (colIdx: number, event: ReactMouseEvent<HTMLDivElement>) => {
      event.preventDefault();
      event.stopPropagation();
      const startWidth =
        colWidths[colIdx] ??
        (result ? defaultColWidth(result.columns[colIdx]) : 140);
      resizeRef.current = {
        colIdx,
        startX: event.clientX,
        startWidth,
      };

      const onMouseMove = (moveEvent: MouseEvent) => {
        const active = resizeRef.current;
        if (!active) return;
        const delta = moveEvent.clientX - active.startX;
        const next = Math.max(MIN_COL_WIDTH, Math.min(MAX_COL_WIDTH, active.startWidth + delta));
        setColWidths((prev) => ({ ...prev, [active.colIdx]: next }));
      };

      const onMouseUp = () => {
        resizeRef.current = null;
        window.removeEventListener('mousemove', onMouseMove);
        window.removeEventListener('mouseup', onMouseUp);
      };

      window.addEventListener('mousemove', onMouseMove);
      window.addEventListener('mouseup', onMouseUp);
    },
    [colWidths, result],
  );

  // Keyboard resizing: arrows move the edge 16 px (Shift: 64 px), Home/End hit the limits and
  // Enter restores the default width.
  const handleResizeKeyDown = (colIdx: number, event: ReactKeyboardEvent<HTMLDivElement>) => {
    if (!result) return;
    const current = colWidths[colIdx] ?? defaultColWidth(result.columns[colIdx]);
    const step = event.shiftKey ? KEY_RESIZE_STEP * 4 : KEY_RESIZE_STEP;
    let next: number | null = null;
    if (event.key === 'ArrowRight') next = current + step;
    else if (event.key === 'ArrowLeft') next = current - step;
    else if (event.key === 'Home') next = MIN_COL_WIDTH;
    else if (event.key === 'End') next = MAX_COL_WIDTH;
    else if (event.key === 'Enter') next = defaultColWidth(result.columns[colIdx]);
    if (next === null) return;
    event.preventDefault();
    const clamped = Math.max(MIN_COL_WIDTH, Math.min(MAX_COL_WIDTH, next));
    setColWidths((prev) => ({ ...prev, [colIdx]: clamped }));
  };

  const toggleSort = (colIdx: number) => {
    setPage(0);
    setSort((prev) => {
      if (!prev || prev.columnIndex !== colIdx) {
        return { columnIndex: colIdx, direction: 'asc' };
      }
      if (prev.direction === 'asc') {
        return { columnIndex: colIdx, direction: 'desc' };
      }
      return null;
    });
  };

  const sortedRows = useMemo(() => {
    if (!result) return [];
    if (!sort) return result.rows;
    const col = result.columns[sort.columnIndex];
    if (!col) return result.rows;
    const dir = sort.direction === 'asc' ? 1 : -1;
    const indexed = result.rows.map((row, idx) => ({ row, idx }));
    indexed.sort((a, b) => {
      const aVal = a.row[sort.columnIndex];
      const bVal = b.row[sort.columnIndex];
      const aNull = aVal === null || aVal === undefined;
      const bNull = bVal === null || bVal === undefined;
      if (aNull && bNull) return a.idx - b.idx;
      if (aNull) return 1; // Always sort NULLs last regardless of asc/desc
      if (bNull) return -1;
      const cmp = compareCells(aVal, bVal, col.role);
      return cmp !== 0 ? cmp * dir : a.idx - b.idx;
    });
    return indexed.map((item) => item.row);
  }, [result, sort]);

  const columnDecimals = useMemo(() => {
    if (!result) return [];
    return result.columns.map((col, idx) =>
      computeColumnFractionDigits(result.rows, idx, col),
    );
  }, [result]);

  const totalRows = sortedRows.length;
  const totalPages = Math.max(1, Math.ceil(totalRows / pageSize));
  const safePage = Math.min(page, totalPages - 1);
  const startRow = safePage * pageSize;
  const visibleRows = useMemo(
    () => sortedRows.slice(startRow, startRow + pageSize),
    [sortedRows, startRow, pageSize],
  );

  return (
    <div
      data-testid="sql-results-section"
      className="flex min-h-0 flex-1 flex-col bg-surface"
    >
      {/* Table viewport */}
      <div className="relative min-h-0 flex-1 overflow-auto">
        {running && !result && (
          <div className="flex h-full items-center justify-center p-6 text-xs text-ink-muted">
            Executing query in DuckDB…
          </div>
        )}

        {!running && !result && (
          <div className="flex h-full flex-col items-center justify-center gap-1.5 p-6 text-center">
            <p className="text-xs font-medium text-ink-secondary">
              Run a query to inspect results
            </p>
            <p className="text-xs text-ink-muted">
              Press{' '}
              <kbd className="rounded-sm border border-border bg-surface-subtle px-1.5 py-0.5 font-mono text-[13px] text-ink">
                Ctrl+Enter
              </kbd>{' '}
              or click <strong>Run</strong>. Results are read-only and sortable.
            </p>
          </div>
        )}

        {result && (
          <table
            data-testid="sql-results-table"
            className="w-max min-w-full border-collapse text-left text-xs"
          >
            <thead className="sticky top-0 z-20 bg-surface-subtle shadow-[0_1px_0_0_rgb(var(--sl-border))]">
              <tr>
                <th
                  scope="col"
                  className="sticky left-0 z-30 w-12 border-r border-border bg-surface-subtle px-2.5 py-2 text-right font-mono text-[13px] font-semibold text-ink-muted"
                >
                  #
                </th>
                {result.columns.map((col, colIdx) => {
                  const width = colWidths[colIdx] ?? defaultColWidth(col);
                  const isSorted = sort?.columnIndex === colIdx;
                  const ariaSort = isSorted
                    ? sort.direction === 'asc'
                      ? 'ascending'
                      : 'descending'
                    : 'none';

                  return (
                    <th
                      key={`${col.name}-${colIdx}`}
                      scope="col"
                      aria-sort={ariaSort}
                      style={{ width: `${width}px`, minWidth: `${width}px`, maxWidth: `${width}px` }}
                      className="relative select-none border-r border-border bg-surface-subtle p-0 font-medium text-ink"
                    >
                      <button
                        type="button"
                        data-testid={`sql-col-header-${col.name}`}
                        onClick={() => toggleSort(colIdx)}
                        title={`Sort by ${col.name} (${col.dtype})`}
                        className="flex w-full items-center gap-1.5 px-2.5 py-2 pr-4 text-left transition-colors hover:bg-surface-muted/70 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-accent"
                      >
                        <TypeIcon role={col.role} dtype={col.dtype} />
                        <span className="min-w-0 flex-1 truncate font-mono text-xs font-semibold text-ink">
                          {col.name}
                        </span>
                        {isSorted && (
                          <span
                            aria-hidden="true"
                            className="shrink-0 font-mono text-[13px] font-bold text-accent"
                          >
                            {sort.direction === 'asc' ? '↑' : '↓'}
                          </span>
                        )}
                      </button>

                      {/* Column resize handle */}
                      <div
                        role="separator"
                        aria-orientation="vertical"
                        aria-label={`Resize column ${col.name}`}
                        aria-valuemin={MIN_COL_WIDTH}
                        aria-valuemax={MAX_COL_WIDTH}
                        aria-valuenow={Math.round(width)}
                        aria-valuetext={`${Math.round(width)} pixels wide`}
                        tabIndex={0}
                        data-testid={`sql-col-resize-${col.name}`}
                        title="Drag, or use the arrow keys, to resize. Enter resets."
                        onMouseDown={(e) => handleResizeStart(colIdx, e)}
                        onKeyDown={(e) => handleResizeKeyDown(colIdx, e)}
                        className="absolute right-0 top-0 h-full w-1.5 cursor-col-resize hover:bg-accent/50 focus-visible:bg-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                      />
                    </th>
                  );
                })}
              </tr>
            </thead>
            <tbody className="divide-y divide-border/70">
              {visibleRows.length === 0 ? (
                <tr>
                  <td
                    colSpan={result.columns.length + 1}
                    className="px-4 py-8 text-center text-xs text-ink-muted"
                  >
                    Query returned 0 rows.
                  </td>
                </tr>
              ) : (
                visibleRows.map((row, rowOffset) => {
                  const rowNum = startRow + rowOffset + 1;
                  return (
                    <tr
                      key={rowNum}
                      data-testid="sql-result-row"
                      className="odd:bg-surface even:bg-surface-subtle/40 hover:bg-accent-subtle/30"
                    >
                      <td className="tabular-nums sticky left-0 z-10 border-r border-border bg-inherit px-2.5 py-1.5 text-right font-mono text-[13px] text-ink-muted">
                        {rowNum.toLocaleString()}
                      </td>
                      {result.columns.map((col, colIdx) => {
                        const width = colWidths[colIdx] ?? defaultColWidth(col);
                        const cell = formatCellValue(
                          row[colIdx],
                          col,
                          columnDecimals[colIdx] ?? null,
                        );
                        return (
                          <td
                            key={colIdx}
                            style={{ width: `${width}px`, minWidth: `${width}px`, maxWidth: `${width}px` }}
                            title={cell.isNull ? 'NULL' : cell.text}
                            className={`truncate border-r border-border/60 px-2.5 py-1.5 text-xs ${
                              cell.alignRight ? 'text-right tabular-nums' : 'text-left'
                            } ${cell.mono ? 'font-mono' : 'font-sans'} ${
                              cell.isNull ? 'italic text-ink-muted/75' : 'text-ink'
                            }`}
                          >
                            {cell.text}
                          </td>
                        );
                      })}
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        )}
      </div>

      {/* Status bar */}
      <footer
        data-testid="sql-results-status"
        className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-t border-border bg-surface-subtle px-4 py-1.5 text-xs text-ink-secondary"
      >
        <div className="flex flex-wrap items-center gap-2.5">
          {result ? (
            <>
              <span className="tabular-nums font-medium text-ink">
                {result.row_count.toLocaleString()}{' '}
                {result.row_count === 1 ? 'row' : 'rows'}
              </span>
              <span className="tabular-nums font-mono text-[13px] text-ink-muted">
                {result.columns.length}{' '}
                {result.columns.length === 1 ? 'col' : 'cols'}
              </span>
              {result.truncated && (
                <span
                  data-testid="sql-truncated-badge"
                  title={
                    result.row_count < result.limit
                      ? `Display response hit the 32 MB size cap (${result.row_count.toLocaleString()} of ${result.limit.toLocaleString()} max rows shown). Use Download CSV for the full export.`
                      : `Display capped at ${result.limit.toLocaleString()} rows. Use Download CSV to export up to 1,000,000 rows.`
                  }
                  className="rounded-sm border border-warning/35 bg-warning-subtle px-1.5 py-0.5 text-[13px] font-semibold text-warning"
                >
                  {result.row_count < result.limit
                    ? 'Truncated (32 MB cap)'
                    : `Truncated at ${result.limit.toLocaleString()}`}
                </span>
              )}
              <span className="tabular-nums font-mono text-[13px] text-ink-muted">
                {result.elapsed_ms.toFixed(1)} ms
              </span>
              {sort && result.columns[sort.columnIndex] && (
                <span className="text-[13px] text-ink-muted">
                  Sorted by{' '}
                  <code className="font-mono text-ink">
                    {result.columns[sort.columnIndex].name}
                  </code>{' '}
                  ({sort.direction})
                </span>
              )}
            </>
          ) : (
            <span className="text-ink-muted">
              {running ? 'Running query…' : 'Ready · Read-only DuckDB'}
            </span>
          )}

          {exportNotice && (
            <span
              role="status"
              data-testid="sql-export-status"
              className="rounded-sm bg-signal-subtle px-1.5 py-0.5 text-[13px] font-medium text-signal"
            >
              {exportNotice}
            </span>
          )}
        </div>

        {/* Client-side pagination controls when rows exceed page size */}
        {result && totalRows > PAGE_SIZE_OPTIONS[0] && (
          <div className="flex items-center gap-2">
            <span className="tabular-nums text-[13px] text-ink-muted">
              Rows {(startRow + 1).toLocaleString()}–
              {Math.min(startRow + pageSize, totalRows).toLocaleString()} of{' '}
              {totalRows.toLocaleString()}
            </span>
            <select
              aria-label="Rows per page"
              value={pageSize}
              onChange={(e) => {
                setPageSize(Number(e.target.value));
                setPage(0);
              }}
              className="rounded-sm border border-border bg-surface px-1.5 py-0.5 font-mono text-[13px] text-ink"
            >
              {PAGE_SIZE_OPTIONS.map((size) => (
                <option key={size} value={size}>
                  {size} / page
                </option>
              ))}
            </select>
            <div className="inline-flex items-center gap-1">
              <button
                type="button"
                disabled={safePage === 0}
                onClick={() => setPage((p) => Math.max(0, p - 1))}
                className="rounded-sm border border-border bg-surface px-2 py-0.5 text-[13px] font-medium text-ink-secondary hover:border-border-strong hover:text-ink disabled:cursor-not-allowed disabled:opacity-40"
              >
                Prev
              </button>
              <span className="tabular-nums px-1 font-mono text-[13px] text-ink-muted">
                {safePage + 1}/{totalPages}
              </span>
              <button
                type="button"
                disabled={safePage >= totalPages - 1}
                onClick={() => setPage((p) => Math.min(totalPages - 1, p + 1))}
                className="rounded-sm border border-border bg-surface px-2 py-0.5 text-[13px] font-medium text-ink-secondary hover:border-border-strong hover:text-ink disabled:cursor-not-allowed disabled:opacity-40"
              >
                Next
              </button>
            </div>
          </div>
        )}
      </footer>
    </div>
  );
}
