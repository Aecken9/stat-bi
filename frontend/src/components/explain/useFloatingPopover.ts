import {
  useCallback,
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
  type FocusEvent,
  type KeyboardEvent,
} from 'react';

const VIEWPORT_MARGIN = 12;
const TRIGGER_GAP = 8;
const CLOSE_DELAY_MS = 140;
const OPEN_EVENT = 'sl-explain-popover-open';

/** Module-level LIFO stack so Escape closes only the innermost open popover. */
const openPopoverStack: string[] = [];

function pushOpenStack(id: string) {
  const idx = openPopoverStack.indexOf(id);
  if (idx !== -1) openPopoverStack.splice(idx, 1);
  openPopoverStack.push(id);
}

function removeFromOpenStack(id: string) {
  const idx = openPopoverStack.indexOf(id);
  if (idx !== -1) openPopoverStack.splice(idx, 1);
}

function getFocusableElements(container: HTMLElement): HTMLElement[] {
  const nodes = container.querySelectorAll<HTMLElement>(
    'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])',
  );
  return Array.from(nodes).filter(
    (el) => el.offsetParent !== null || el === document.activeElement,
  );
}

export interface PopoverPosition {
  top: number;
  left: number;
  placement: 'top' | 'bottom';
  arrowLeft: number;
  maxHeight: number;
}

export interface UseFloatingPopoverOptions {
  /** Whether mouse hover should open the popover (true for Term/pills, false for click-only ConceptButton). */
  openOnHover?: boolean;
  /** Whether keyboard focus on the trigger automatically opens the popover. */
  openOnFocus?: boolean;
  /** Move focus into the dialog container when opened (for click-opened ConceptCards). */
  focusPopoverOnOpen?: boolean;
  /** Move focus into the dialog container when pinned via click/Enter (for Term). */
  focusPopoverOnPin?: boolean;
  /** Keep Tab/Shift+Tab cycling inside the dialog until Escape or Close (for ConceptCard dialogs). */
  trapFocus?: boolean;
  /** Preferred maximum width in CSS pixels before viewport clamping. */
  preferredWidth: number;
  /** Preferred side relative to the trigger. */
  preferredPlacement?: 'top' | 'bottom';
}

