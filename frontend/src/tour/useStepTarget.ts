import { useEffect, useState, type RefObject } from 'react';
import { useDashboardStore } from '../state';
import { loadPreset, TOUR_DATASET } from './audit';
import { isInBand, pickTarget, scrollIntoBand, visibleBand, type Box } from './layout';
import { applyAppState, type TourStage } from './navigation';
import { TOUR_STEPS, type StepControl, type TourStep } from './steps';

export interface TargetState {
  /** `away`: the user has navigated or switched something so the target is gone. */
  status: 'loading' | 'slow' | 'ready' | 'error' | 'away';
  box: Box | null;
}

const TICK_MS = 150;
const SLOW_AFTER_MS = 10000;
const RESCROLL_AFTER_MS = 1000;
const SCROLL_KEYS = new Set(['ArrowUp', 'ArrowDown', 'PageUp', 'PageDown', 'Home', 'End', ' ']);
const LOADING: TargetState = { status: 'loading', box: null };

async function setUpStep(step: TourStep, isCancelled: () => boolean): Promise<void> {
  const preset = step.view === 'statlab' ? await loadPreset('confounding') : null;
  if (isCancelled()) return;
  applyAppState({
    activeNav: step.view,
    lens: 'statistical',
    filters: preset?.filters ?? { dataset: TOUR_DATASET },
    statLabPreset: preset,
  });
}

/**
 * Switch on the controls a step needs, one per tick. Each element is handled once,
 * so the user can flip it back; a remounted card has new elements and is set again.
 */
function switchOn(controls: StepControl[], handled: WeakSet<Element>): boolean {
  for (const { element, isOn } of controls) {
    if (handled.has(element) || element.disabled) continue;
    handled.add(element);
    if (!isOn) {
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
    const step = typeof stage === 'number' ? TOUR_STEPS[stage - 1] : undefined;
    if (!step) return;

    let cancelled = false;
    let prepared = false;
    let following = true;
    let layoutKey = '';
    let scrolledAt = 0;
    let waitingSince = Date.now();
    const handled = new WeakSet<Element>();

    const publish = (next: TargetState) =>
      setTarget((prev) => (isSameTarget(prev, next) ? prev : next));

    const tick = () => {
      if (!prepared) return;
      const { activeNav, lens, filters } = useDashboardStore.getState();
      if (
        activeNav !== step.view ||
        filters.dataset !== TOUR_DATASET ||
        (step.requiredLens && lens !== step.requiredLens)
      ) {
        publish({ status: 'away', box: null });
        return;
      }

      const probe = step.probe(lens);
      if (probe.status === 'ready' && step.controls && switchOn(step.controls(), handled)) {
        return;
      }

      const now = Date.now();
      const band = visibleBand(dockRef.current?.offsetHeight ?? 0);
      const box = pickTarget(probe.candidates, band);
      if (box && following) {
        // Scroll again when late content moves or resizes the target.
        const key = [box.top + window.scrollY, box.height, band.bottom]
          .map((value) => Math.round(value / 4))
          .join(':');
        const moved = key !== layoutKey;
        layoutKey = key;
        if (!isInBand(box, band) && (moved || now - scrolledAt > RESCROLL_AFTER_MS)) {
          scrolledAt = now;
          // A smooth scroll can stall or be overridden (Back restores the old
          // position); if the target has not moved but is still hidden, jump.
          scrollIntoBand(box, band, !moved);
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
      if (SCROLL_KEYS.has(event.key) && !dockRef.current?.contains(event.target as Node)) {
        release();
      }
    };
    const refit = () => {
      following = true;
      tick();
    };

    void setUpStep(step, () => cancelled).then(() => {
      prepared = !cancelled;
      waitingSince = Date.now();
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
