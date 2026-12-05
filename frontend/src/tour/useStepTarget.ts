import { useEffect, useState, type RefObject } from 'react';
import { serializeStateToSearch, useDashboardStore, type Filters } from '../state';
import { loadPreset, TOUR_DATASET } from './audit';
import { isInBand, pickTarget, scrollIntoBand, visibleBand, type Box } from './layout';
import { applyAppState, type TourStage } from './navigation';
import { forgetUserView, noteSwitch, noteTourView, saveUserView } from './restore';
import { TOUR_STEPS, type StepControl, type TourStep } from './steps';

export interface TargetState {
  /** `away`: the user has navigated or switched something so the target is gone. */
  status: 'loading' | 'slow' | 'ready' | 'error' | 'away';
  box: Box | null;
}

const TICK_MS = 150;
const SLOW_AFTER_MS = 10000;
const RESCROLL_AFTER_MS = 1000;
/** In view this long, the target counts as reached; only a layout change moves the page again. */
const SETTLED_AFTER_MS = 1000;
const SCROLL_KEYS = new Set([
  'ArrowUp', 'ArrowDown', 'PageUp', 'PageDown', 'Home', 'End', ' ', 'Tab',
]);
const LOADING: TargetState = { status: 'loading', box: null };

function filtersKey(filters: Filters): string {
  return serializeStateToSearch({
    activeNav: 'dashboard',
    lens: 'traditional',
    filters,
    statLabPreset: null,
  });
}

/** Put the app into the step's state and return the filters its callout describes. */
async function setUpStep(step: TourStep, isCancelled: () => boolean): Promise<string | null> {
  const preset = step.view === 'statlab' ? await loadPreset('confounding') : null;
  if (isCancelled()) return null;
  const filters = preset?.filters ?? { dataset: TOUR_DATASET };
  saveUserView();
  applyAppState({ activeNav: step.view, lens: 'statistical', filters, statLabPreset: preset });
  noteTourView();
  return filtersKey(filters);
}

/**
 * Switch on the controls a step needs, one per tick. Each element is handled once,
 * so the user can flip it back; a remounted card has new elements and is set again.
 */
function switchOn(controls: StepControl[], handled: WeakSet<Element>): boolean {
  for (const control of controls) {
    const { element, isOn } = control;
    if (handled.has(element) || element.disabled) continue;
    handled.add(element);
    if (!isOn) {
      noteSwitch(control.prepareUndo());
      element.click();
      return true;
    }
  }
  return false;
}

function isSameTarget(a: TargetState, b: TargetState): boolean {
  return (
    a.status === b.status &&
    a.box?.top === b.box?.top &&
    a.box?.left === b.box?.left &&
    a.box?.width === b.box?.width &&
    a.box?.height === b.box?.height
  );
}

/**
 * Set the app up for the current step, then follow its target: wait while it
 * loads, switch on card controls, keep it clear of the tour bar and report its box.
 */
export function useStepTarget(
  stage: TourStage,
  visit: number,
  dockRef: RefObject<HTMLElement>,
): TargetState {
  const [target, setTarget] = useState<TargetState>(LOADING);

  useEffect(() => {
    setTarget(LOADING);
    // Closing the tour restores the view first; leaving it by Back keeps the URL's own.
    if (stage === null) forgetUserView();
    const step = typeof stage === 'number' ? TOUR_STEPS[stage - 1] : undefined;
    if (!step) return;

    let cancelled = false;
    let wantedFilters: string | null = null;
    let following = true;
    let layoutKey = '';
    let scrolledAt = 0;
    let inViewSince: number | null = null;
    let settled = false;
    let waitingSince = Date.now();
    const handled = new WeakSet<Element>();

    const publish = (next: TargetState) =>
      setTarget((prev) => (isSameTarget(prev, next) ? prev : next));

    const tick = () => {
      if (wantedFilters === null) {
        // Still setting up (step 5 waits for its preset); that wait counts too.
        if (Date.now() - waitingSince > SLOW_AFTER_MS) publish({ status: 'slow', box: null });
        return;
      }
      const { activeNav, lens, filters } = useDashboardStore.getState();
      const leftView =
        activeNav !== step.view ||
        filtersKey(filters) !== wantedFilters ||
        (step.requiredLens !== undefined && lens !== step.requiredLens);
      if (!leftView && step.controls && switchOn(step.controls(), handled)) return;
      // Checked after the controls, so a view the step has yet to open does not count.
      if (leftView || step.hasLeft?.()) {
        waitingSince = Date.now();
        publish({ status: 'away', box: null });
        return;
      }

      const probe = step.probe(lens);
      const now = Date.now();
      const band = visibleBand(dockRef.current?.offsetHeight ?? 0);
      const box = pickTarget(probe.candidates, band);
      if (box && following) {
        // Scroll again when late content moves or resizes the target.
        const key = [box.top + window.scrollY, box.height, band.bottom]
          .map((value) => Math.round(value / 4))
          .join(':');
        const moved = key !== layoutKey;
        if (moved) {
          layoutKey = key;
          inViewSince = null;
          settled = false;
        }
        if (isInBand(box, band)) {
          inViewSince ??= now;
          settled ||= now - inViewSince >= SETTLED_AFTER_MS;
        } else {
          inViewSince = null;
          if (moved || (!settled && now - scrolledAt > RESCROLL_AFTER_MS)) {
            scrolledAt = now;
            // A smooth scroll can stall or be overridden (Back restores the old
            // position); if the target has not moved but is still hidden, jump.
            scrollIntoBand(box, band, !moved);
          }
        }
      }

      if (probe.status !== 'loading') waitingSince = now;
      const slow = probe.status === 'loading' && now - waitingSince > SLOW_AFTER_MS;
      publish({ status: slow ? 'slow' : probe.status, box });
    };

    // Once the user scrolls or works on the page, stop moving it under them.
    const release = () => {
      following = false;
    };
    const releaseOnPointer = (event: PointerEvent) => {
      if (!dockRef.current?.contains(event.target as Node)) release();
    };
    const releaseOnKey = (event: KeyboardEvent) => {
      if (!SCROLL_KEYS.has(event.key)) return;
      // In the tour bar, Space presses a button and Tab moves between them.
      const inBar = dockRef.current?.contains(event.target as Node);
      if (inBar && (event.key === ' ' || event.key === 'Tab')) return;
      release();
    };
    const refit = () => {
      following = true;
      tick();
    };

    void setUpStep(step, () => cancelled).then((key) => {
      wantedFilters = key;
    });
    const timer = window.setInterval(tick, TICK_MS);
    window.addEventListener('scroll', tick, { passive: true, capture: true });
    window.addEventListener('resize', refit);
    window.addEventListener('wheel', release, { passive: true });
    window.addEventListener('touchmove', release, { passive: true });
    window.addEventListener('pointerdown', releaseOnPointer);
    window.addEventListener('keydown', releaseOnKey);

    return () => {
      cancelled = true;
      window.clearInterval(timer);
      window.removeEventListener('scroll', tick, { capture: true });
      window.removeEventListener('resize', refit);
      window.removeEventListener('wheel', release);
      window.removeEventListener('touchmove', release);
      window.removeEventListener('pointerdown', releaseOnPointer);
      window.removeEventListener('keydown', releaseOnKey);
    };
  }, [stage, visit, dockRef]);

  return target;
}
