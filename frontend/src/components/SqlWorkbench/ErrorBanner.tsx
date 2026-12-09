import type { SqlErrorState } from './types';

export interface ErrorBannerProps {
  error: SqlErrorState;
  onJumpToLocation?: (line: number, column: number) => void;
  onDismiss?: () => void;
}

function errorHeading(error: SqlErrorState): {
  title: string;
  tone: 'critical' | 'warning';
  hint?: string;
} {
  // `sql_resource_limit` is added to the API's error codes by the sandbox lane; reading the
  // code as a string compiles whether or not the generated types know it yet.
  const code: string = error.code;
  switch (code) {
    case 'sql_resource_limit':
      return {
        title: 'Query stopped: it needed too many resources',
        tone: 'warning',
        hint: 'The query grew past the memory or output limit the Workbench allows. Narrow it with a filter, fewer columns or a smaller LIMIT, then run it again.',
      };
    case 'sql_forbidden':
      return {
        title: 'Blocked by read-only SQL guard',
        tone: 'critical',
      };
    case 'sql_syntax_error':
      if (/out of memory|memory limit|failed to allocate/i.test(error.message)) {
        return {
          title: 'Query exceeded memory limit',
          tone: 'warning',
          hint: 'Narrow the query with filters, fewer columns, or a smaller LIMIT.',
        };
      }
      return {
        title: 'SQL syntax error',
        tone: 'critical',
      };
    case 'sql_timeout':
      if (error.isBusy) {
        return {
          title: 'SQL Workbench is busy — try again',
          tone: 'warning',
          hint: 'Another query is currently running. Wait a moment and re-run.',
        };
      }
      return {
        title: 'Query timed out',
        tone: 'warning',
      };
    case 'bad_filter':
      return {
        title: 'Invalid query request',
        tone: 'warning',
      };
    case 'dataset_not_found':
      return {
        title: 'Dataset not found',
        tone: 'critical',
      };
    default:
      return {
        title: 'Query failed',
        tone: 'critical',
      };
  }
}

export function ErrorBanner({
  error,
  onJumpToLocation,
  onDismiss,
}: ErrorBannerProps) {
  const { title, tone, hint } = errorHeading(error);
  const hasLocation = typeof error.line === 'number' && error.line >= 1;
  const col = typeof error.column === 'number' && error.column >= 1 ? error.column : 1;

  const containerClass =
    tone === 'warning'
      ? 'border-warning/35 bg-warning-subtle text-ink'
      : 'border-critical/35 bg-critical-subtle text-ink';
  const titleClass = tone === 'warning' ? 'text-warning' : 'text-critical';
  const badgeClass =
    tone === 'warning'
      ? 'border-warning/30 bg-surface text-warning'
      : 'border-critical/30 bg-surface text-critical';

  return (
    <div
      role="alert"
      data-testid="sql-error-banner"
      data-error-code={error.code}
      className={`shrink-0 border-b px-4 py-2.5 text-xs ${containerClass}`}
    >
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0 flex-1 space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <span aria-hidden="true" className={`text-[13px] ${titleClass}`}>
              ▲
            </span>
            <span className={`font-semibold ${titleClass}`}>{title}</span>
            <span
              className={`rounded-sm border px-1.5 py-0.5 font-mono text-[13px] font-medium ${badgeClass}`}
            >
              {error.code}
            </span>
            {hasLocation && (
              <span
                data-testid="sql-error-location"
                className="tabular-nums rounded-sm border border-critical/30 bg-surface px-1.5 py-0.5 font-mono text-[13px] font-semibold text-critical"
              >
                Line {error.line}, Col {col}
              </span>
            )}
          </div>
          <p className="break-words font-mono text-xs leading-relaxed text-ink">
            {error.message}
          </p>
          {hint && <p className="text-xs text-ink-secondary">{hint}</p>}
        </div>

        <div className="flex shrink-0 items-center gap-1.5">
          {hasLocation && onJumpToLocation && (
            <button
              type="button"
              onClick={() => onJumpToLocation(error.line!, col)}
              className="rounded-sm border border-border bg-surface px-2 py-1 text-xs font-medium text-ink-secondary hover:border-border-strong hover:text-ink"
            >
              Jump to error
            </button>
          )}
          {onDismiss && (
            <button
              type="button"
              onClick={onDismiss}
              aria-label="Dismiss error"
              className="rounded-sm p-1 text-ink-muted hover:bg-surface/80 hover:text-ink"
            >
              <svg
                className="h-3.5 w-3.5"
                viewBox="0 0 16 16"
                fill="none"
                stroke="currentColor"
                strokeWidth="1.75"
                aria-hidden="true"
              >
                <path d="M4 4l8 8M12 4l-8 8" strokeLinecap="round" />
              </svg>
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
