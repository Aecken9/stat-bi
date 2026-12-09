import { Suspense, lazy, useEffect, useId, useRef } from 'react';
import type { Dataset, SqlWorkbenchInitialQuery } from './types';

// Lazy-load the entire workbench + CodeMirror 6 bundle so the main dashboard chunk stays lean.
const LazySqlWorkbenchInner = lazy(() => import('./SqlWorkbenchInner'));

export interface SqlWorkbenchModalProps {
  open: boolean;
  /** Incremented each time the modal opens with a fresh query/trace so inner state resets cleanly. */
  sessionKey: number;
  datasets: Dataset[];
  initial: SqlWorkbenchInitialQuery;
  onClose: () => void;
  fallbackFocusSelector?: string;
}

function isElementVisible(el: HTMLElement | null): el is HTMLElement {
  if (!el || !el.isConnected) return false;
  return el.getClientRects().length > 0;
}

export function SqlWorkbenchModal({
  open,
  sessionKey,
  datasets,
  initial,
  onClose,
  fallbackFocusSelector = '[data-testid="open-sql-workbench"]',
}: SqlWorkbenchModalProps) {
  const titleId = useId();
  const dialogRef = useRef<HTMLDialogElement>(null);
  const closeButtonRef = useRef<HTMLButtonElement>(null);
  const previousFocusRef = useRef<HTMLElement | null>(null);
  const dataPopoverOpenRef = useRef<boolean>(false);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;

    if (open) {
      previousFocusRef.current =
        document.activeElement instanceof HTMLElement
          ? document.activeElement
          : null;
      if (!dialog.open) {
        dialog.showModal();
      }
    } else if (dialog.open) {
      dialog.close();
      const target = isElementVisible(previousFocusRef.current)
        ? previousFocusRef.current
        : document.querySelector<HTMLElement>(fallbackFocusSelector);
      target?.focus();
      previousFocusRef.current = null;
    }

    return () => {
      if (dialog.open) {
        dialog.close();
      }
    };
  }, [open, fallbackFocusSelector]);

  return (
    <dialog
      ref={dialogRef}
      data-testid="sql-workbench-modal"
      aria-labelledby={titleId}
      onCancel={(event) => {
        event.preventDefault();
        // If CodeMirror's autocomplete popup or the Data switcher popover is open,
        // let Escape dismiss that first instead of closing the modal.
        if (
          dataPopoverOpenRef.current ||
          dialogRef.current?.querySelector('.cm-tooltip-autocomplete')
        ) {
          return;
        }
        // First Escape while the SQL editor has focus leaves the editor without closing
        // the modal (so users don't accidentally discard an unsaved query).
        const active = document.activeElement;
        if (active instanceof HTMLElement && active.closest('.cm-editor')) {
          closeButtonRef.current?.focus();
          return;
        }
        onClose();
      }}
      onClick={(event) => {
        if (event.target === dialogRef.current) {
          onClose();
        }
      }}
      className="m-auto h-[90vh] max-h-[900px] w-[calc(100%-2rem)] max-w-[1360px] overflow-hidden rounded-lg border border-border bg-surface p-0 text-ink shadow-elevated backdrop:bg-ink/35 backdrop:backdrop-blur-[1px]"
    >
      {open && (
        <Suspense
          fallback={
            <div className="flex h-full flex-col items-center justify-center gap-2 p-8 text-xs text-ink-muted">
              <div className="h-5 w-5 animate-spin rounded-full border-2 border-border border-t-accent" />
              <span>Loading SQL Workbench…</span>
            </div>
          }
        >
          <LazySqlWorkbenchInner
            key={sessionKey}
            titleId={titleId}
            datasets={datasets}
            initial={initial}
            onClose={onClose}
            closeButtonRef={closeButtonRef}
            dataPopoverOpenRef={dataPopoverOpenRef}
          />
        </Suspense>
      )}
    </dialog>
  );
}
