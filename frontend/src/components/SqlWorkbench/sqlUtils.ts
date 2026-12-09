import type {
  SqlResultColumn,
  SqlSchemaColumn,
  SqlSchemaResponse,
  WorkingSetItem,
} from './types';

const RESERVED_IDENTIFIERS = new Set([
  'ALL',
  'ANALYZE',
  'AND',
  'AS',
  'ASC',
  'BETWEEN',
  'BY',
  'CASE',
  'CAST',
  'CHECK',
  'COLUMN',
  'CREATE',
  'DEFAULT',
  'DELETE',
  'DESC',
  'DISTINCT',
  'DROP',
  'ELSE',
  'END',
  'EXISTS',
  'FALSE',
  'FROM',
  'FULL',
  'GROUP',
  'HAVING',
  'IN',
  'INNER',
  'INSERT',
  'INTO',
  'IS',
  'JOIN',
  'LEFT',
  'LIKE',
  'LIMIT',
  'NOT',
  'NULL',
  'OFFSET',
  'ON',
  'OR',
  'ORDER',
  'OUTER',
  'PRIMARY',
  'RIGHT',
  'SELECT',
  'SET',
  'TABLE',
  'THEN',
  'TRUE',
  'UNION',
  'UPDATE',
  'USER',
  'USING',
  'VALUES',
  'WHEN',
  'WHERE',
  'WINDOW',
  'WITH',
]);

/**
 * Quote a DuckDB SQL identifier only when it contains special characters,
 * starts with a digit, or collides with a reserved SQL keyword.
 */
export function quoteIdentIfNeeded(ident: string): string {
  if (
    /^[A-Za-z_][A-Za-z0-9_]*$/.test(ident) &&
    !RESERVED_IDENTIFIERS.has(ident.toUpperCase())
  ) {
    return ident;
  }
  return `"${ident.replace(/"/g, '""')}"`;
}

export interface PlaceholderSpan {
  index: number;
  start: number;
  end: number;
}

/**
 * Locate unquoted `?` parameter placeholders in DuckDB SQL, ignoring comments,
 * single-quoted strings, double-quoted identifiers, and dollar-quoted strings.
 */
export function findSqlPlaceholders(sql: string): PlaceholderSpan[] {
  const spans: PlaceholderSpan[] = [];
  let i = 0;
  const n = sql.length;

  while (i < n) {
    const ch = sql[i];
    const next = i + 1 < n ? sql[i + 1] : '';

    // Line comment: -- ... \n
    if (ch === '-' && next === '-') {
      i += 2;
      while (i < n && sql[i] !== '\n') i += 1;
      continue;
    }

    // Block comment: /* ... */ (DuckDB supports nested block comments)
    if (ch === '/' && next === '*') {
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
      continue;
    }

    // Single-quoted string literal (handles '' escapes)
    if (ch === "'") {
      i += 1;
      while (i < n) {
        if (sql[i] === "'") {
          if (sql[i + 1] === "'") {
            i += 2;
            continue;
          }
          i += 1;
          break;
        }
        i += 1;
      }
      continue;
    }

    // Double-quoted identifier (handles "" escapes)
    if (ch === '"') {
      i += 1;
      while (i < n) {
        if (sql[i] === '"') {
          if (sql[i + 1] === '"') {
            i += 2;
            continue;
          }
          i += 1;
          break;
        }
        i += 1;
      }
      continue;
    }

    // Dollar-quoted string ($tag$...$tag$)
    if (ch === '$') {
      const rest = sql.slice(i);
      const tagMatch = /^\$([A-Za-z_][A-Za-z0-9_]*)?\$/.exec(rest);
      if (tagMatch) {
        const delim = tagMatch[0];
        const endIdx = sql.indexOf(delim, i + delim.length);
        if (endIdx === -1) break;
        i = endIdx + delim.length;
        continue;
      }
    }

    if (ch === '?') {
      spans.push({ index: spans.length, start: i, end: i + 1 });
    }
    i += 1;
  }

  return spans;
}

