import { useCallback, useEffect, useRef, useState } from 'react';
import {
  parseStateFromSearch,
  serializeStateToSearch,
  useDashboardStore,
  type UrlSyncedState,
} from '../state';
import { TOUR_STEPS } from './steps';

/** 1-based step number or the closing summary; null when the tour is closed. */
export type ActiveStage = number | 'summary';
export type TourStage = ActiveStage | null;

interface TourPosition {
  stage: TourStage;
  /** Bumped on every arrival, so returning to a step sets it up again. */
  visit: number;
}

function readStage(search: string): TourStage {
  const params = new URLSearchParams(search);
  if (params.get('tour') !== '1') return null;
  const raw = params.get('tour_step');
  if (raw === 'summary') return 'summary';
  const step = Number(raw);
  return Number.isInteger(step) && step >= 1 && step <= TOUR_STEPS.length ? step : 1;
}

function urlForStage(stage: TourStage): string {
  const params = new URLSearchParams(window.location.search);
  if (stage === null) {
    params.delete('tour');
    params.delete('tour_step');
  } else {
    params.set('tour', '1');
    params.set('tour_step', String(stage));
  }
  const query = params.toString();
  return `${window.location.pathname}${query ? `?${query}` : ''}${window.location.hash}`;
}

function replaceStage(stage: TourStage): void {
  window.history.replaceState(window.history.state, '', urlForStage(stage));
}

/**
 * Tour position mirrored in `?tour=1&tour_step=…`. Each move adds exactly one
 * history entry, so Back and Forward walk the steps.
 */
export function useTourPosition() {
  const [position, setPosition] = useState<TourPosition>(() => ({
    stage: readStage(window.location.search),
    visit: 0,
  }));
  const exited = useRef(false);

  const goTo = useCallback((stage: ActiveStage) => {
    exited.current = false;
    window.history.pushState(window.history.state, '', urlForStage(stage));
    setPosition((prev) => ({ stage, visit: prev.visit + 1 }));
  }, []);

  const exit = useCallback(() => {
    exited.current = true;
    replaceStage(null);
    setPosition((prev) => ({ stage: null, visit: prev.visit + 1 }));
  }, []);

  useEffect(() => {
    function handlePopState() {
      const stage = readStage(window.location.search);
      // After Exit, older entries still carry tour params; they must not reopen it.
      if (stage !== null && exited.current) {
        replaceStage(null);
        return;
      }
      setPosition((prev) => (prev.stage === stage ? prev : { stage, visit: prev.visit + 1 }));
    }
    window.addEventListener('popstate', handlePopState);
    return () => window.removeEventListener('popstate', handlePopState);
  }, []);

  // Normalise a hand-typed `?tour=1` or an out-of-range step.
  useEffect(() => {
    if (position.stage !== null) replaceStage(position.stage);
  }, [position.stage]);

  return { ...position, goTo, exit };
}

/**
 * Put the app into `target` without adding a history entry (the tour has already
 * added one). `openStatLabWithPreset` and `setActiveNav` would push a second
 * entry, so a view change writes the URL and calls `hydrateFromUrl` instead.
 * The Stat Lab is always re-hydrated: its new preset object makes the module run
 * the preset again, replacing any model the user has fitted since.
 */
export function applyAppState(target: UrlSyncedState): void {
  const store = useDashboardStore.getState();
  const wanted = parseStateFromSearch(serializeStateToSearch(target));
  const wantedKey = serializeStateToSearch(wanted);
  if (wanted.activeNav !== 'statlab') {
    if (serializeStateToSearch(store) === wantedKey) return;

    // A lens-only change keeps the filters object, so the app refetches less.
    if (serializeStateToSearch({ ...store, lens: wanted.lens }) === wantedKey) {
      store.setLens(wanted.lens);
      return;
    }
  }

  const search = serializeStateToSearch(wanted, window.location.search);
  window.history.replaceState(
    { statLabPreset: wanted.statLabPreset },
    '',
    `${window.location.pathname}${search}${window.location.hash}`,
  );
  store.hydrateFromUrl(search);
}
