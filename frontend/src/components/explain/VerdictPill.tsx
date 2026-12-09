import { createPortal } from 'react-dom';
import { semanticColors, theme } from '../../theme';
import { useFloatingPopover } from './useFloatingPopover';

export type VerdictState =
  | 'clear_change'
  | 'inconclusive'
  | 'no_meaningful_change'
  | 'insufficient_data';

export type VerdictDirection = 'up' | 'down' | 'neutral';

export interface VerdictPillProps {
  state: VerdictState;
  direction?: VerdictDirection;
  /** Optional custom display text; defaults to the standard plain-language verdict label. */
  label?: string;
  /** Optional context sentence shown inside the hover popover (e.g. CI or threshold). */
  detail?: string;
  size?: 'sm' | 'md';
  className?: string;
}

const VERDICT_COPY: Record<
  VerdictState,
  { label: string; hover: string }
> = {
  clear_change: {
    label: 'Clear change',
    hover:
      'The confidence interval excludes zero and is not entirely inside the smallest change worth acting on: a gap this large would rarely appear by chance alone if nothing had really changed.',
  },
  inconclusive: {
    label: 'Inconclusive',
    hover:
      'The confidence interval includes zero and extends past the smallest change worth acting on—there is not enough evidence yet to call the move real or rule it out.',
  },
  no_meaningful_change: {
    label: 'No meaningful change',
    hover:
      'The entire confidence interval lies inside the smallest change worth acting on (even if it excludes zero), so any real difference is practically negligible.',
  },
  insufficient_data: {
    label: 'Insufficient data',
    hover:
      'Too few observations or groups are available in this slice to run a reliable statistical check.',
  },
};

function directionArrow(state: VerdictState, direction: VerdictDirection): string {
  if (state === 'no_meaningful_change') return '≈';
  if (state === 'insufficient_data') return '—';
  if (direction === 'up') return '▲';
  if (direction === 'down') return '▼';
  return state === 'clear_change' ? '●' : '◌';
}

function pillStyles(state: VerdictState, direction: VerdictDirection) {
  const dirRole =
    direction === 'up'
      ? semanticColors.up
      : direction === 'down'
        ? semanticColors.down
        : state === 'clear_change'
          ? semanticColors.adjusted
          : semanticColors.caution;

  switch (state) {
    case 'clear_change':
      return {
        backgroundColor: dirRole.solidBg,
        color: dirRole.solidFg,
        borderColor: dirRole.solidBg,
        borderStyle: 'solid' as const,
      };
    case 'inconclusive':
      return {
        backgroundColor: theme.colors.surface,
        color: dirRole.fg,
        borderColor: dirRole.fg,
        borderStyle: 'solid' as const,
      };
    case 'no_meaningful_change':
      return {
        backgroundColor: semanticColors.neutral.bg,
        color: semanticColors.neutral.fg,
        borderColor: semanticColors.neutral.border,
        borderStyle: 'solid' as const,
      };
    case 'insufficient_data':
    default:
      return {
        backgroundColor: semanticColors.caution.bg,
        color: semanticColors.caution.fg,
        borderColor: semanticColors.caution.fg,
        borderStyle: 'dashed' as const,
      };
  }
}

const POPOVER_WIDTH_PX = 296;

export function VerdictPill({
  state,
  direction = 'neutral',
  label,
  detail,
  size = 'sm',
  className = '',
}: VerdictPillProps) {
  const copy = VERDICT_COPY[state];
  const displayLabel = label ?? copy.label;
  const arrow = directionArrow(state, direction);
  const style = pillStyles(state, direction);

  const {
    id: popoverId,
    open,
    position,
    triggerRef,
    popoverRef,
    triggerProps,
    popoverProps,
  } = useFloatingPopover({
    openOnHover: true,
    openOnFocus: true,
    preferredWidth: POPOVER_WIDTH_PX,
    preferredPlacement: 'top',
  });

  const sizeClasses =
    size === 'md'
      ? 'px-2.5 py-1 text-xs gap-1.5'
      : 'px-2 py-0.5 text-[13px] gap-1';

  const dirAccessibleText =
    state === 'clear_change' || state === 'inconclusive'
      ? direction === 'up'
        ? ' (up)'
        : direction === 'down'
          ? ' (down)'
          : ''
      : '';

  return (
    <>
      <button
        ref={triggerRef}
        type="button"
        data-verdict-state={state}
        data-verdict-direction={direction}
        aria-describedby={open ? popoverId : undefined}
        {...triggerProps}
        style={{
          ...style,
          borderWidth: '1.5px',
        }}
        className={`inline-flex items-center rounded-full font-semibold leading-tight transition-opacity hover:opacity-95 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent focus-visible:ring-offset-1 ${sizeClasses} ${className}`}
      >
        <span aria-hidden="true" className="text-[13px] leading-none">
          {arrow}
        </span>
        <span>{displayLabel}</span>
        {dirAccessibleText && <span className="sr-only">{dirAccessibleText}</span>}
      </button>

      {open &&
        typeof document !== 'undefined' &&
        createPortal(
          <div
            ref={popoverRef}
            id={popoverId}
            role="tooltip"
            data-verdict-popover={state}
            {...popoverProps}
            style={{
              position: 'fixed',
              top: position ? `${position.top}px` : '-9999px',
              left: position ? `${position.left}px` : '-9999px',
              width: `${POPOVER_WIDTH_PX}px`,
              maxWidth: 'calc(100vw - 24px)',
              backgroundColor: theme.colors.surface,
              borderColor: theme.colors.borderStrong,
              boxShadow: theme.shadows.elevated,
              visibility: position ? 'visible' : 'hidden',
            }}
            className="z-[60] rounded-md border px-3 py-2 text-left text-xs leading-relaxed text-ink"
          >
            <div className="font-semibold text-ink">{displayLabel}</div>
            <p className="mt-1 text-[13px] text-ink-secondary">{copy.hover}</p>
            {detail && (
              <p className="mt-1.5 border-t border-border pt-1.5 text-[13px] tabular-nums text-ink-muted">
                {detail}
              </p>
            )}
          </div>,
          document.body,
        )}
    </>
  );
}
