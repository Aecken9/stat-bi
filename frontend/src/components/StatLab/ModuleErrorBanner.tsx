import { asSentence } from '../../api/errors';
import type { ModuleErrorState } from './types';

export interface ModuleErrorBannerProps {
  error: ModuleErrorState;
  onRetry?: () => void;
}

function errorMeta(code: string): { label: string; hint: string } {
  switch (code) {
    case 'insufficient_data':
      return {
        label: 'Insufficient Data',
        hint: 'Try widening the date range or clearing one or more global filters to increase sample size.',
      };
    case 'bad_filter':
      return {
        label: 'Invalid Parameters',
        hint: 'Check the selected metric, groups, model family, or date bounds and re-run.',
      };
    case 'dataset_not_found':
      return {
        label: 'Dataset Not Found',
        hint: 'Switch back to an available dataset in the top header bar.',
      };
    case 'request_failed':
      return {
        label: 'Connection Problem',
        hint: 'Check that the API is running, then retry.',
      };
    default:
      return {
        label: 'Analysis Error',
        hint: 'Retry; if it fails again, check that the API is running.',
      };
  }
}

export function ModuleErrorBanner({ error, onRetry }: ModuleErrorBannerProps) {
  const meta = errorMeta(error.code);
  const hint = error.hint ?? meta.hint;

  return (
    <div
      role="alert"
      aria-atomic="true"
      data-testid="statlab-error-banner"
      data-error-code={error.code}
      className="flex flex-wrap items-start justify-between gap-3 rounded-lg border border-critical/30 bg-critical-subtle px-4 py-3.5 text-xs"
    >
      <div className="min-w-0 flex-1 space-y-1">
        <div className="flex flex-wrap items-center gap-2">
          <span className="inline-flex items-center gap-1 rounded-sm border border-critical/30 bg-surface px-1.5 py-0.5 font-mono text-[13px] font-semibold text-critical">
            <span aria-hidden="true">▲</span>
            {meta.label}
          </span>
        </div>
        <p className="text-sm font-medium text-ink">{asSentence(error.message)}</p>
        <p className="text-xs text-ink-secondary">{asSentence(hint)}</p>
      </div>

      {onRetry && (
        <button
          type="button"
          onClick={onRetry}
          className="shrink-0 rounded-sm border border-critical/30 bg-surface px-3 py-1.5 text-xs font-medium text-critical transition-colors hover:bg-surface-subtle focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
        >
          Retry
        </button>
      )}
    </div>
  );
}
