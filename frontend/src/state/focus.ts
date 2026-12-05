const FOCUS_WAIT_MS = 3000;

/** Move focus to a destination once it has rendered, so a keyboard user lands there too. */
export function focusWhenShown(selector: string): void {
  const until = Date.now() + FOCUS_WAIT_MS;
  const attempt = () => {
    const destination = document.querySelector<HTMLElement>(selector);
    if (destination) destination.focus({ preventScroll: true });
    else if (Date.now() < until) requestAnimationFrame(attempt);
  };
  requestAnimationFrame(attempt);
}

/** The open module's tab: where a handoff into the Stat Lab puts the focus. */
export function statLabTab(module: string): string {
  return `[data-testid="statlab-tab-${module}"][aria-selected="true"]`;
}
