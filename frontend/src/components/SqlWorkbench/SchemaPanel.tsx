import { useEffect, useMemo, useState } from 'react';
import { quoteIdentIfNeeded } from './sqlUtils';
import { TypeIcon } from './TypeIcon';
import type {
  SqlSchemaColumn,
  SqlSchemaObject,
  SqlSchemaResponse,
  WorkingSetItem,
} from './types';

export interface SchemaPanelProps {
  schema: SqlSchemaResponse | null;
  loading: boolean;
  error: string | null;
  onRetry: () => void;
  workingSetKeys: Set<string>;
  onToggleWorkingSet: (item: WorkingSetItem) => void;
  onInsertText: (text: string) => void;
  onInsertSelectForTable: (obj: SqlSchemaObject) => void;
}

export function SchemaPanel({
  schema,
  loading,
  error,
  onRetry,
  workingSetKeys,
  onToggleWorkingSet,
  onInsertText,
  onInsertSelectForTable,
}: SchemaPanelProps) {
  const [filterText, setFilterText] = useState('');
  const [expandedTables, setExpandedTables] = useState<Set<string>>(new Set());

  // Expand the first object automatically when switching datasets so columns are immediately discoverable.
  useEffect(() => {
    setFilterText('');
    if (schema && schema.objects.length > 0) {
      const preferred =
        schema.objects.find((o) => o.name === 'vw_channel_funnel') ??
        schema.objects[0];
      setExpandedTables(new Set([preferred.name]));
    } else {
      setExpandedTables(new Set());
    }
  }, [schema]);

  const query = filterText.trim().toLowerCase();

  const { views, tables } = useMemo(() => {
    const objects = schema?.objects ?? [];
    const filtered = objects
      .map((obj) => {
        if (!query) return { obj, matchedColumns: obj.columns, matchedByName: false };
        const nameMatches = obj.name.toLowerCase().includes(query);
        const colMatches = obj.columns.filter(
          (col) =>
            col.name.toLowerCase().includes(query) ||
            col.dtype.toLowerCase().includes(query) ||
            col.role.toLowerCase().includes(query),
        );
        if (!nameMatches && colMatches.length === 0) return null;
        return {
          obj,
          matchedColumns: nameMatches ? obj.columns : colMatches,
          matchedByName: nameMatches,
        };
      })
      .filter((entry): entry is NonNullable<typeof entry> => entry !== null);

    // Contract orders governed vw_* views first, then base tables; group clearly in UI.
    const viewEntries = filtered.filter((e) => e.obj.kind === 'view');
    const tableEntries = filtered.filter((e) => e.obj.kind !== 'view');
    return { views: viewEntries, tables: tableEntries };
  }, [schema, query]);

  const toggleExpand = (name: string) => {
    setExpandedTables((prev) => {
      const next = new Set(prev);
      if (next.has(name)) {
        next.delete(name);
      } else {
        next.add(name);
      }
      return next;
    });
  };

  const renderObjectGroup = (
    heading: string,
    entries: {
      obj: SqlSchemaObject;
      matchedColumns: SqlSchemaColumn[];
      matchedByName: boolean;
    }[],
  ) => {
    if (entries.length === 0) return null;
    return (
      <div className="space-y-1">
        <div className="px-2 pt-2 text-[13px] font-semibold uppercase tracking-wide text-ink-muted">
          {heading} ({entries.length})
        </div>
        {entries.map(({ obj, matchedColumns }) => {
          const isExpanded = query.length > 0 || expandedTables.has(obj.name);
          const checkedCount = obj.columns.filter((col) =>
            workingSetKeys.has(`${obj.name}.${col.name}`),
          ).length;

          return (
            <div
              key={obj.name}
              data-testid={`schema-object-${obj.name}`}
              className="rounded-sm border border-transparent"
            >
              <div className="group flex items-center gap-1 rounded-sm px-1.5 py-1 hover:bg-surface-muted/70">
                <button
                  type="button"
                  onClick={() => toggleExpand(obj.name)}
                  aria-expanded={isExpanded}
                  aria-label={`${isExpanded ? 'Collapse' : 'Expand'} ${obj.name}`}
                  className="flex h-5 w-5 shrink-0 items-center justify-center rounded-sm text-ink-muted hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                >
                  <svg
                    className={`h-3 w-3 transition-transform ${
                      isExpanded ? 'rotate-90' : ''
                    }`}
                    viewBox="0 0 12 12"
                    fill="none"
                    stroke="currentColor"
                    strokeWidth="1.75"
                    aria-hidden="true"
                  >
                    <path
                      d="M4.5 2.5L8 6l-3.5 3.5"
                      strokeLinecap="round"
                      strokeLinejoin="round"
                    />
                  </svg>
                </button>

                <button
                  type="button"
                  onClick={() => onInsertText(quoteIdentIfNeeded(obj.name))}
                  title={`Insert ${obj.name} at cursor (${obj.kind}, ${obj.row_count.toLocaleString()} rows)`}
                  className="min-w-0 flex-1 truncate text-left font-mono text-xs font-medium text-ink hover:text-accent focus-visible:outline-none focus-visible:underline"
                >
                  {obj.name}
                </button>

                {checkedCount > 0 && (
                  <span
                    title={`${checkedCount} checked in working set`}
                    className="tabular-nums shrink-0 rounded-full bg-accent-subtle px-1.5 py-0.5 text-[13px] font-semibold leading-none text-accent-ink"
                  >
                    {checkedCount}
                  </span>
                )}

                <span className="tabular-nums shrink-0 font-mono text-[13px] text-ink-muted">
                  {obj.row_count.toLocaleString()}
                </span>
              </div>

              {isExpanded && (
                <div className="ml-4 mt-0.5 space-y-0.5 border-l border-border pl-2 pb-1">
                  <div className="flex items-center justify-between px-1 py-0.5">
                    <span className="text-[13px] text-ink-muted">
                      {matchedColumns.length}{' '}
                      {matchedColumns.length === 1 ? 'column' : 'columns'}
                    </span>
                    <button
                      type="button"
                      data-testid={`schema-insert-select-${obj.name}`}
                      onClick={() => onInsertSelectForTable(obj)}
                      className="rounded-sm px-1.5 py-0.5 text-[13px] font-medium text-accent-ink hover:bg-accent-subtle focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                    >
                      Insert SELECT
                    </button>
                  </div>

                  {matchedColumns.map((col) => {
                    const key = `${obj.name}.${col.name}`;
                    const checked = workingSetKeys.has(key);
                    return (
                      <div
                        key={key}
                        className={`flex items-center gap-1.5 rounded-sm px-1 py-0.5 text-xs transition-colors ${
                          checked
                            ? 'bg-accent-subtle/60'
                            : 'hover:bg-surface-muted/70'
                        }`}
                      >
                        <input
                          type="checkbox"
                          checked={checked}
                          data-testid={`schema-col-check-${obj.name}-${col.name}`}
                          aria-label={`Add ${obj.name}.${col.name} to working set`}
                          onChange={() =>
                            onToggleWorkingSet({
                              key,
                              table: obj.name,
                              column: col.name,
                              role: col.role,
                              dtype: col.dtype,
                            })
                          }
                          className="h-3.5 w-3.5 shrink-0 cursor-pointer rounded-sm border-border-strong accent-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                        />
                        <TypeIcon role={col.role} dtype={col.dtype} />
                        <button
                          type="button"
                          data-testid={`schema-col-insert-${obj.name}-${col.name}`}
                          onClick={() => onInsertText(quoteIdentIfNeeded(col.name))}
                          title={`Insert ${col.name} (${col.dtype}${col.nullable ? ', nullable' : ''})`}
                          className="min-w-0 flex-1 truncate text-left font-mono text-xs text-ink hover:text-accent focus-visible:outline-none focus-visible:underline"
                        >
                          {col.name}
                        </button>
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          );
        })}
      </div>
    );
  };

  return (
    <aside
      aria-label="Dataset schema explorer"
      data-testid="sql-schema-panel"
      className="flex h-full w-60 shrink-0 flex-col border-r border-border bg-surface-subtle lg:w-72"
    >
      <div className="border-b border-border p-2.5">
        <label htmlFor="sql-schema-filter" className="sr-only">
          Filter tables and columns
        </label>
        <div className="relative">
          <input
            id="sql-schema-filter"
            data-testid="sql-schema-filter"
            type="search"
            value={filterText}
            onChange={(e) => setFilterText(e.target.value)}
            placeholder="Filter tables or columns…"
            className="w-full rounded-sm border border-border bg-surface py-1.5 pl-7 pr-2.5 text-xs text-ink placeholder:text-ink-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
          />
          <svg
            className="pointer-events-none absolute left-2 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-ink-muted"
            viewBox="0 0 16 16"
            fill="none"
            stroke="currentColor"
            strokeWidth="1.6"
            aria-hidden="true"
          >
            <circle cx="7" cy="7" r="4.5" />
            <path d="M10.5 10.5L13.5 13.5" strokeLinecap="round" />
          </svg>
        </div>
        <p className="mt-1.5 text-[13px] text-ink-muted">
          Check columns for the working set; click any name to insert at cursor.
        </p>
      </div>

      <div className="flex-1 overflow-y-auto px-2 pb-3">
        {loading && (
          <div className="space-y-2 p-2" aria-busy="true">
            <div className="h-5 w-3/4 animate-pulse rounded-sm bg-surface-muted" />
            <div className="h-5 w-5/6 animate-pulse rounded-sm bg-surface-muted" />
            <div className="h-5 w-2/3 animate-pulse rounded-sm bg-surface-muted" />
            <div className="h-5 w-4/5 animate-pulse rounded-sm bg-surface-muted" />
          </div>
        )}

        {!loading && error && (
          <div
            role="alert"
            className="m-2 rounded-md border border-critical/30 bg-critical-subtle p-3 text-xs"
          >
            <p className="font-semibold text-critical">Could not load schema</p>
            <p className="mt-1 text-ink">{error}</p>
            <button
              type="button"
              onClick={onRetry}
              className="mt-2 rounded-sm border border-border bg-surface px-2 py-1 text-xs font-medium text-ink-secondary hover:border-border-strong hover:text-ink"
            >
              Retry
            </button>
          </div>
        )}

        {!loading && !error && schema && views.length === 0 && tables.length === 0 && (
          <p className="px-2 py-4 text-center text-xs text-ink-muted">
            {query
              ? `No tables or columns match "${filterText}".`
              : 'No tables or views found for this dataset.'}
          </p>
        )}

        {!loading && !error && schema && (
          <div className="space-y-2">
            {renderObjectGroup('Governed Views', views)}
            {renderObjectGroup(
              views.length > 0 ? 'Base Tables' : 'Tables',
              tables,
            )}
          </div>
        )}
      </div>
    </aside>
  );
}
