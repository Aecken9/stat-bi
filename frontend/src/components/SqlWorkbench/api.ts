import { ApiError, get, isUsingMocks, post } from '../../api/client';
import {
  buildCsvBlob,
  countSqlPlaceholders,
  makeCsvFilename,
  offsetToLineCol,
  triggerBlobDownload,
} from './sqlUtils';
import type {
  ErrorDetail,
  ErrorResponse,
  SqlErrorState,
  SqlExportRequest,
  SqlQueryRequest,
  SqlQueryResponse,
  SqlSchemaResponse,
} from './types';

export class SqlApiError extends Error {
  readonly status: number;
  readonly code: SqlErrorState['code'];
  readonly line: number | null;
  readonly column: number | null;
  readonly isBusy: boolean;

  constructor(
    status: number,
    code: SqlErrorState['code'],
    message: string,
    line?: number | null,
    column?: number | null,
    isBusy = false,
  ) {
    super(message);
    this.name = 'SqlApiError';
    this.status = status;
    this.code = code;
    this.line = line ?? null;
    this.column = column ?? null;
    this.isBusy = isBusy;
  }
}

function buildApiUrl(path: string): string {
  const baseUrl = (import.meta.env.VITE_API_BASE_URL ?? '').replace(/\/+$/, '');
  const normalizedPath = path.startsWith('/') ? path : `/${path}`;
  return `${baseUrl}${normalizedPath}`;
}

async function parseSqlErrorResponse(
  res: Response,
  elapsedMs?: number,
): Promise<SqlApiError> {
  try {
    const data = (await res.json()) as Partial<ErrorResponse> & {
      detail?: unknown;
    };
    const errDetail = data.error as Partial<ErrorDetail> | undefined;
    const code = (errDetail?.code ?? 'http_error') as SqlErrorState['code'];
    const detailMessage =
      typeof data.detail === 'string'
        ? data.detail
        : Array.isArray(data.detail)
          ? data.detail
              .map((entry) =>
                entry &&
                typeof entry === 'object' &&
                'msg' in entry &&
                typeof entry.msg === 'string'
                  ? entry.msg
                  : null,
              )
              .filter((msg): msg is string => msg !== null)
              .join('; ') || undefined
          : undefined;
    const message =
      errDetail?.message ?? detailMessage ?? res.statusText ?? 'SQL request failed.';
    const isBusy =
      (code === 'sql_timeout' || res.status === 408) &&
      ((typeof elapsedMs === 'number' && elapsedMs < 1500) ||
        /\bbusy\b|too many|concurrent|another query|in use/i.test(message));
    return new SqlApiError(
      res.status,
      code,
      message,
      errDetail?.line ?? null,
      errDetail?.column ?? null,
      isBusy,
    );
  } catch (err) {
    if (err instanceof DOMException && err.name === 'AbortError') throw err;
    const isBusy =
      res.status === 408 && typeof elapsedMs === 'number' && elapsedMs < 1500;
    return new SqlApiError(
      res.status,
      res.status === 408 ? 'sql_timeout' : 'http_error',
      res.statusText || `SQL request failed (HTTP ${res.status}).`,
      null,
      null,
      isBusy,
    );
  }
}

export function toSqlErrorState(err: unknown): SqlErrorState {
  if (err instanceof SqlApiError) {
    return {
      code: err.code,
      message: err.message,
      line: err.line,
      column: err.column,
      isBusy: err.isBusy,
    };
  }
  if (err instanceof ApiError) {
    return {
      code: err.code as SqlErrorState['code'],
      message: err.message,
    };
  }
  if (err instanceof TypeError) {
    return {
      code: 'network_error',
      message: 'Could not reach the StatLens API. Check that the backend is running, then retry.',
    };
  }
  return {
    code: 'http_error',
    message: err instanceof Error ? err.message : 'Unexpected error while running SQL.',
  };
}

const FORBIDDEN_LEADING_KEYWORDS = new Set([
  'ALTER',
  'ATTACH',
  'BEGIN',
  'CALL',
  'CHECKPOINT',
  'COMMIT',
  'COPY',
  'CREATE',
  'DELETE',
  'DETACH',
  'DROP',
  'EXECUTE',
  'EXPORT',
  'FORCE',
  'GRANT',
  'IMPORT',
  'INSERT',
  'INSTALL',
  'LOAD',
  'MERGE',
  'PRAGMA',
  'PREPARE',
  'RESET',
  'REVOKE',
  'ROLLBACK',
  'SET',
  'SUMMARIZE',
  'TRUNCATE',
  'UPDATE',
  'VACUUM',
]);

