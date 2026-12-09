import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  executeSqlQuery,
  exportSqlCsv,
  fetchSqlSchema,
  toSqlErrorState,
} from './api';
import { ErrorBanner } from './ErrorBanner';
import { ResultsGrid } from './ResultsGrid';
import { SchemaPanel } from './SchemaPanel';
import { SqlEditor, type SqlEditorHandle } from './SqlEditor';
import {
  buildSelectSkeleton,
  countSqlPlaceholders,
  defaultQueryForSchema,
  inlineSqlParameters,
} from './sqlUtils';
import type {
  Dataset,
  SqlErrorState,
  SqlQueryResponse,
  SqlSchemaObject,
  SqlSchemaResponse,
  SqlWorkbenchInitialQuery,
  WorkingSetItem,
} from './types';
import { WorkbenchHeader } from './WorkbenchHeader';
import { WorkingSetBar } from './WorkingSetBar';

export interface SqlWorkbenchInnerProps {
  titleId: string;
  datasets: Dataset[];
  initial: SqlWorkbenchInitialQuery;
  onClose: () => void;
  closeButtonRef: React.RefObject<HTMLButtonElement>;
  dataPopoverOpenRef: React.MutableRefObject<boolean>;
}

function isAbortError(err: unknown): boolean {
  return err instanceof DOMException && err.name === 'AbortError';
}

