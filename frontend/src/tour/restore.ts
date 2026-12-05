// The tour takes over the view, filters and card controls; closing it gives them back.
import { serializeStateToSearch, syncStateToUrl, useDashboardStore } from '../state';

type Store = ReturnType<typeof useDashboardStore.getState>;
type View = Pick<Store, 'lens' | 'filters' | 'activeNav' | 'statLabPreset' | 'returnFilters'>;

const RENDER_WAIT_MS = 2000;
const SETTLE_MS = 300;

let saved: { view: View; scrollY: number; labTab: string | null } | null = null;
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
    labTab:
      document.querySelector('[data-testid^="statlab-tab-"][aria-selected="true"]')?.getAttribute(
        'data-testid',
      ) ?? null,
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

/** Reopen the module the user had, once the Stat Lab has rendered. */
function openWhenShown(testId: string): void {
  const until = Date.now() + RENDER_WAIT_MS;
  const attempt = () => {
    const tab = document.querySelector<HTMLElement>(`[data-testid="${testId}"]`);
    if (tab) tab.click();
    else if (Date.now() < until) requestAnimationFrame(attempt);
  };
  requestAnimationFrame(attempt);
}

/** Scroll once the restored page is tall enough again, or give up and go as far as it can. */
function scrollWhenTall(top: number): void {
  const until = Date.now() + RENDER_WAIT_MS;
  const go = () => window.scrollTo({ top, behavior: 'instant' });
  const attempt = () => {
    const reachable = document.documentElement.scrollHeight - window.innerHeight >= top;
    if (!reachable && Date.now() <= until) {
      requestAnimationFrame(attempt);
      return;
    }
    go();
    // The dock's padding leaves and the tour banner returns a moment later: settle once more.
    window.setTimeout(go, SETTLE_MS);
  };
  requestAnimationFrame(attempt);
}

/** Whether the tour is holding the user's view, so what is on screen is the tour's. */
export function holdsUserView(): boolean {
  return saved !== null;
}

/**
 * Put the user back where the tour found them. Someone who has since gone elsewhere
 * or changed the filters keeps what they have. `returning` is false when a link takes
 * them on from there: then neither their module nor their scroll position comes back.
 */
export function restoreUserView({ returning }: { returning: boolean }): void {
  const before = saved;
  const cohort = tourCohort;
  const pending = undos.slice().reverse();
  forgetUserView();
  if (!before || cohortKey(useDashboardStore.getState()) !== cohort) return;
  for (const undo of pending) undo();
  // A fresh Stat Lab: the models the tour fitted are not of the user's cohort.
  useDashboardStore.setState((s) => ({ ...before.view, statLabSession: s.statLabSession + 1 }));
  syncStateToUrl(useDashboardStore.getState(), 'replace');
  if (!returning) return;
  if (before.view.activeNav === 'statlab' && before.labTab) openWhenShown(before.labTab);
  scrollWhenTall(before.scrollY);
}