const ALLOWED_LEADING_KEYWORDS = new Set([
  'SELECT',
  'WITH',
  'DESCRIBE',
  'DESC',
  'SHOW',
  'EXPLAIN',
]);

const FORBIDDEN_CALL_PATTERN =
  /\b(read_csv(?:_auto)?|read_parquet|read_json(?:_auto|_objects|_objects_auto)?|read_ndjson(?:_auto|_objects)?|read_text|read_blob|read_xlsx|sniff_csv|glob|getenv|current_setting|which_secret|load_aws_credentials|http_get|http_post|sql_auto_complete|st_read|pragma_database_list|pragma_database_size|duckdb_\w+)\s*\(/i;

/**
 * Client-side mock validator used ONLY when `VITE_USE_MOCKS=1` so the mock-mode
 * walkthrough can demonstrate `sql_forbidden`, `sql_syntax_error` (with 1-based
 * line/column), and parameter count errors without a live DuckDB server.
 */
function validateMockSql(sql: string, params?: unknown[] | null): void {
  // Scan comments, quotes, parentheses, and semicolons for syntax & multi-statement checks.
  let i = 0;
  const n = sql.length;
  let firstCodeOffset = -1;
  let sawSemicolon = false;
  let parenDepth = 0;
  const openParenOffsets: number[] = [];
  let strippedForScan = '';

  while (i < n) {
    const ch = sql[i];
    const next = i + 1 < n ? sql[i + 1] : '';

    if (/\s/.test(ch)) {
      strippedForScan += ch;
      i += 1;
      continue;
    }

    // Line comment
    if (ch === '-' && next === '-') {
      i += 2;
      while (i < n && sql[i] !== '\n') i += 1;
      strippedForScan += ' ';
      continue;
    }

    // Block comment
    if (ch === '/' && next === '*') {
      const start = i;
      let depth = 1;
      i += 2;
      while (i < n && depth > 0) {
        if (sql[i] === '/' && sql[i + 1] === '*') {
          depth += 1;
          i += 2;
        } else if (sql[i] === '*' && sql[i + 1] === '/') {
          depth -= 1;
          i += 2;
        } else {
          i += 1;
        }
      }
      if (depth > 0) {
        const pos = offsetToLineCol(sql, start);
        throw new SqlApiError(
          400,
          'sql_syntax_error',
          'Unterminated block comment (/* ... */).',
          pos.line,
          pos.column,
        );
      }
      strippedForScan += ' ';
      continue;
    }

    if (sawSemicolon) {
      throw new SqlApiError(
        400,
        'sql_forbidden',
        'Only a single read-only SQL statement is allowed (multiple statements rejected).',
      );
    }

    if (firstCodeOffset === -1) {
      firstCodeOffset = i;
    }

    // Single-quoted string
    if (ch === "'") {
      const start = i;
      i += 1;
      let closed = false;
      while (i < n) {
        if (sql[i] === "'") {
          if (sql[i + 1] === "'") {
            i += 2;
            continue;
          }
          i += 1;
          closed = true;
          break;
        }
        i += 1;
      }
      if (!closed) {
        const pos = offsetToLineCol(sql, start);
        throw new SqlApiError(
          400,
          'sql_syntax_error',
          'Unterminated single-quoted string literal.',
          pos.line,
          pos.column,
        );
      }
      strippedForScan += "''";
      continue;
    }

    // Double-quoted identifier
    if (ch === '"') {
      const start = i;
      i += 1;
      let closed = false;
      while (i < n) {
        if (sql[i] === '"') {
          if (sql[i + 1] === '"') {
            i += 2;
            continue;
          }
          i += 1;
          closed = true;
          break;
        }
        i += 1;
      }
      if (!closed) {
        const pos = offsetToLineCol(sql, start);
        throw new SqlApiError(
          400,
          'sql_syntax_error',
          'Unterminated double-quoted identifier.',
          pos.line,
          pos.column,
        );
      }
      strippedForScan += '""';
      continue;
    }

    if (ch === '(') {
      parenDepth += 1;
      openParenOffsets.push(i);
    } else if (ch === ')') {
      parenDepth -= 1;
      if (parenDepth < 0) {
        const pos = offsetToLineCol(sql, i);
        throw new SqlApiError(
          400,
          'sql_syntax_error',
          'Syntax error: unexpected closing parenthesis ")".',
          pos.line,
          pos.column,
        );
      }
      openParenOffsets.pop();
    } else if (ch === ';') {
      sawSemicolon = true;
      i += 1;
      continue;
    }

    strippedForScan += ch;
    i += 1;
  }

  if (firstCodeOffset === -1) {
    throw new SqlApiError(
      400,
      'sql_syntax_error',
      'Query is empty. Enter a read-only SELECT statement to run.',
      1,
      1,
    );
  }

  if (parenDepth > 0) {
    const pos = offsetToLineCol(sql, openParenOffsets[openParenOffsets.length - 1]);
    throw new SqlApiError(
      400,
      'sql_syntax_error',
      'Syntax error: unclosed opening parenthesis "(".',
      pos.line,
      pos.column,
    );
  }

  const leadingMatch = /^[A-Za-z_][A-Za-z0-9_]*/.exec(sql.slice(firstCodeOffset));
  const leadingWord = leadingMatch ? leadingMatch[0].toUpperCase() : '';

  if (FORBIDDEN_LEADING_KEYWORDS.has(leadingWord)) {
    throw new SqlApiError(
      400,
      'sql_forbidden',
      `Statement type "${leadingWord}" is not allowed. Only read-only SELECT, WITH ... SELECT, DESCRIBE, SHOW, and EXPLAIN queries are permitted.`,
    );
  }

  if (!ALLOWED_LEADING_KEYWORDS.has(leadingWord)) {
    const pos = offsetToLineCol(sql, firstCodeOffset);
    throw new SqlApiError(
      400,
      'sql_syntax_error',
      `Parser Error: syntax error at or near "${leadingMatch?.[0] ?? sql[firstCodeOffset]}".`,
      pos.line,
      pos.column,
    );
  }

  if (/\bSHOW\s+(?:DATABASES|ALL\s+TABLES)\b/i.test(strippedForScan)) {
    throw new SqlApiError(
      400,
      'sql_forbidden',
      'SHOW DATABASES and SHOW ALL TABLES are blocked by the read-only SQL guard.',
    );
  }

  const forbiddenFn = FORBIDDEN_CALL_PATTERN.exec(strippedForScan);
  if (forbiddenFn) {
    throw new SqlApiError(
      400,
      'sql_forbidden',
      `Function "${forbiddenFn[1]}" is blocked by the read-only SQL guard.`,
    );
  }

  // Catch obvious `SELECT FROM ...` syntax mistake with accurate line/col
  const emptySelect = /\bSELECT\s+FROM\b/i.exec(sql);
  if (emptySelect) {
    const fromOffset = emptySelect.index + emptySelect[0].toUpperCase().lastIndexOf('FROM');
    const pos = offsetToLineCol(sql, fromOffset);
    throw new SqlApiError(
      400,
      'sql_syntax_error',
      'Parser Error: syntax error at or near "FROM" (missing SELECT expression).',
      pos.line,
      pos.column,
    );
  }

  if (params !== undefined && params !== null) {
    const expected = countSqlPlaceholders(sql);
    if (params.length !== expected) {
      throw new SqlApiError(
        400,
        'bad_filter',
        `Parameter count mismatch: query has ${expected} '?' placeholder${expected === 1 ? '' : 's'}, got ${params.length}.`,
      );
    }
  }
}

export async function fetchSqlSchema(
  dataset: string,
  signal?: AbortSignal,
): Promise<SqlSchemaResponse> {
  return get<SqlSchemaResponse>(
    `/api/sql/schema/${encodeURIComponent(dataset)}`,
    { signal },
  );
}

export async function executeSqlQuery(
  request: SqlQueryRequest,
  signal?: AbortSignal,
): Promise<SqlQueryResponse> {
  if (isUsingMocks()) {
    validateMockSql(request.sql, request.params);
    const fixture = await post<SqlQueryResponse, SqlQueryRequest>(
      '/api/sql/query',
      request,
      { signal },
    );
    const limit = request.limit ?? 1000;
    const rows = fixture.rows.slice(0, limit);
    return {
      ...fixture,
      dataset: request.dataset,
      rows,
      row_count: rows.length,
      truncated: fixture.rows.length > limit || fixture.truncated,
      limit,
    };
  }

  const startedAt = performance.now();
  const res = await fetch(buildApiUrl('/api/sql/query'), {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Accept: 'application/json',
    },
    body: JSON.stringify(request),
    signal,
  });

  if (!res.ok) {
    throw await parseSqlErrorResponse(res, performance.now() - startedAt);
  }

  return (await res.json()) as SqlQueryResponse;
}

