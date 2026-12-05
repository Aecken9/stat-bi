// The tour takes over the view, filters and card controls; closing it gives them back.
import { serializeStateToSearch, syncStateToUrl, useDashboardStore } from '../state';

type Store = ReturnType<typeof useDashboardStore.getState>;
type View = Pick<Store, 'lens' | 'filters' | 'activeNav' | 'statLabPreset' | 'returnFilters'>;

const SCROLL_WAIT_MS = 2000;

let saved: { view: View; scrollY: number } | null = null;
let tourCohort: string | null = null;
const undos: (() => void)[] = [];

/** Where the app is and what it filters. The lens is left out: step 1 invites flipping it. */
function cohortKey({ activeNav, filters }: Store): string {
  return serializeStateToSearch({ activeNav, filters, lens: 'traditional', statLabPreset: null });
}

/** Keep the user's own view; later calls during the same tour change nothing. */
export function saveUserView(): void {
  if (saved) return;
  const { lens, filters, activeNav, statLabPreset, returnFilters } = useDashboardStore.getState();
  saved = {
    view: { lens, filters, activeNav, statLabPreset, returnFilters },
    scrollY: window.scrollY,
  };
}

/** Call after the tour has set up a step. */
export function noteTourView(): void {
  tourCohort = cohortKey(useDashboardStore.getState());
}

/** How to put back a card control the tour switched. */
export function noteSwitch(undo: () => void): void {
  undos.push(undo);
}

export function forgetUserView(): void {
  saved = null;
  tourCohort = null;
  undos.length = 0;
}

/** Scroll once the restored page is tall enough again, or give up and go as far as it can. */
function scrollWhenTall(top: number): void {
  const until = Date.now() + SCROLL_WAIT_MS;
  const attempt = () => {
    const reachable = document.documentElement.scrollHeight - window.innerHeight >= top;
    if (reachable || Date.now() > until) window.scrollTo({ top, behavior: 'instant' });
    else requestAnimationFrame(attempt);
  };
  requestAnimationFrame(attempt);
}

/**
 * Put the user back where the tour found them. Someone who has since gone elsewhere
 * or changed the filters keeps what they have.
 */
export function restoreUserView({ scroll }: { scroll: boolean }): void {
  const before = saved;
  const cohort = tourCohort;
  const pending = undos.slice().reverse();
  forgetUserView();
  if (!before || cohortKey(useDashboardStore.getState()) !== cohort) return;
  for (const undo of pending) undo();
  useDashboardStore.setState(before.view);
  syncStateToUrl(useDashboardStore.getState(), 'replace');
  if (scroll) scrollWhenTall(before.scrollY);
}