export default function SqlWorkbenchInner({
  titleId,
  datasets,
  initial,
  onClose,
  closeButtonRef,
  dataPopoverOpenRef,
}: SqlWorkbenchInnerProps) {
  const [activeDatasetId, setActiveDatasetId] = useState<string>(initial.dataset);
  const [schema, setSchema] = useState<SqlSchemaResponse | null>(null);
  const [schemaLoading, setSchemaLoading] = useState<boolean>(true);
  const [schemaError, setSchemaError] = useState<string | null>(null);
  const [schemaAttempt, setSchemaAttempt] = useState<number>(0);

  const [sql, setSql] = useState<string>(initial.sql ?? '');
  const [params, setParams] = useState<unknown[]>(
    initial.params ? [...initial.params] : [],
  );
  const [workingSet, setWorkingSet] = useState<WorkingSetItem[]>([]);
  const [limit, setLimit] = useState<number>(1000);

  const [result, setResult] = useState<SqlQueryResponse | null>(null);
  const [running, setRunning] = useState<boolean>(false);
  const [exporting, setExporting] = useState<boolean>(false);
  const [exportNotice, setExportNotice] = useState<string | null>(null);
  const [error, setError] = useState<SqlErrorState | null>(null);

  // Track whether the editor still needs a starter query once the schema arrives,
  // and remember the last auto-generated starter so dataset switches preserve user edits.
  const needsDefaultQueryRef = useRef<boolean>(!initial.sql?.trim());
  const lastDefaultSqlRef = useRef<string | null>(null);
  const editorRef = useRef<SqlEditorHandle>(null);
  const queryAbortRef = useRef<AbortController | null>(null);
  const exportAbortRef = useRef<AbortController | null>(null);

  // Focus the Close button once the lazy workbench mounts for predictable keyboard entry.
  useEffect(() => {
    closeButtonRef.current?.focus();
  }, [closeButtonRef]);

  // Keep latest values in refs so Ctrl+Enter in CodeMirror always executes fresh state.
  const latestStateRef = useRef({
    activeDatasetId,
    sql,
    params,
    limit,
    result,
  });
  latestStateRef.current = { activeDatasetId, sql, params, limit, result };

  // Abort in-flight query/export on unmount.
  useEffect(() => {
    return () => {
      queryAbortRef.current?.abort();
      exportAbortRef.current?.abort();
    };
  }, []);

  // Auto-clear export confirmation banner after a few seconds.
  useEffect(() => {
    if (!exportNotice) return;
    // A warning about missing rows stays long enough to read.
    const timer = window.setTimeout(() => setExportNotice(null), /cap/.test(exportNotice) ? 15000 : 4000);
    return () => window.clearTimeout(timer);
  }, [exportNotice]);

  // Fetch schema whenever the active dataset changes or retry is clicked.
  useEffect(() => {
    const controller = new AbortController();
    setSchemaLoading(true);
    setSchemaError(null);

    fetchSqlSchema(activeDatasetId, controller.signal)
      .then((res) => {
        if (controller.signal.aborted) return;
        setSchema(res);
        setSchemaLoading(false);
        if (needsDefaultQueryRef.current) {
          needsDefaultQueryRef.current = false;
          // SQL typed while the schema was loading is the user's: never overwrite it.
          const typed = latestStateRef.current.sql;
          if (!typed.trim() || typed === lastDefaultSqlRef.current) {
            const starter = defaultQueryForSchema(res);
            lastDefaultSqlRef.current = starter;
            setSql(starter);
          }
        }
      })
      .catch((err: unknown) => {
        if (isAbortError(err) || controller.signal.aborted) return;
        setSchema(null);
        setSchemaError(toSqlErrorState(err).message);
        setSchemaLoading(false);
      });

    return () => controller.abort();
  }, [activeDatasetId, schemaAttempt]);

  const handleSelectDataset = useCallback((nextDatasetId: string) => {
    queryAbortRef.current?.abort();
    queryAbortRef.current = null;
    exportAbortRef.current?.abort();
    exportAbortRef.current = null;
    setRunning(false);
    setExporting(false);

    const currentSql = latestStateRef.current.sql;
    const isUnchangedDefault =
      !currentSql.trim() || currentSql === lastDefaultSqlRef.current;
    needsDefaultQueryRef.current = isUnchangedDefault;

    setActiveDatasetId(nextDatasetId);
    setSchema(null);
    setWorkingSet([]);
    if (isUnchangedDefault) {
      setParams([]);
    }
    setResult(null);
    setError(null);
    setExportNotice(null);
  }, []);

  const workingSetKeys = useMemo(
    () => new Set(workingSet.map((item) => item.key)),
    [workingSet],
  );

  const placeholderCount = useMemo(() => countSqlPlaceholders(sql), [sql]);

  const handleToggleWorkingSet = useCallback((item: WorkingSetItem) => {
    setWorkingSet((prev) => {
      if (prev.some((existing) => existing.key === item.key)) {
        return prev.filter((existing) => existing.key !== item.key);
      }
      return [...prev, item];
    });
  }, []);

  const handleRemoveWorkingSet = useCallback((key: string) => {
    setWorkingSet((prev) => prev.filter((item) => item.key !== key));
  }, []);

  const handleClearWorkingSet = useCallback(() => {
    setWorkingSet([]);
  }, []);

  const handleInsertText = useCallback((text: string) => {
    editorRef.current?.insertAtCursor(text);
  }, []);

  const handleInsertSelectForTable = useCallback(
    (obj: SqlSchemaObject) => {
      const skeleton = buildSelectSkeleton(obj.name, workingSet, obj.columns);
      setSql(skeleton);
      setParams([]);
      setError(null);
      editorRef.current?.replaceAll(skeleton);
    },
    [workingSet],
  );

  const handleInsertSelectFromBar = useCallback(() => {
    if (!schema || schema.objects.length === 0) return;
    const targetName =
      workingSet.length > 0 ? workingSet[0].table : schema.objects[0].name;
    const targetObj =
      schema.objects.find((o) => o.name === targetName) ?? schema.objects[0];
    const skeleton = buildSelectSkeleton(
      targetObj.name,
      workingSet,
      targetObj.columns,
    );
    setSql(skeleton);
    setParams([]);
    setError(null);
    editorRef.current?.replaceAll(skeleton);
  }, [schema, workingSet]);

  const handleChangeParam = useCallback((index: number, value: unknown) => {
    setParams((prev) => prev.map((item, idx) => (idx === index ? value : item)));
  }, []);

  const handleAddParam = useCallback(() => {
    setParams((prev) => [...prev, '']);
  }, []);

  const handleRemoveParam = useCallback((index: number) => {
    setParams((prev) => prev.filter((_, idx) => idx !== index));
  }, []);

  const handleClearParams = useCallback(() => {
    setParams([]);
  }, []);

  const handleInlineParams = useCallback(() => {
    const inlined = inlineSqlParameters(sql, params);
    setSql(inlined);
    setParams([]);
    setError(null);
    editorRef.current?.replaceAll(inlined);
  }, [sql, params]);

  const handleRun = useCallback(async () => {
    const current = latestStateRef.current;
    if (!current.sql.trim()) return;

    queryAbortRef.current?.abort();
    const controller = new AbortController();
    queryAbortRef.current = controller;

    setRunning(true);
    setError(null);

    try {
      const res = await executeSqlQuery(
        {
          dataset: current.activeDatasetId,
          sql: current.sql,
          params: current.params.length > 0 ? current.params : undefined,
          limit: current.limit,
        },
        controller.signal,
      );
      if (controller.signal.aborted) return;
      setResult(res);
    } catch (err: unknown) {
      if (isAbortError(err) || controller.signal.aborted) return;
      setResult(null);
      setError(toSqlErrorState(err));
    } finally {
      if (queryAbortRef.current === controller) {
        queryAbortRef.current = null;
        setRunning(false);
      }
    }
  }, []);

  const handleCancelExport = useCallback(() => {
    exportAbortRef.current?.abort();
    exportAbortRef.current = null;
    setExporting(false);
    setExportNotice('CSV export cancelled');
  }, []);

  const handleDownloadCsv = useCallback(async () => {
    const current = latestStateRef.current;
    if (!current.sql.trim()) return;

    exportAbortRef.current?.abort();
    const controller = new AbortController();
    exportAbortRef.current = controller;

    setExporting(true);
    setError(null);
    setExportNotice(null);

    try {
      const outcome = await exportSqlCsv(
        {
          dataset: current.activeDatasetId,
          sql: current.sql,
          params: current.params.length > 0 ? current.params : undefined,
        },
        current.result,
        controller.signal,
      );
      if (controller.signal.aborted) return;
      const capNote = !outcome.truncated
        ? ''
        : outcome.capInferred
          ? ', may have been capped, so rows could be missing'
          : ', stopped at the export cap, so rows are missing';
      const countSuffix =
        typeof outcome.rowCount === 'number'
          ? ` (${outcome.rowCount.toLocaleString()} rows${capNote})`
          : outcome.truncated === false
            ? ''
            : ' (row count unavailable: the file may have been capped at 1,000,000 rows)';
      setExportNotice(`Downloaded ${outcome.filename}${countSuffix}`);
    } catch (err: unknown) {
      if (isAbortError(err) || controller.signal.aborted) return;
      setError(toSqlErrorState(err));
    } finally {
      if (exportAbortRef.current === controller) {
        exportAbortRef.current = null;
        setExporting(false);
      }
    }
  }, []);

  const handleJumpToLocation = useCallback((line: number, column: number) => {
    editorRef.current?.jumpToLocation(line, column);
  }, []);

  return (
    <div className="flex h-full flex-col overflow-hidden bg-surface text-ink">
      <WorkbenchHeader
        titleId={titleId}
        datasets={datasets}
        activeDatasetId={activeDatasetId}
        schema={schema}
        limit={limit}
        running={running}
        exporting={exporting}
        canRun={sql.trim().length > 0}
        onSelectDataset={handleSelectDataset}
        onChangeLimit={setLimit}
        onRun={() => void handleRun()}
        onDownloadCsv={() => void handleDownloadCsv()}
        onCancelExport={handleCancelExport}
        onClose={onClose}
        closeButtonRef={closeButtonRef}
        dataPopoverOpenRef={dataPopoverOpenRef}
      />

      {/* Trace origin banner when launched from SQL Inspector */}
      {initial.label && (
        <div
          data-testid="sql-trace-origin"
          className="flex shrink-0 items-center justify-between gap-2 border-b border-border bg-accent-subtle/50 px-4 py-1 text-[13px] text-accent-ink"
        >
          <span className="truncate">
            Loaded from SQL Inspector: <strong>{initial.label}</strong>
          </span>
          <span className="shrink-0 font-mono text-ink-muted">
            Read-only sandbox
          </span>
        </div>
      )}

      {/* Three-part body: Left schema explorer | Center editor + results grid */}
      <div className="flex min-h-0 flex-1 overflow-hidden">
        <SchemaPanel
          schema={schema}
          loading={schemaLoading}
          error={schemaError}
          onRetry={() => setSchemaAttempt((n) => n + 1)}
          workingSetKeys={workingSetKeys}
          onToggleWorkingSet={handleToggleWorkingSet}
          onInsertText={handleInsertText}
          onInsertSelectForTable={handleInsertSelectForTable}
        />

        <div className="flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden">
          <WorkingSetBar
            workingSet={workingSet}
            onInsertColumn={handleInsertText}
            onRemoveColumn={handleRemoveWorkingSet}
            onClearWorkingSet={handleClearWorkingSet}
            onInsertSelect={handleInsertSelectFromBar}
            hasSchema={Boolean(schema && schema.objects.length > 0)}
            params={params}
            placeholderCount={placeholderCount}
            onChangeParam={handleChangeParam}
            onAddParam={handleAddParam}
            onRemoveParam={handleRemoveParam}
            onClearParams={handleClearParams}
            onInlineParams={handleInlineParams}
          />

          <SqlEditor
            ref={editorRef}
            value={sql}
            onChange={setSql}
            onRun={() => void handleRun()}
            schema={schema}
            workingSet={workingSet}
            errorLine={error?.line}
            errorColumn={error?.column}
          />

          {error && (
            <ErrorBanner
              error={error}
              onJumpToLocation={handleJumpToLocation}
              onDismiss={() => setError(null)}
            />
          )}

          <ResultsGrid
            result={result}
            running={running}
            exportNotice={exportNotice}
          />
        </div>
      </div>
    </div>
  );
}