function parseFilenameFromDisposition(
  headerValue: string | null,
  fallback: string,
): string {
  if (!headerValue) return fallback;
  const utf8Match = /filename\*=UTF-8''([^;\s]+)/i.exec(headerValue);
  if (utf8Match) {
    try {
      return decodeURIComponent(utf8Match[1]);
    } catch {
      return fallback;
    }
  }
  const quotedMatch = /filename="([^"]+)"/i.exec(headerValue);
  if (quotedMatch) return quotedMatch[1];
  const bareMatch = /filename=([^;\s]+)/i.exec(headerValue);
  if (bareMatch) return bareMatch[1];
  return fallback;
}

export interface CsvExportOutcome {
  filename: string;
  rowCount?: number;
  truncated?: boolean;
  /** `truncated` was guessed from the row count, so the export may only have reached the cap. */
  capInferred?: boolean;
}

/**
 * The API stops an export at this many rows. Keep equal to `MAX_EXPORT_ROWS` in
 * `backend/app/services/sql_workbench.py`.
 */
export const EXPORT_ROW_CAP = 1_000_000;

/** Data rows in a CSV file (header excluded), not counting newlines inside quoted cells. */
export async function countCsvDataRows(blob: Blob): Promise<number> {
  // No size limit: the file is already in memory, and the largest exports are the ones most
  // likely to have hit the cap. Count bytes chunk by chunk (quotes and newlines are single bytes in UTF-8), so a large
  // export never becomes one big string.
  const reader = blob.stream().getReader();
  let rows = 0;
  let inQuotes = false;
  let lineHasContent = false;
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    for (let i = 0; i < value.length; i += 1) {
      const ch = value[i];
      if (ch === 34) {
        inQuotes = !inQuotes;
        lineHasContent = true;
      } else if (ch === 10 && !inQuotes) {
        if (lineHasContent) rows += 1;
        lineHasContent = false;
      } else if (ch !== 13) {
        lineHasContent = true;
      }
    }
  }
  if (lineHasContent) rows += 1;
  return Math.max(0, rows - 1);
}

