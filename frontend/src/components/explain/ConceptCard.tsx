import { useState } from 'react';
import { createPortal } from 'react-dom';
import { getConceptEntry, type ConceptId } from '../../explain/concepts';
import { getGlossaryEntry, type TermId } from '../../explain/glossary';
import { semanticColors, theme } from '../../theme';
import { ConceptDiagram } from './ConceptDiagrams';
import { EvidenceBadge } from './EvidenceBadge';
import { useFloatingPopover } from './useFloatingPopover';
import { VerdictPill } from './VerdictPill';

export interface ConceptCardProps {
  id: ConceptId;
  onClose?: () => void;
  className?: string;
}

/**
 * Rich, plain-language concept explanation card with optional SVG diagram,
 * verdict/evidence reference guides, and inline glossary chips.
 */
export function ConceptCard({ id, onClose, className = '' }: ConceptCardProps) {
  const entry = getConceptEntry(id);
  const [selectedTermId, setSelectedTermId] = useState<TermId | null>(null);
  const selectedTerm = selectedTermId ? getGlossaryEntry(selectedTermId) : null;

  return (
    <div
      data-concept-card={id}
      className={`space-y-2.5 text-left text-xs leading-snug text-ink ${className}`}
    >
      <div className="flex items-start justify-between gap-3">
        <h4 className="text-sm font-semibold leading-snug text-ink">
          {entry.title}
        </h4>
        {onClose && (
          <button
            type="button"
            aria-label={`Close ${entry.title}`}
            onClick={onClose}
            className="shrink-0 rounded-sm px-1.5 py-0.5 text-xs leading-none text-ink-muted transition-colors hover:bg-surface-muted hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
          >
            ×
          </button>
        )}
      </div>

      <p className="text-xs font-medium leading-relaxed text-ink">
        {entry.summary}
      </p>

      {entry.diagram && <ConceptDiagram id={entry.diagram} />}

      <ul className="space-y-1 pl-4 text-[13px] leading-snug text-ink-secondary list-disc">
        {entry.keyPoints.map((point) => (
          <li key={point}>{point}</li>
        ))}
      </ul>

      <div
        className="rounded-md border px-3 py-2 text-[13px] leading-relaxed"
        style={{
          backgroundColor: semanticColors.adjusted.bg,
          borderColor: semanticColors.adjusted.border,
          color: theme.colors.textPrimary,
        }}
      >
        <span
          className="font-semibold"
          style={{ color: semanticColors.adjusted.fg }}
        >
          NovaCart example:{' '}
        </span>
        <span>{entry.example}</span>
      </div>

      {entry.showVerdictGuide && (
        <div
          data-testid="concept-verdict-guide"
          className="space-y-1.5 rounded-md border border-border bg-surface-subtle p-2.5"
        >
          <div className="text-[13px] font-semibold uppercase tracking-wider text-ink-muted">
            Verdict guide (hover or focus any pill)
          </div>
          <div className="flex flex-wrap items-center gap-1.5">
            <VerdictPill state="clear_change" direction="up" />
            <VerdictPill state="clear_change" direction="down" />
            <VerdictPill state="inconclusive" direction="down" />
            <VerdictPill state="no_meaningful_change" />
            <VerdictPill state="insufficient_data" />
          </div>
        </div>
      )}

      {entry.showEvidenceGuide && (
        <div
          data-testid="concept-evidence-guide"
          className="space-y-1.5 rounded-md border border-border bg-surface-subtle p-2.5"
        >
          <div className="text-[13px] font-semibold uppercase tracking-wider text-ink-muted">
            Evidence strength (strongest → weakest)
          </div>
          <div className="flex flex-wrap items-center gap-1.5">
            <EvidenceBadge level="randomized" />
            <EvidenceBadge level="quasi_experimental" />
            <EvidenceBadge level="adjusted_association" />
            <EvidenceBadge level="descriptive" />
          </div>
        </div>
      )}

      {entry.relatedTerms && entry.relatedTerms.length > 0 && (
        <div className="space-y-1.5 border-t border-border pt-2">
          <div className="text-[13px] font-semibold uppercase tracking-wider text-ink-muted">
            Key terms (click to preview)
          </div>
          <div className="flex flex-wrap gap-1">
            {entry.relatedTerms.map((termId) => {
              const term = getGlossaryEntry(termId);
              const active = selectedTermId === termId;
              return (
                <button
                  key={termId}
                  type="button"
                  aria-pressed={active}
                  onClick={() =>
                    setSelectedTermId((prev) => (prev === termId ? null : termId))
                  }
                  style={
                    active
                      ? {
                          backgroundColor: semanticColors.adjusted.bg,
                          borderColor: semanticColors.adjusted.fg,
                          color: semanticColors.adjusted.fg,
                        }
                      : undefined
                  }
                  className={`rounded-sm border px-2 py-0.5 text-[13px] font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent ${
                    active
                      ? ''
                      : 'border-border bg-surface text-ink-secondary hover:border-border-strong hover:text-ink'
                  }`}
                >
                  {term.label}
                </button>
              );
            })}
          </div>
          {selectedTerm && (
            <div className="rounded-md border border-border bg-surface-subtle px-2.5 py-2 text-[13px]">
              <div className="font-semibold text-ink">{selectedTerm.label}</div>
              <p className="mt-0.5 text-ink-secondary">{selectedTerm.plain}</p>
              {selectedTerm.technical && (
                <div className="mt-1 text-[13px] text-ink-muted">
                  Technical name: {selectedTerm.technical}
                </div>
              )}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

export interface ConceptButtonProps {
  /** Concept identifier from `src/explain/concepts.ts`. */
  id: ConceptId;
  /** Accessible button label; defaults to "Explain: <concept title>". */
  label?: string;
  size?: 'sm' | 'md';
  className?: string;
}

const CARD_WIDTH_PX = 436;

/**
 * Compact ⓘ trigger button that opens a non-clipping floating `<ConceptCard>` popover.
 */
export function ConceptButton({
  id,
  label,
  size = 'sm',
  className = '',
}: ConceptButtonProps) {
  const entry = getConceptEntry(id);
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
    openOnHover: false,
    openOnFocus: false,
    focusPopoverOnOpen: true,
    trapFocus: true,
    preferredWidth: CARD_WIDTH_PX,
    preferredPlacement: 'bottom',
  });

  const ariaLabel = label ?? `Explain: ${entry.title}`;
  const sizeClasses =
    size === 'md'
      ? 'h-5 w-5 text-[13px]'
      : 'h-4 w-4 text-[13px]';

  return (
    <>
      <button
        ref={triggerRef}
        type="button"
        data-concept-trigger={id}
        aria-label={ariaLabel}
        title={ariaLabel}
        aria-expanded={open}
        aria-controls={open ? popoverId : undefined}
        aria-haspopup="dialog"
        {...triggerProps}
        style={
          open
            ? {
                backgroundColor: semanticColors.adjusted.solidBg,
                borderColor: semanticColors.adjusted.solidBg,
                color: semanticColors.adjusted.solidFg,
              }
            : {
                backgroundColor: theme.colors.surfaceSubtle,
                borderColor: theme.colors.borderStrong,
                color: theme.colors.textSecondary,
              }
        }
        className={`inline-flex shrink-0 items-center justify-center rounded-full border font-sans font-semibold normal-case leading-none transition-colors hover:border-accent hover:text-accent-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent ${sizeClasses} ${className}`}
      >
        <span aria-hidden="true">i</span>
      </button>

      {open &&
        typeof document !== 'undefined' &&
        createPortal(
          <div
            ref={popoverRef}
            id={popoverId}
            role="dialog"
            aria-label={entry.title}
            data-concept-popover={id}
            tabIndex={-1}
            {...popoverProps}
            style={{
              position: 'fixed',
              top: position ? `${position.top}px` : '-9999px',
              left: position ? `${position.left}px` : '-9999px',
              width: `${CARD_WIDTH_PX}px`,
              maxWidth: 'calc(100vw - 24px)',
              maxHeight: position ? `${position.maxHeight}px` : '75vh',
              backgroundColor: theme.colors.surface,
              borderColor: theme.colors.borderStrong,
              boxShadow: theme.shadows.elevated,
              visibility: position ? 'visible' : 'hidden',
            }}
            className="z-50 overflow-y-auto rounded-lg border p-3.5 focus:outline-none"
          >
            <ConceptCard id={id} onClose={() => closePopover(true)} />
          </div>,
          document.body,
        )}
    </>
  );
}
