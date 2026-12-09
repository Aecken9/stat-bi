import { useEffect, useId, useRef, useState, type KeyboardEvent } from 'react';
import type { components } from '../api/types';

type SqlTraceEntry = components['schemas']['SqlTraceEntry'];

export interface SqlDrawerProps {
  open: boolean;
  title: string;
  traces: SqlTraceEntry[];
  onClose: () => void;
  onOpenInWorkbench?: (entry: SqlTraceEntry) => void;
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
  type:
    | 'comment'
    | 'keyword'
    | 'function'
    | 'placeholder'
    | 'string'
    | 'number'
    | 'plain';
  value: string;
}

const FOCUSABLE_SELECTOR =
  'button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

/**
 * Format single-line SQL queries onto readable clause lines for visual inspection only.
 */
function formatSqlForDisplay(rawSql: string): string {
  const trimmed = rawSql.trim();
  if (trimmed.includes('\n')) return trimmed;

  return trimmed
    .replace(
      /\s+(FROM|LEFT JOIN|RIGHT JOIN|INNER JOIN|JOIN|WHERE|GROUP BY|HAVING|ORDER BY|LIMIT)\b/gi,
      '\n$1',
    )
    .replace(/\s+(AND|OR)\b/gi, '\n  $1');
}

/**
 * Lossless SQL tokenizer using theme semantic tokens (no ad-hoc hex colors).
 * Handles comments (`-- ...`), quoted strings, scientific notation (`1e-3`),
 * `?` placeholders, keywords, functions, and any fallback character.
 */
function tokenizeSql(sql: string): SqlToken[] {
  const tokens: SqlToken[] = [];
  const pattern =
    /(--[^\n]*|'(?:''|[^'])*'|\?|\b\d+(?:\.\d+)?(?:[eE][+-]?\d+)?\b|\b[A-Za-z_][A-Za-z0-9_]*\b|\s+|.)/g;

  let match: RegExpExecArray | null;
  while ((match = pattern.exec(sql)) !== null) {
    const text = match[0];
    if (text.startsWith('--')) {
      tokens.push({ type: 'comment', value: text });
    } else if (text === '?') {
      tokens.push({ type: 'placeholder', value: text });
    } else if (text.startsWith("'") && text.length >= 2 && text.endsWith("'")) {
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
    case 'comment':
      return 'italic text-ink-muted';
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

export function SqlDrawer({
  open,
  title,
  traces,
  onClose,
  onOpenInWorkbench,
}: SqlDrawerProps) {
  const titleId = useId();
  const dialogRef = useRef<HTMLDialogElement>(null);
  const closeButtonRef = useRef<HTMLButtonElement>(null);
  const previousFocusRef = useRef<HTMLElement | null>(null);
  const [copiedKey, setCopiedKey] = useState<string | null>(null);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;

    if (open) {
      previousFocusRef.current =
        document.activeElement instanceof HTMLElement ? document.activeElement : null;
      if (!dialog.open) {
        dialog.showModal();
      }
      closeButtonRef.current?.focus();
    } else if (dialog.open) {
      dialog.close();
      previousFocusRef.current?.focus();
      previousFocusRef.current = null;
    }

    return () => {
      if (dialog.open) {
        dialog.close();
      }
    };
  }, [open]);

  useEffect(() => {
    if (!copiedKey) return;
    const timer = window.setTimeout(() => setCopiedKey(null), 1800);
    return () => window.clearTimeout(timer);
  }, [copiedKey]);

  const handleDialogKeyDown = (event: KeyboardEvent<HTMLDialogElement>) => {
    if (event.key !== 'Tab') return;
    const dialog = dialogRef.current;
    if (!dialog) return;

    const focusable = Array.from(
      dialog.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR),
    );
    if (focusable.length === 0) {
      event.preventDefault();
      return;
    }

    const first = focusable[0];
    const last = focusable[focusable.length - 1];
    const active = document.activeElement;

    if (event.shiftKey) {
      if (active === first || !dialog.contains(active)) {
        event.preventDefault();
        last.focus();
      }
    } else if (active === last || !dialog.contains(active)) {
      event.preventDefault();
      first.focus();
    }
  };

  const handleCopy = async (key: string, text: string) => {
    const ok = await copyTextToClipboard(text);
    if (ok) {
      setCopiedKey(key);
    }
  };

  const allSqlVerbatim = traces.map((entry) => entry.sql).join(';\n\n');

  return (
    <dialog
      ref={dialogRef}
      aria-labelledby={titleId}
      onCancel={(event) => {
        event.preventDefault();
        onClose();
      }}
      onClick={(event) => {
        if (event.target === dialogRef.current) {
          onClose();
        }
      }}
      onKeyDown={handleDialogKeyDown}
      className="m-0 ml-auto h-full max-h-none w-full max-w-xl overflow-hidden border-0 border-l border-border bg-surface p-0 text-ink shadow-elevated backdrop:bg-ink/25 backdrop:backdrop-blur-[1px]"
    >
      {open && (
        <div className="flex h-full flex-col">
          <div className="flex items-start justify-between gap-4 border-b border-border px-6 py-4">
            <div className="min-w-0">
              <div className="flex items-center gap-2">
                <span className="rounded-sm bg-accent-subtle px-1.5 py-0.5 font-mono text-[13px] font-medium text-accent-ink">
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
                  onClick={() => void handleCopy('all', allSqlVerbatim)}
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
                        <span className="tabular-nums rounded-sm bg-surface-muted px-1.5 py-0.5 font-mono text-[13px] font-medium text-ink-secondary">
                          #{idx + 1}
                        </span>
                        <h3 className="truncate text-xs font-semibold text-ink">
                          {entry.label}
                        </h3>
                      </div>

                      <div className="flex shrink-0 items-center gap-1.5">
                        {onOpenInWorkbench && (
                          <button
                            type="button"
                            data-testid="open-trace-in-workbench"
                            onClick={() => onOpenInWorkbench(entry)}
                            className="inline-flex shrink-0 items-center gap-1 rounded-sm border border-accent/35 bg-accent-subtle px-2 py-1 text-[13px] font-medium text-accent-ink transition-colors hover:bg-accent hover:text-surface focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                          >
                            Open in SQL Workbench
                          </button>
                        )}
                        <button
                          type="button"
                          onClick={() => void handleCopy(entryKey, entry.sql)}
                          className="inline-flex shrink-0 items-center gap-1 rounded-sm border border-border bg-surface-subtle px-2 py-1 text-[13px] font-medium text-ink-secondary transition-colors hover:border-border-strong hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                        >
                          {isCopied ? 'Copied' : 'Copy SQL'}
                        </button>
                      </div>
                    </div>

                    <pre
                      tabIndex={0}
                      role="group"
                      aria-label={`SQL text: ${entry.label}`}
                      className="overflow-x-auto p-4 font-mono text-xs leading-relaxed"
                    >
                      <code>
                        {tokens.map((token, tokenIdx) => (
                          <span key={tokenIdx} className={tokenClass(token.type)}>
                            {token.value}
                          </span>
                        ))}
                      </code>
                    </pre>

                    <div className="border-t border-border bg-surface px-4 py-2.5">
                      <div className="text-[13px] font-medium text-ink-muted">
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
                              className="inline-flex items-center gap-1 rounded-sm border border-border bg-surface-subtle px-2 py-0.5 font-mono text-[13px] text-ink"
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
        </div>
      )}
    </dialog>
  );
}