const DEFAULT_EXPORT_STALL_MS = 30_000;

async function readStreamWithStallTimeout(
  res: Response,
  signal?: AbortSignal,
  stallTimeoutMs: number = DEFAULT_EXPORT_STALL_MS,
): Promise<Blob> {
  if (!res.body) {
    return res.blob();
  }

  const reader = res.body.getReader();
  const chunks: BlobPart[] = [];
  let stalled = false;

  const onAbort = () => {
    void reader.cancel().catch(() => {});
  };
  if (signal) {
    if (signal.aborted) {
      onAbort();
      throw new DOMException('The operation was aborted.', 'AbortError');
    }
    signal.addEventListener('abort', onAbort, { once: true });
  }

  try {
    while (true) {
      let timerId: number | undefined;
      const readPromise = reader.read();
      const timeoutPromise = new Promise<never>((_, reject) => {
        timerId = window.setTimeout(() => {
          stalled = true;
          void reader.cancel().catch(() => {});
          reject(
            new SqlApiError(
              408,
              'sql_timeout',
              'CSV download was interrupted or timed out before completing. Try narrowing your query and retrying.',
            ),
          );
        }, stallTimeoutMs);
      });

      let result: ReadableStreamReadResult<Uint8Array>;
      try {
        result = await Promise.race([readPromise, timeoutPromise]);
      } finally {
        if (timerId !== undefined) window.clearTimeout(timerId);
      }

      if (result.done) break;
      if (result.value && result.value.byteLength > 0) {
        // Copy into a plain ArrayBuffer-backed Uint8Array for strict BlobPart typing.
        const copy = new Uint8Array(result.value.byteLength);
        copy.set(result.value);
        chunks.push(copy);
      }
    }
  } catch (err: unknown) {
    if (err instanceof SqlApiError) throw err;
    if (signal?.aborted && !stalled) {
      throw new DOMException('The operation was aborted.', 'AbortError');
    }
    throw new SqlApiError(
      408,
      'sql_timeout',
      'CSV download was interrupted or timed out before completing. Try narrowing your query and retrying.',
    );
  } finally {
    if (signal) {
      signal.removeEventListener('abort', onAbort);
    }
    try {
      reader.releaseLock();
    } catch {
      // Already released/cancelled
    }
  }

  return new Blob(chunks, { type: 'text/csv;charset=utf-8' });
}

