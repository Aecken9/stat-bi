import { useEffect, useId, useRef, useState } from 'react';
import type { components } from '../api/types';

type SqlTraceEntry = components['schemas']['SqlTraceEntry'];

export interface SqlDrawerProps {
  open: boolean;
  title: string;
  traces: SqlTraceEntry[];
  onClose: () => void;
}

const SQL_KEYWORDS = new Set([
  'SELECT',
  'FROM',
  'WHERE',
  'JOIN',
  'INNER',
  'LEFT',
  'RIGHT',
  'OUTER',
  'FULL',
  'CROSS',
  'ON',
  'USING',
  'AS',
  'AND',
  'OR',
  'NOT',
  'IN',
  'BETWEEN',
  'IS',
  'NULL',
  'GROUP',
  'BY',
  'ALL',
  'ORDER',
  'HAVING',
  'LIMIT',
  'OFFSET',
  'ASC',
  'DESC',
  'DISTINCT',
  'CASE',
  'WHEN',
  'THEN',
  'ELSE',
  'END',
  'CAST',
  'INTERVAL',
  'DAY',
  'MONTH',
  'YEAR',
  'DATE',
  'WITH',
  'UNION',
]);

const SQL_FUNCTIONS = new Set([
  'SUM',
  'AVG',
  'COUNT',
  'MIN',
  'MAX',
  'QUARTER',
  'DATE_TRUNC',
  'COALESCE',
  'ROUND',
  'MEDIAN',
  'STDDEV',
  'QUANTILE_CONT',
]);

interface SqlToken {
  type: 'keyword' | 'function' | 'placeholder' | 'string' | 'number' | 'plain';
  value: string;
}

/**
 * Format single-line SQL queries onto readable clause lines for inspection.
 */
function formatSqlForDisplay(rawSql: string): string {
  const trimmed = rawSql.trim();
  if (trimmed.includes('\n')) return trimmed;

  return trimmed
    .replace(/\s+(FROM|LEFT JOIN|RIGHT JOIN|INNER JOIN|JOIN|WHERE|GROUP BY|HAVING|ORDER BY|LIMIT)\b/gi, '\n$1')
    .replace(/\s+(AND|OR)\b/gi, '\n  $1');
}

/**
 * Lightweight SQL tokenizer using theme semantic tokens (no ad-hoc hex colors).
 */
function tokenizeSql(sql: string): SqlToken[] {
  const tokens: SqlToken[] = [];
  const pattern =
    /('(?:''|[^'])*'|\?|\b\d+(?:\.\d+)?\b|\b[A-Za-z_][A-Za-z0-9_]*\b|\s+|[^\sA-Za-z0-9_'?]+)/g;

  let match: RegExpExecArray | null;
  while ((match = pattern.exec(sql)) !== null) {
    const text = match[0];
    if (text === '?') {
      tokens.push({ type: 'placeholder', value: text });
    } else if (text.startsWith("'")) {
      tokens.push({ type: 'string', value: text });
    } else if (/^\d/.test(text)) {
      tokens.push({ type: 'number', value: text });
    } else if (/^[A-Za-z_]/.test(text)) {
      const upper = text.toUpperCase();
      if (text === upper && SQL_KEYWORDS.has(upper)) {
        tokens.push({ type: 'keyword', value: text });
      } else if (SQL_FUNCTIONS.has(upper)) {
        tokens.push({ type: 'function', value: text });
      } else {
        tokens.push({ type: 'plain', value: text });
      }
    } else {
      tokens.push({ type: 'plain', value: text });
    }
  }
  return tokens;
}

function tokenClass(type: SqlToken['type']): string {
  switch (type) {
    case 'keyword':
      return 'font-semibold text-accent-ink';
    case 'function':
      return 'font-medium text-signal';
    case 'placeholder':
      return 'rounded-sm bg-warning-subtle px-1 font-semibold text-warning';
    case 'string':
    case 'number':
      return 'text-warning';
    case 'plain':
    default:
      return 'text-ink';
  }
}

function formatParamValue(value: unknown): string {
  if (typeof value === 'string') return `"${value}"`;
  if (value === null) return 'NULL';
  if (typeof value === 'boolean' || typeof value === 'number') return String(value);
  return JSON.stringify(value);
}

function buildCopyText(traces: SqlTraceEntry[]): string {
  return traces
    .map((entry, idx) => {
      const paramsComment =
        entry.params.length > 0
          ? `-- params: ${JSON.stringify(entry.params)}`
          : '-- params: []';
      return `-- [${idx + 1}] ${entry.label}\n${paramsComment}\n${formatSqlForDisplay(entry.sql)};`;
    })
    .join('\n\n');
}