export function useFloatingPopover({
  openOnHover = true,
  openOnFocus = true,
  focusPopoverOnOpen = false,
  focusPopoverOnPin = false,
  trapFocus = false,
  preferredWidth,
  preferredPlacement = 'bottom',
}: UseFloatingPopoverOptions) {
  const instanceId = useId();
  const triggerRef = useRef<HTMLButtonElement | null>(null);
  const popoverRef = useRef<HTMLDivElement | null>(null);
  const closeTimerRef = useRef<number | null>(null);
  const pinnedRef = useRef<boolean>(false);
  const suppressedByEscRef = useRef<boolean>(false);

  const [open, setOpen] = useState(false);
  const [position, setPosition] = useState<PopoverPosition | null>(null);

  const clearCloseTimer = useCallback(() => {
    if (closeTimerRef.current !== null) {
      window.clearTimeout(closeTimerRef.current);
      closeTimerRef.current = null;
    }
  }, []);

  const closePopover = useCallback(
    (restoreFocus = false) => {
      clearCloseTimer();
      pinnedRef.current = false;
      removeFromOpenStack(instanceId);
      setOpen(false);
      if (restoreFocus) {
        triggerRef.current?.focus();
      }
    },
    [clearCloseTimer, instanceId],
  );

  const openPopover = useCallback(
    (pin = false) => {
      clearCloseTimer();
      const wasPinned = pinnedRef.current;
      if (pin) pinnedRef.current = true;
      pushOpenStack(instanceId);
      setOpen(true);
      window.dispatchEvent(
        new CustomEvent<{ id: string; trigger: HTMLElement | null }>(OPEN_EVENT, {
          detail: { id: instanceId, trigger: triggerRef.current },
        }),
      );
      if (pin && focusPopoverOnPin && !wasPinned) {
        window.requestAnimationFrame(() => {
          popoverRef.current?.focus({ preventScroll: true });
        });
      }
    },
    [clearCloseTimer, focusPopoverOnPin, instanceId],
  );

  const scheduleClose = useCallback(() => {
    if (pinnedRef.current) return;
    clearCloseTimer();
    closeTimerRef.current = window.setTimeout(() => {
      closeTimerRef.current = null;
      removeFromOpenStack(instanceId);
      setOpen(false);
    }, CLOSE_DELAY_MS);
  }, [clearCloseTimer, instanceId]);

  const computePosition = useCallback(() => {
    const trigger = triggerRef.current;
    if (!trigger) return;

    const triggerRect = trigger.getBoundingClientRect();
    const vw = window.innerWidth;
    const vh = window.innerHeight;

    const popRect = popoverRef.current?.getBoundingClientRect();
    const popWidth = Math.min(
      popRect?.width || preferredWidth,
      vw - VIEWPORT_MARGIN * 2,
    );
    const popHeight = popRect?.height || 220;

    const spaceBelow = vh - triggerRect.bottom - TRIGGER_GAP - VIEWPORT_MARGIN;
    const spaceAbove = triggerRect.top - TRIGGER_GAP - VIEWPORT_MARGIN;

    let placement: 'top' | 'bottom' = preferredPlacement;
    if (preferredPlacement === 'bottom') {
      if (spaceBelow < popHeight && spaceAbove > spaceBelow) {
        placement = 'top';
      }
    } else if (spaceAbove < popHeight && spaceBelow > spaceAbove) {
      placement = 'bottom';
    }

    const availableHeight = Math.max(
      140,
      placement === 'bottom' ? spaceBelow : spaceAbove,
    );
    const effectiveHeight = Math.min(popHeight, availableHeight);

    const top =
      placement === 'bottom'
        ? Math.min(
            triggerRect.bottom + TRIGGER_GAP,
            vh - VIEWPORT_MARGIN - effectiveHeight,
          )
        : Math.max(
            VIEWPORT_MARGIN,
            triggerRect.top - TRIGGER_GAP - effectiveHeight,
          );

    const triggerCenter = triggerRect.left + triggerRect.width / 2;
    const rawLeft = triggerCenter - popWidth / 2;
    const left = Math.max(
      VIEWPORT_MARGIN,
      Math.min(rawLeft, vw - VIEWPORT_MARGIN - popWidth),
    );
    const arrowLeft = Math.max(
      14,
      Math.min(triggerCenter - left, popWidth - 14),
    );

    setPosition({
      top,
      left,
      placement,
      arrowLeft,
      maxHeight: availableHeight,
    });
  }, [preferredPlacement, preferredWidth]);

  useLayoutEffect(() => {
    if (!open) {
      setPosition(null);
      return;
    }
    computePosition();
    const raf = window.requestAnimationFrame(() => {
      computePosition();
      if (focusPopoverOnOpen || (pinnedRef.current && focusPopoverOnPin)) {
        popoverRef.current?.focus({ preventScroll: true });
      }
    });

    const node = popoverRef.current;
    let observer: ResizeObserver | null = null;
    if (node && typeof ResizeObserver !== 'undefined') {
      observer = new ResizeObserver(() => computePosition());
      observer.observe(node);
    }

    return () => {
      window.cancelAnimationFrame(raf);
      observer?.disconnect();
    };
  }, [open, computePosition, focusPopoverOnOpen, focusPopoverOnPin]);

  // Reposition on scroll/resize while open; close innermost popover on Escape or outside pointerdown.
  useEffect(() => {
    if (!open) return;

    const handleReposition = () => computePosition();
    const handleKeyDown = (e: globalThis.KeyboardEvent) => {
      if (e.key !== 'Escape') return;
      // Only the innermost (most recently opened) popover handles Escape.
      if (
        openPopoverStack.length > 0 &&
        openPopoverStack[openPopoverStack.length - 1] !== instanceId
      ) {
        return;
      }
      e.stopPropagation();
      e.stopImmediatePropagation();
      const active = document.activeElement;
      const shouldRestoreFocus = Boolean(
        active &&
          (active === triggerRef.current ||
            popoverRef.current?.contains(active)),
      );
      suppressedByEscRef.current = shouldRestoreFocus;
      closePopover(shouldRestoreFocus);
    };
    const handlePointerDown = (e: PointerEvent) => {
      const target = e.target as Node | null;
      if (!target) return;
      if (
        triggerRef.current?.contains(target) ||
        popoverRef.current?.contains(target)
      ) {
        return;
      }
      closePopover(false);
    };
    const handleOtherOpen = (e: Event) => {
      const detail = (
        e as CustomEvent<{ id: string; trigger: HTMLElement | null }>
      ).detail;
      if (!detail || detail.id === instanceId) return;
      // Keep a parent ConceptCard open when hovering a nested VerdictPill or EvidenceBadge.
      if (detail.trigger && popoverRef.current?.contains(detail.trigger)) {
        return;
      }
      closePopover(false);
    };

    window.addEventListener('resize', handleReposition);
    window.addEventListener('scroll', handleReposition, true);
    document.addEventListener('keydown', handleKeyDown, true);
    document.addEventListener('pointerdown', handlePointerDown, true);
    window.addEventListener(OPEN_EVENT, handleOtherOpen);

    return () => {
      window.removeEventListener('resize', handleReposition);
      window.removeEventListener('scroll', handleReposition, true);
      document.removeEventListener('keydown', handleKeyDown, true);
      document.removeEventListener('pointerdown', handlePointerDown, true);
      window.removeEventListener(OPEN_EVENT, handleOtherOpen);
    };
  }, [open, computePosition, closePopover, instanceId]);

  useEffect(() => {
    return () => {
      clearCloseTimer();
      removeFromOpenStack(instanceId);
    };
  }, [clearCloseTimer, instanceId]);

  const handleTriggerMouseEnter = () => {
    if (!openOnHover) return;
    suppressedByEscRef.current = false;
    openPopover(false);
  };

  const handleTriggerMouseLeave = () => {
    if (!openOnHover) return;
    scheduleClose();
  };

  const handleTriggerClick = () => {
    suppressedByEscRef.current = false;
    if (open && pinnedRef.current) {
      closePopover(false);
    } else {
      openPopover(true);
    }
  };

  const handleTriggerFocus = () => {
    if (!openOnFocus || suppressedByEscRef.current) return;
    openPopover(false);
  };

  const handleTriggerBlur = (e: FocusEvent<HTMLButtonElement>) => {
    suppressedByEscRef.current = false;
    const next = e.relatedTarget as Node | null;
    if (next && popoverRef.current?.contains(next)) return;
    if (!pinnedRef.current) {
      closePopover(false);
    }
  };

  const handleTriggerKeyDown = (e: KeyboardEvent<HTMLButtonElement>) => {
    if (e.key === 'Escape' && open) {
      e.preventDefault();
      e.stopPropagation();
      suppressedByEscRef.current = true;
      closePopover(false);
    }
  };

  const handlePopoverMouseEnter = () => {
    if (!openOnHover) return;
    clearCloseTimer();
  };

  const handlePopoverMouseLeave = () => {
    if (!openOnHover) return;
    scheduleClose();
  };

  const handlePopoverKeyDown = (e: KeyboardEvent<HTMLDivElement>) => {
    if (!trapFocus || e.key !== 'Tab' || !popoverRef.current) return;
    const focusables = getFocusableElements(popoverRef.current);
    if (focusables.length === 0) {
      e.preventDefault();
      return;
    }
    const first = focusables[0];
    const last = focusables[focusables.length - 1];
    const active = document.activeElement;
    if (e.shiftKey) {
      if (active === first || active === popoverRef.current) {
        e.preventDefault();
        last.focus();
      }
    } else if (active === last) {
      e.preventDefault();
      first.focus();
    }
  };

  const handlePopoverBlur = (e: FocusEvent<HTMLDivElement>) => {
    const next = e.relatedTarget as Node | null;
    if (
      next &&
      (triggerRef.current?.contains(next) || popoverRef.current?.contains(next))
    ) {
      return;
    }
    if (!pinnedRef.current) {
      closePopover(false);
    }
  };

  return {
    id: `${instanceId}-popover`,
    open,
    position,
    triggerRef,
    popoverRef,
    openPopover,
    closePopover,
    triggerProps: {
      onMouseEnter: handleTriggerMouseEnter,
      onMouseLeave: handleTriggerMouseLeave,
      onClick: handleTriggerClick,
      onFocus: handleTriggerFocus,
      onBlur: handleTriggerBlur,
      onKeyDown: handleTriggerKeyDown,
    },
    popoverProps: {
      onMouseEnter: handlePopoverMouseEnter,
      onMouseLeave: handlePopoverMouseLeave,
      onKeyDown: handlePopoverKeyDown,
      onBlur: handlePopoverBlur,
    },
  };
}
