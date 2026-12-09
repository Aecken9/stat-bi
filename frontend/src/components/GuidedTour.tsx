import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { useDashboardStore } from '../state';
import { TOUR_DATASET, useTourAudit } from '../tour/audit';
import { DOCK_OFFSET_PX, type Box } from '../tour/layout';
import { useTourPosition } from '../tour/navigation';
import { restoreUserView, saveUserView } from '../tour/restore';
import { TourDock } from '../tour/TourDock';
import { useStepTarget } from '../tour/useStepTarget';

const SPOTLIGHT_PAD_PX = 6;

function Spotlight({ box }: { box: Box }) {
  return (
    <div
      aria-hidden="true"
      data-testid="tour-spotlight"
      style={{
        top: box.top - SPOTLIGHT_PAD_PX,
        left: box.left - SPOTLIGHT_PAD_PX,
        width: box.width + SPOTLIGHT_PAD_PX * 2,
        height: box.height + SPOTLIGHT_PAD_PX * 2,
        boxShadow: '0 0 0 9999px rgb(var(--sl-text-primary) / 0.28)',
      }}
      className="pointer-events-none fixed z-40 rounded-lg border-2 border-accent ring-4 ring-accent/20"
    />
  );
}

/** Launcher plus the five-step recruiter tour. Mounted beside `<App />`. */
export function GuidedTour() {
  const { stage, visit, goTo, exit } = useTourPosition();
  const active = stage !== null;
  const audit = useTourAudit(active, visit);
  const dockRef = useRef<HTMLDivElement>(null);
  const target = useStepTarget(stage, visit, dockRef);
  const launcherRef = useRef<HTMLButtonElement>(null);
  const [slot, setSlot] = useState<Element | null>(null);
  const [restoreFocus, setRestoreFocus] = useState(false);

  // App renders in the same commit, so its slot exists by the time effects run.
  useEffect(() => {
    setSlot(document.querySelector('[data-slot="guided-tour"]'));
  }, []);

  const exitToLauncher = useCallback(() => {
    exit();
    restoreUserView({ returning: true });
    setRestoreFocus(true);
  }, [exit]);

  // A summary link goes somewhere new, from the user's own filters.
  const leaveForLink = useCallback(
    (options: { returning: boolean }) => {
      exit();
      restoreUserView(options);
    },
    [exit],
  );

  const onDemoData = useDashboardStore((s) => s.filters.dataset === TOUR_DATASET);

  useEffect(() => {
    if (restoreFocus && !active) {
      launcherRef.current?.focus({ preventScroll: true });
      setRestoreFocus(false);
    }
  }, [restoreFocus, active]);

  useEffect(() => {
    if (!active) return;
    function handleKeyDown(event: KeyboardEvent) {
      // An open filter menu or the SQL drawer takes Escape first.
      if (event.key !== 'Escape' || event.defaultPrevented) return;
      if (document.querySelector('dialog[open]')) return;
      exitToLauncher();
    }
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [active, exitToLauncher]);

  // Reserve room under the page so any target can scroll clear of the tour bar.
  useLayoutEffect(() => {
    const dock = dockRef.current;
    if (!active || !dock) return;
    // On <main>, inside the app's columns, so the sidebar stays put down to the last row.
    const page = document.querySelector<HTMLElement>('main') ?? document.body;
    const reserve = () => {
      page.style.paddingBottom = `${dock.offsetHeight + DOCK_OFFSET_PX * 2}px`;
    };
    reserve();
    const observer = new ResizeObserver(reserve);
    observer.observe(dock);
    return () => {
      observer.disconnect();
      page.style.paddingBottom = '';
    };
  }, [active]);

  if (stage !== null) {
    return (
      <>
        {typeof stage === 'number' && target.box && <Spotlight box={target.box} />}
        <TourDock
          ref={dockRef}
          stage={stage}
          audit={audit}
          target={target}
          onGoTo={goTo}
          onExit={exitToLauncher}
          onLeave={leaveForLink}
        />
      </>
    );
  }

  const launcher = (
    <div
      data-testid="tour-launcher-bar"
      role="region"
      aria-label="Guided tour invitation"
      className="flex flex-wrap items-center justify-between gap-2 border-b border-border bg-accent-subtle px-6 py-2 text-xs"
    >
      <span className="text-ink-secondary">
        <span className="font-medium text-ink">New here?</span>{' '}
        {onDemoData
          ? 'See what a standard dashboard gets wrong about NovaCart, and how the statistics catch it.'
          : 'The tour shows the Statistical Lens on the built-in NovaCart demo, then brings you back.'}
      </span>
      <button
        ref={launcherRef}
        type="button"
        data-testid="tour-launcher"
        onClick={() => {
          // Note the page before this bar leaves it and shifts what is on screen.
          saveUserView();
          goTo(1);
        }}
        className="rounded-sm bg-accent px-3 py-1 text-xs font-semibold text-surface shadow-card transition-colors hover:bg-accent-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent focus-visible:ring-offset-2"
      >
        Take the 2-minute tour
      </button>
    </div>
  );

  return slot ? (
    createPortal(launcher, slot)
  ) : (
    <div className="fixed bottom-3 right-3 z-40 shadow-elevated">{launcher}</div>
  );
}
