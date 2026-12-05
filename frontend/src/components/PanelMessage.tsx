import type { Notice } from '../state/coverage';

const ACTION =
  'rounded-sm border border-border bg-surface px-2.5 py-1 text-xs font-medium text-ink-secondary transition-colors hover:border-border-strong hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent';

/** A view with nothing to show, which is not a failure. */
export function EmptyPanel({
  notice,
  heightPx,
  actionLabel,
  onAction,
}: {
  notice: Notice;
  heightPx?: number;
  actionLabel?: string;
  onAction?: () => void;
}) {
  return (
    <div
      role="status"
      data-testid="panel-empty"
      style={heightPx ? { minHeight: `${heightPx}px` } : undefined}
      className="flex flex-col items-center justify-center gap-1 rounded-md border border-dashed border-border-strong bg-surface-subtle px-4 py-5 text-center"
    >
      <p className="text-xs font-semibold text-ink">{notice.title}</p>
      <p className="max-w-md text-xs text-ink-secondary">{notice.detail}</p>
      {onAction && actionLabel && (
        <button type="button" onClick={onAction} className={`mt-2 ${ACTION}`}>
          {actionLabel}
        </button>
      )}
    </div>
  );
}

export function ErrorPanel({
  title,
  message,
  heightPx,
  onRetry,
}: {
  title: string;
  message: string;
  heightPx?: number;
  onRetry?: () => void;
}) {
  return (
    <div
      role="alert"
      style={heightPx ? { minHeight: `${heightPx}px` } : undefined}
      className="flex flex-col items-center justify-center gap-1 rounded-md border border-critical/25 bg-critical-subtle px-4 py-5 text-center"
    >
      <p className="text-xs font-semibold text-critical">{title}</p>
      <p className="max-w-md text-xs text-ink-secondary">{message}</p>
      {onRetry && (
        <button type="button" onClick={onRetry} className={`mt-2 ${ACTION}`}>
          Retry
        </button>
      )}
    </div>
  );
}
