import { createPortal } from 'react-dom';
import { semanticColors, theme } from '../../theme';
import { useFloatingPopover } from './useFloatingPopover';

export type EvidenceLevel =
  | 'randomized'
  | 'quasi_experimental'
  | 'adjusted_association'
  | 'descriptive';

export interface EvidenceBadgeProps {
  level: EvidenceLevel;
  /** Optional extra note shown inside the hover tooltip. */
  detail?: string;
  size?: 'sm' | 'md';
  className?: string;
}

const EVIDENCE_META: Record<
  EvidenceLevel,
  {
    label: string;
    bars: 1 | 2 | 3 | 4;
    hover: string;
    colors: { fg: string; bg: string; border: string };
  }
> = {
  randomized: {
    label: 'Randomized',
    bars: 4,
    hover:
      'Groups were assigned at random, so differences can be read as a causal effect.',
    colors: {
      fg: theme.colors.signal,
      bg: theme.colors.signalSubtle,
      border: theme.colors.signal,
    },
  },
  quasi_experimental: {
    label: 'Quasi-experimental',
    bars: 3,
    hover:
      'Compares a dated event or natural break against a control group over time; stronger than a raw snapshot, but relies on parallel-trends assumptions.',
    colors: semanticColors.adjusted,
  },
  adjusted_association: {
    label: 'Adjusted association',
    bars: 2,
    hover:
      'Controls for known background factors in a model, but unmeasured confounders can still explain part of the link—do not read as proven cause.',
    colors: semanticColors.caution,
  },
  descriptive: {
    label: 'Descriptive',
    bars: 1,
    hover:
      'Summarizes what happened in the observed data without isolating a cause.',
    colors: semanticColors.raw,
  },
};

const POPOVER_WIDTH_PX = 304;

export function EvidenceBadge({
  level,
  detail,
  size = 'sm',
  className = '',
}: EvidenceBadgeProps) {
  const meta = EVIDENCE_META[level];
  const palette = meta.colors;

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
      : 'px-2 py-0.5 text-[13px] gap-1.5';

  return (
    <>
      <button
        ref={triggerRef}
        type="button"
        data-evidence-level={level}
        aria-describedby={open ? popoverId : undefined}
        {...triggerProps}
        style={{
          backgroundColor: palette.bg,
          color: palette.fg,
          borderColor: palette.border,
        }}
        className={`inline-flex items-center rounded-sm border font-medium leading-tight transition-opacity hover:opacity-95 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent focus-visible:ring-offset-1 ${sizeClasses} ${className}`}
      >
        <span
          aria-hidden="true"
          className="inline-flex items-end gap-[2px]"
          title={`Evidence strength ${meta.bars} of 4`}
        >
          {[1, 2, 3, 4].map((step) => (
            <span
              key={step}
              style={{
                height: `${5 + step * 2}px`,
                width: '2.5px',
                backgroundColor:
                  step <= meta.bars ? palette.fg : theme.colors.borderStrong,
              }}
              className="inline-block rounded-[1px]"
            />
          ))}
        </span>
        <span>{meta.label}</span>
      </button>

      {open &&
        typeof document !== 'undefined' &&
        createPortal(
          <div
            ref={popoverRef}
            id={popoverId}
            role="tooltip"
            data-evidence-popover={level}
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
            <div className="flex items-center justify-between gap-2">
              <span className="font-semibold text-ink">{meta.label}</span>
              <span className="font-mono text-[13px] text-ink-muted">
                Strength {meta.bars}/4
              </span>
            </div>
            <p className="mt-1 text-[13px] text-ink-secondary">{meta.hover}</p>
            {detail && (
              <p className="mt-1.5 border-t border-border pt-1.5 text-[13px] text-ink-muted">
                {detail}
              </p>
            )}
          </div>,
          document.body,
        )}
    </>
  );
}