async function copyTextToClipboard(text: string): Promise<boolean> {
  try {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch {
    // Fall through to legacy textarea fallback
  }

  try {
    const textarea = document.createElement('textarea');
    textarea.value = text;
    textarea.style.position = 'fixed';
    textarea.style.opacity = '0';
    document.body.appendChild(textarea);
    textarea.focus();
    textarea.select();
    const ok = document.execCommand('copy');
    document.body.removeChild(textarea);
    return ok;
  } catch {
    return false;
  }
}

export function SqlDrawer({ open, title, traces, onClose }: SqlDrawerProps) {
  const titleId = useId();
  const closeButtonRef = useRef<HTMLButtonElement>(null);
  const previousFocusRef = useRef<HTMLElement | null>(null);
  const [copiedKey, setCopiedKey] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;

    previousFocusRef.current =
      document.activeElement instanceof HTMLElement ? document.activeElement : null;
    closeButtonRef.current?.focus();

    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === 'Escape') {
        event.preventDefault();
        onClose();
      }
    }

    document.addEventListener('keydown', handleKeyDown);
    return () => {
      document.removeEventListener('keydown', handleKeyDown);
      previousFocusRef.current?.focus();
    };
  }, [open, onClose]);

  useEffect(() => {
    if (!copiedKey) return;
    const timer = window.setTimeout(() => setCopiedKey(null), 1800);
    return () => window.clearTimeout(timer);
  }, [copiedKey]);

  if (!open) return null;

  const handleCopy = async (key: string, text: string) => {
    const ok = await copyTextToClipboard(text);
    if (ok) {
      setCopiedKey(key);
    }
  };

  return (
    <div className="fixed inset-0 z-40 flex justify-end">
      {/* Backdrop */}
      <div
        className="fixed inset-0 bg-ink/25 backdrop-blur-[1px]"
        aria-hidden="true"
        onClick={onClose}
      />

      {/* Slide-over Panel */}
      <aside
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        className="relative z-50 flex h-full w-full max-w-xl flex-col border-l border-border bg-surface shadow-elevated"
      >
        <div className="flex items-start justify-between gap-4 border-b border-border px-6 py-4">
          <div className="min-w-0">
            <div className="flex items-center gap-2">
              <span className="rounded-sm bg-accent-subtle px-1.5 py-0.5 font-mono text-[11px] font-medium text-accent-ink">
                DuckDB SQL
              </span>
              <span className="text-xs text-ink-muted">
                {traces.length} {traces.length === 1 ? 'query' : 'queries'}
              </span>
            </div>
            <h2
              id={titleId}
              className="mt-1 truncate text-base font-semibold tracking-tight text-ink"
            >
              SQL Inspector · {title}
            </h2>
          </div>

          <div className="flex shrink-0 items-center gap-2">
            {traces.length > 0 && (
              <button
                type="button"
                onClick={() => void handleCopy('all', buildCopyText(traces))}
                className="rounded-sm border border-border bg-surface-subtle px-2.5 py-1.5 text-xs font-medium text-ink-secondary transition-colors hover:border-border-strong hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
              >
                {copiedKey === 'all' ? 'Copied all' : 'Copy all'}
              </button>
            )}
            <button
              ref={closeButtonRef}
              type="button"
              onClick={onClose}
              aria-label="Close SQL Inspector"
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
        </div>

        <div className="sr-only" aria-live="polite">
          {copiedKey ? 'SQL copied to clipboard.' : ''}
        </div>

        <div className="flex-1 space-y-4 overflow-y-auto p-6">
          <p className="text-xs text-ink-secondary">
            Every metric and chart on StatLens BI is produced by parameterized SQL over
            the governed semantic views. Parameters bind safely to{' '}
            <code className="rounded-sm bg-warning-subtle px-1 font-mono text-warning">
              ?
            </code>{' '}
            placeholders.
          </p>

          {traces.length === 0 ? (
            <div className="rounded-md border border-dashed border-border-strong bg-surface-subtle p-6 text-center text-xs text-ink-muted">
              No SQL trace entries available for this card yet.
            </div>
          ) : (
            traces.map((entry, idx) => {
              const formattedSql = formatSqlForDisplay(entry.sql);
              const tokens = tokenizeSql(formattedSql);
              const entryKey = `entry-${idx}`;
              const isCopied = copiedKey === entryKey;

              return (
                <section
                  key={`${entry.label}-${idx}`}
                  className="overflow-hidden rounded-lg border border-border bg-surface-subtle shadow-card"
                >
                  <div className="flex items-center justify-between gap-2 border-b border-border bg-surface px-4 py-2.5">
                    <div className="flex min-w-0 items-center gap-2">
                      <span className="tabular-nums rounded-sm bg-surface-muted px-1.5 py-0.5 font-mono text-[11px] font-medium text-ink-secondary">
                        #{idx + 1}
                      </span>
                      <h3 className="truncate text-xs font-semibold text-ink">
                        {entry.label}
                      </h3>
                    </div>

                    <button
                      type="button"
                      onClick={() => void handleCopy(entryKey, buildCopyText([entry]))}
                      className="inline-flex shrink-0 items-center gap-1 rounded-sm border border-border bg-surface-subtle px-2 py-1 text-[11px] font-medium text-ink-secondary transition-colors hover:border-border-strong hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                    >
                      {isCopied ? 'Copied' : 'Copy SQL'}
                    </button>
                  </div>

                  <pre className="overflow-x-auto p-4 font-mono text-xs leading-relaxed">
                    <code>
                      {tokens.map((token, tokenIdx) => (
                        <span key={tokenIdx} className={tokenClass(token.type)}>
                          {token.value}
                        </span>
                      ))}
                    </code>
                  </pre>

                  <div className="border-t border-border bg-surface px-4 py-2.5">
                    <div className="text-[11px] font-medium text-ink-muted">
                      Bound parameters
                    </div>
                    {entry.params.length === 0 ? (
                      <p className="mt-1 text-xs text-ink-muted">
                        None (no filter parameters bound)
                      </p>
                    ) : (
                      <div className="mt-1.5 flex flex-wrap gap-1.5">
                        {entry.params.map((param, paramIdx) => (
                          <span
                            key={paramIdx}
                            className="inline-flex items-center gap-1 rounded-sm border border-border bg-surface-subtle px-2 py-0.5 font-mono text-[11px] text-ink"
                          >
                            <span className="font-semibold text-warning">
                              ?{paramIdx + 1}
                            </span>
                            <span className="text-ink-muted">=</span>
                            <span>{formatParamValue(param)}</span>
                          </span>
                        ))}
                      </div>
                    )}
                  </div>
                </section>
              );
            })
          )}
        </div>
      </aside>
    </div>
  );
}
