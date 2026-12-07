import type { ReactNode } from 'react';
import { createPortal } from 'react-dom';
import { getGlossaryEntry, type TermId } from '../../explain/glossary';
import { theme } from '../../theme';
import { useFloatingPopover } from './useFloatingPopover';

export interface TermProps {
  /** Glossary term identifier from `src/explain/glossary.ts`. */
  id: TermId;
  /** Optional visible text; defaults to the glossary entry's plain display label. */
  children?: ReactNode;
  className?: string;
}

const POPOVER_WIDTH_PX = 336;

export function Term({ id, children, className = '' }: TermProps) {
  const entry = getGlossaryEntry(id);
  const {
    id: popoverId,
    open,
    position,
    triggerRef,
    popoverRef,
    closePopover,
    triggerProps,
    popoverProps,
  } = useFloatingPopover({
    openOnHover: true,
    openOnFocus: true,
    focusPopoverOnPin: true,
    preferredWidth: POPOVER_WIDTH_PX,
    preferredPlacement: 'bottom',
  });

  const display = children ?? entry.label;
  const bodyId = `${popoverId}-body`;

  return (
    <>
      <button
        ref={triggerRef}
        type="button"
        data-term-id={id}
        aria-expanded={open}
        aria-controls={open ? popoverId : undefined}
        aria-describedby={open ? bodyId : undefined}
        aria-haspopup="dialog"
        {...triggerProps}
        style={{ borderBottomColor: theme.colors.adjusted }}
        className={`inline cursor-help border-b border-dotted bg-transparent p-0 [font:inherit] [text-transform:inherit] [letter-spacing:inherit] text-inherit align-baseline transition-colors hover:text-accent-ink focus-visible:rounded-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent ${className}`}
      >
        {display}
      </button>

      {open &&
        typeof document !== 'undefined' &&
        createPortal(
          <div
            ref={popoverRef}
            id={popoverId}
            role="dialog"
            aria-label={`Definition of ${entry.label}`}
            data-term-popover={id}
            tabIndex={-1}
            {...popoverProps}
            style={{
              position: 'fixed',
              top: position ? `${position.top}px` : '-9999px',
              left: position ? `${position.left}px` : '-9999px',
              width: `${POPOVER_WIDTH_PX}px`,
              maxWidth: 'calc(100vw - 24px)',
              maxHeight: position ? `${position.maxHeight}px` : '70vh',
              backgroundColor: theme.colors.surface,
              borderColor: theme.colors.borderStrong,
              boxShadow: theme.shadows.elevated,
              visibility: position ? 'visible' : 'hidden',
            }}
            className="z-50 overflow-y-auto rounded-lg border p-3.5 text-left text-xs leading-relaxed text-ink focus:outline-none"
          >
            <div className="flex items-start justify-between gap-2">
              <div
                className="text-xs font-semibold leading-snug"
                style={{ color: theme.colors.textPrimary }}
              >
                {entry.label}
              </div>
              <button
                type="button"
                aria-label={`Close ${entry.label} definition`}
                onClick={() => closePopover(true)}
                className="shrink-0 rounded-sm px-1 py-0.5 text-[11px] leading-none text-ink-muted transition-colors hover:bg-surface-muted hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
              >
                ×
              </button>
            </div>

            <div id={bodyId}>
              <p className="mt-1.5 text-xs font-medium leading-relaxed text-ink">
                {entry.plain}
              </p>

              <div className="mt-2.5 space-y-2 text-[11px] leading-relaxed text-ink-secondary">
                <div>
                  <span className="font-semibold text-ink">Why it matters: </span>
                  {entry.why}
                </div>

                <div
                  className="rounded-md border px-2.5 py-2"
                  style={{
                    backgroundColor: theme.colors.adjustedSubtle,
                    borderColor: theme.colors.adjustedBorder,
                    color: theme.colors.textPrimary,
                  }}
                >
                  <span
                    className="font-semibold"
                    style={{ color: theme.colors.adjusted }}
                  >
                    NovaCart example:{' '}
                  </span>
                  <span>{entry.example}</span>
                </div>
              </div>
            </div>

            {entry.technical && (
              <div
                className="mt-2.5 flex items-center justify-between gap-2 border-t pt-2 text-[10px]"
                style={{
                  borderColor: theme.colors.border,
                  color: theme.colors.textMuted,
                }}
              >
                <span>Technical name: {entry.technical}</span>
                <span className="shrink-0 font-mono">Esc</span>
              </div>
            )}
          </div>,
          document.body,
        )}
    </>
  );
}