export async function exportSqlCsv(
  request: SqlExportRequest,
  fallbackResult: SqlQueryResponse | null,
  signal?: AbortSignal,
  stallTimeoutMs: number = DEFAULT_EXPORT_STALL_MS,
): Promise<CsvExportOutcome> {
  const defaultFilename = makeCsvFilename(request.dataset);

  if (isUsingMocks()) {
    validateMockSql(request.sql, request.params);
    const source =
      fallbackResult ??
      (await post<SqlQueryResponse, SqlQueryRequest>(
        '/api/sql/query',
        { dataset: request.dataset, sql: request.sql, params: request.params },
        { signal },
      ));
    const blob = buildCsvBlob(source.columns, source.rows);
    triggerBlobDownload(blob, defaultFilename);
    return {
      filename: defaultFilename,
      rowCount: source.rows.length,
      truncated: false,
    };
  }

  const startedAt = performance.now();
  const res = await fetch(buildApiUrl('/api/sql/export'), {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Accept: 'text/csv, application/json',
    },
    body: JSON.stringify(request),
    signal,
  });

  if (!res.ok) {
    throw await parseSqlErrorResponse(res, performance.now() - startedAt);
  }

  const contentType = res.headers.get('Content-Type') ?? '';
  if (contentType.includes('application/json')) {
    throw await parseSqlErrorResponse(res, performance.now() - startedAt);
  }

  let blob: Blob;
  try {
    blob = await readStreamWithStallTimeout(res, signal, stallTimeoutMs);
  } catch (err: unknown) {
    if (err instanceof SqlApiError) throw err;
    if (err instanceof DOMException && err.name === 'AbortError') throw err;
    throw new SqlApiError(
      408,
      'sql_timeout',
      'CSV download was interrupted or timed out before completing. Try narrowing your query and retrying.',
    );
  }

  if (blob.size === 0) {
    throw new SqlApiError(
      500,
      'http_error',
      'CSV export returned an empty response and may have been cut off. Please retry.',
    );
  }

  const filename = parseFilenameFromDisposition(
    res.headers.get('Content-Disposition'),
    defaultFilename,
  );
  const rowCountHeader = res.headers.get('X-StatLens-Row-Count');
  const truncatedHeader = res.headers.get('X-StatLens-Truncated');
  const rowCount =
    rowCountHeader !== null && /^\d+$/.test(rowCountHeader)
      ? Number(rowCountHeader)
      : undefined;
  const truncated =
    truncatedHeader !== null ? truncatedHeader.toLowerCase() === 'true' : undefined;

  triggerBlobDownload(blob, filename);
  if (rowCount !== undefined || truncated !== undefined) {
    return { filename, rowCount, truncated };
  }
  // A streamed export carries no count headers: read the row count from the file so a cut-off
  // at the export cap is still reported.
  let counted: number;
  try {
    counted = await countCsvDataRows(blob);
  } catch {
    // The download already started; only the row count is unknown.
    return { filename };
  }
  // A result of exactly EXPORT_ROW_CAP rows looks the same as a cut one: report it as "may".
  const reachedCap = counted >= EXPORT_ROW_CAP;
  return { filename, rowCount: counted, truncated: reachedCap, capInferred: reachedCap };
}