export function countSqlPlaceholders(sql: string): number {
  return findSqlPlaceholders(sql).length;
}

/** Format a parameter value as a safe DuckDB SQL literal for "Inline parameters". */
export function formatSqlLiteral(value: unknown): string {
  if (value === null || value === undefined) return 'NULL';
  if (typeof value === 'boolean') return value ? 'TRUE' : 'FALSE';
  if (typeof value === 'number') {
    if (!Number.isFinite(value)) return 'NULL';
    // Wrap negative numbers so `10 - ?` never becomes `10 --5` (SQL line comment).
    return value < 0 ? `(${value})` : String(value);
  }
  const str = typeof value === 'string' ? value : JSON.stringify(value);
  return `'${str.replace(/'/g, "''")}'`;
}

/**
 * Splice parameter values into unquoted `?` placeholders so users who prefer
 * literal SQL can click "Inline parameters". Pads with spaces when adjacent to
 * operators or tokens so `10 -?` becomes `10 - (-5)` rather than a comment.
 */
export function inlineSqlParameters(sql: string, params: unknown[]): string {
  const spans = findSqlPlaceholders(sql);
  if (spans.length === 0 || params.length === 0) return sql;

  let out = '';
  let cursor = 0;
  for (const span of spans) {
    out += sql.slice(cursor, span.start);
    if (span.index < params.length) {
      const literal = formatSqlLiteral(params[span.index]);
      const prevChar = span.start > 0 ? sql[span.start - 1] : '';
      const nextChar = span.end < sql.length ? sql[span.end] : '';
      const needLeadingSpace =
        prevChar !== '' && !/[\s(,]/.test(prevChar);
      const needTrailingSpace =
        nextChar !== '' && !/[\s),;.]/.test(nextChar);
      out += `${needLeadingSpace ? ' ' : ''}${literal}${needTrailingSpace ? ' ' : ''}`;
    } else {
      out += '?';
    }
    cursor = span.end;
  }
  out += sql.slice(cursor);
  return out;
}

/** Display a bound parameter value inside an editable chip input. */
export function formatParamChipText(value: unknown): string {
  if (value === null || value === undefined) return 'NULL';
  if (typeof value === 'string') return value;
  if (typeof value === 'number' || typeof value === 'boolean') return String(value);
  return JSON.stringify(value);
}

/** Parse user-edited chip text back into a typed JSON parameter value. */
export function parseParamChipText(raw: string): unknown {
  const trimmed = raw.trim();
  if (trimmed === '') return '';
  if (/^null$/i.test(trimmed)) return null;
  if (/^true$/i.test(trimmed)) return true;
  if (/^false$/i.test(trimmed)) return false;
  if (/^-?(?:0|[1-9]\d*)(?:\.\d+)?$/.test(trimmed)) {
    const parsed = Number(trimmed);
    if (Number.isFinite(parsed)) return parsed;
  }
  return raw;
}

/**
 * Build a clean `SELECT <working set> FROM <table>` skeleton.
 * If working-set items span multiple tables, prefixes ambiguous or foreign columns.
 */
export function buildSelectSkeleton(
  targetTable: string,
  workingSet: WorkingSetItem[],
  fallbackColumns?: SqlSchemaColumn[],
): string {
  const tableItems = workingSet.filter((item) => item.table === targetTable);
  const chosen = tableItems.length > 0 ? tableItems : workingSet;

  let columnLines: string[];
  if (chosen.length > 0) {
    const distinctTables = new Set(chosen.map((item) => item.table));
    const qualify = distinctTables.size > 1;
    columnLines = chosen.map((item) =>
      qualify
        ? `  ${quoteIdentIfNeeded(item.table)}.${quoteIdentIfNeeded(item.column)}`
        : `  ${quoteIdentIfNeeded(item.column)}`,
    );
  } else if (fallbackColumns && fallbackColumns.length > 0) {
    columnLines = fallbackColumns
      .slice(0, 8)
      .map((col) => `  ${quoteIdentIfNeeded(col.name)}`);
  } else {
    columnLines = ['  *'];
  }

  return `SELECT\n${columnLines.join(',\n')}\nFROM ${quoteIdentIfNeeded(targetTable)}\nLIMIT 100`;
}

/** Starter SQL when the workbench opens directly from HeaderBar or switches dataset. */
export function defaultQueryForSchema(schema: SqlSchemaResponse): string {
  const hasChannelFunnel = schema.objects.some(
    (obj) => obj.name === 'vw_channel_funnel',
  );
  if (schema.dataset === 'novacart' && hasChannelFunnel) {
    return [
      'SELECT',
      '  channel,',
      '  SUM(sessions) AS sessions,',
      '  SUM(orders) AS orders,',
      '  ROUND(100.0 * SUM(orders) / NULLIF(SUM(sessions), 0), 2) AS conversion_pct,',
      '  ROUND(SUM(revenue), 2) AS revenue,',
      '  ROUND(SUM(spend), 2) AS spend',
      'FROM vw_channel_funnel',
      'GROUP BY channel',
      'ORDER BY revenue DESC',
    ].join('\n');
  }

  const firstObj = schema.objects[0];
  if (!firstObj) {
    return 'SELECT 1 AS ok';
  }
  const cols = firstObj.columns.slice(0, 8).map((col) => `  ${quoteIdentIfNeeded(col.name)}`);
  if (cols.length === 0) {
    return `SELECT *\nFROM ${quoteIdentIfNeeded(firstObj.name)}\nLIMIT 100`;
  }
  return `SELECT\n${cols.join(',\n')}\nFROM ${quoteIdentIfNeeded(firstObj.name)}\nLIMIT 100`;
}

function escapeCsvCell(value: unknown): string {
  if (value === null || value === undefined) return '';
  const text = typeof value === 'string' ? value : String(value);
  if (/[",\r\n]/.test(text)) {
    return `"${text.replace(/"/g, '""')}"`;
  }
  return text;
}

/** Encode displayed columns and rows into an RFC 4180 UTF-8 CSV Blob (mock mode). */
export function buildCsvBlob(columns: SqlResultColumn[], rows: unknown[][]): Blob {
  const lines: string[] = [];
  lines.push(columns.map((col) => escapeCsvCell(col.name)).join(','));
  for (const row of rows) {
    const cells = columns.map((_, idx) => escapeCsvCell(row[idx]));
    lines.push(cells.join(','));
  }
  return new Blob([`${lines.join('\r\n')}\r\n`], {
    type: 'text/csv;charset=utf-8',
  });
}

/** Build the contract CSV filename `<dataset>_<yyyymmdd-hhmm>.csv`. */
export function makeCsvFilename(dataset: string, now: Date = new Date()): string {
  const safeDataset = dataset.replace(/[^A-Za-z0-9_-]/g, '_') || 'dataset';
  const pad = (n: number) => String(n).padStart(2, '0');
  const stamp =
    `${now.getFullYear()}${pad(now.getMonth() + 1)}${pad(now.getDate())}-` +
    `${pad(now.getHours())}${pad(now.getMinutes())}`;
  return `${safeDataset}_${stamp}.csv`;
}

export function triggerBlobDownload(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = filename;
  anchor.style.display = 'none';
  document.body.appendChild(anchor);
  anchor.click();
  document.body.removeChild(anchor);
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

/** Compute 1-based line and column for a 0-based character offset in text. */
export function offsetToLineCol(text: string, offset: number): { line: number; column: number } {
  const clamped = Math.max(0, Math.min(offset, text.length));
  let line = 1;
  let lastLineStart = 0;
  for (let i = 0; i < clamped; i += 1) {
    if (text[i] === '\n') {
      line += 1;
      lastLineStart = i + 1;
    }
  }
  return { line, column: clamped - lastLineStart + 1 };
}
