import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
} from 'react';
import { createPortal } from 'react-dom';
import { useDashboardStore } from '../state/lens';
import {
  computeTourBarPosition,
  MOBILE_LATENCY_PRESET,
  scrollTargetIntoView,
  toRectBox,
  TOUR_STEPS,
  type BarPosition,
  type RectBox,
  type StepActionTracker,
} from '../tour';

type TourStage = number | 'summary' | null;

const TARGET_LOAD_TIMEOUT_MS = 12000;
const FALLBACK_BAR_SIZE = { width: 440, height: 184 };

function parseStageFromSearch(search: string): TourStage {
  const params = new URLSearchParams(search);
  if (params.get('tour') !== '1') return null;
  const rawStep = params.get('tour_step');
  if (rawStep === 'summary') return 'summary';
  if (rawStep !== null) {
    const parsed = Number.parseInt(rawStep, 10);
    if (Number.isInteger(parsed) && parsed >= 1 && parsed <= TOUR_STEPS.length) {
      return parsed - 1;
    }
  }
  return 0;
}

function writeTourSearch(
  stage: Exclude<TourStage, null>,
  mode: 'push' | 'replace',
): void {
  if (typeof window === 'undefined') return;
  const params = new URLSearchParams(window.location.search);
  params.set('tour', '1');
  params.set(
    'tour_step',
    stage === 'summary' ? 'summary' : String(stage + 1),
  );
  const qs = params.toString();
  const nextUrl = `${window.location.pathname}${qs ? `?${qs}` : ''}${window.location.hash}`;
  const currentUrl = `${window.location.pathname}${window.location.search}${window.location.hash}`;
  if (nextUrl === currentUrl) return;
  if (mode === 'push') {
    window.history.pushState(window.history.state, '', nextUrl);
  } else {
    window.history.replaceState(window.history.state, '', nextUrl);
  }
}

function stripTourFromUrl(): void {
  if (typeof window === 'undefined') return;
  const params = new URLSearchParams(window.location.search);
  const hadTour = params.has('tour') || params.has('tour_step');
  if (!hadTour) return;
  params.delete('tour');
  params.delete('tour_step');
  const qs = params.toString();
  const nextUrl = `${window.location.pathname}${qs ? `?${qs}` : ''}${window.location.hash}`;
  window.history.replaceState(window.history.state, '', nextUrl);
}

function getHeaderSafeTop(): number {
  const header = document.querySelector('header');
  if (!header) return 16;
  const rect = header.getBoundingClientRect();
  return Math.max(16, Math.round(rect.bottom + 8));
}

export function GuidedTour() {
  const [slotElement, setSlotElement] = useState<Element | null>(null);
  const [stage, setStage] = useState<TourStage>(() =>
    typeof window === 'undefined' ? null : parseStageFromSearch(window.location.search),
  );
  const [loadingTarget, setLoadingTarget] = useState<boolean>(false);
  const [targetElement, setTargetElement] = useState<HTMLElement | null>(null);
  const [targetRect, setTargetRect] = useState<RectBox | null>(null);
  const [barSize, setBarSize] = useState<{ width: number; height: number }>(
    FALLBACK_BAR_SIZE,
  );

  const launcherRef = useRef<HTMLButtonElement | null>(null);
  const tourBarRef = useRef<HTMLDivElement | null>(null);
  const abortControllerRef = useRef<AbortController | null>(null);
  const actionTrackerRef = useRef<StepActionTracker>({});
  const scrolledStageRef = useRef<TourStage>(null);

  const activeStep =
    typeof stage === 'number' ? TOUR_STEPS[stage] ?? null : null;

  // Discover App.tsx's [data-slot="guided-tour"] after mount (sibling render in main.tsx).
  useEffect(() => {
    const slot = document.querySelector('[data-slot="guided-tour"]');
    if (slot) {
      setSlotElement(slot);
      return;
    }
    const observer = new MutationObserver(() => {
      const found = document.querySelector('[data-slot="guided-tour"]');
      if (found) {
        setSlotElement(found);
        observer.disconnect();
      }
    });
    observer.observe(document.body, { childList: true, subtree: true });
    return () => observer.disconnect();
  }, []);

  const exitTour = useCallback((restoreFocus = true) => {
    abortControllerRef.current?.abort();
    setStage(null);
    setTargetElement(null);
    setTargetRect(null);
    setLoadingTarget(false);
    stripTourFromUrl();
    if (restoreFocus) {
      window.requestAnimationFrame(() => {
        launcherRef.current?.focus();
      });
    }
  }, []);

  const startTour = useCallback(() => {
    writeTourSearch(0, 'push');
    setStage(0);
  }, []);

  const goToStage = useCallback((nextStage: Exclude<TourStage, null>) => {
    // Step 5 calls openStatLabWithPreset which pushes a history entry on view change;
    // defer pushing/replacing tour_step=5 until setup runs so Back/Forward stay 1:1.
    const store = useDashboardStore.getState();
    const step5WillPush =
      nextStage === 4 &&
      (store.activeNav !== 'statlab' ||
        store.statLabPreset?.module !== 'regression');

    if (!step5WillPush) {
      writeTourSearch(nextStage, 'push');
    }
    setStage(nextStage);
  }, []);

  // Reconcile tour stage with browser Back/Forward navigation.
  useEffect(() => {
    function handlePopState() {
      const next = parseStageFromSearch(window.location.search);
      setStage(next);
      if (next === null) {
        abortControllerRef.current?.abort();
        setTargetElement(null);
        setTargetRect(null);
        setLoadingTarget(false);
      }
    }
    window.addEventListener('popstate', handlePopState);
    return () => window.removeEventListener('popstate', handlePopState);
  }, []);

  // Esc key closes the tour (unless a native <dialog open> such as SqlDrawer is active).
  useEffect(() => {
    if (stage === null) return;
    function handleKeyDown(event: KeyboardEvent) {
      if (event.key !== 'Escape') return;
      if (document.querySelector('dialog[open]')) return;
      event.preventDefault();
      exitTour(true);
    }
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [stage, exitTour]);

  // Run current step setup, await async/loading target, apply card controls, and track DOM.
  useEffect(() => {
    abortControllerRef.current?.abort();

    if (stage === null || stage === 'summary' || !activeStep) {
      setTargetElement(null);
      setTargetRect(null);
      setLoadingTarget(false);
      scrolledStageRef.current = stage;
      return;
    }

    const controller = new AbortController();
    abortControllerRef.current = controller;
    actionTrackerRef.current = {};
    scrolledStageRef.current = null;
    setTargetElement(null);
    setTargetRect(null);
    setLoadingTarget(true);

    let settled = false;
    let observer: MutationObserver | null = null;
    let pollTimer: number | null = null;
    let timeoutTimer: number | null = null;
    let scrollSettleTimer: number | null = null;

    const cleanupWatchers = () => {
      observer?.disconnect();
      observer = null;
      if (pollTimer !== null) {
        window.clearInterval(pollTimer);
        pollTimer = null;
      }
      if (timeoutTimer !== null) {
        window.clearTimeout(timeoutTimer);
        timeoutTimer = null;
      }
      if (scrollSettleTimer !== null) {
        window.clearTimeout(scrollSettleTimer);
        scrollSettleTimer = null;
      }
    };

    const syncTargetElement = () => {
      if (controller.signal.aborted) return;
      if (!activeStep.isReady()) return;

      activeStep.applyCardControls?.(actionTrackerRef.current);

      const found = activeStep.findTarget() ?? activeStep.fallbackTarget();
      if (!found) return;

      setTargetElement((prev) => (prev === found ? prev : found));
      setLoadingTarget(false);
      setTargetRect(toRectBox(found.getBoundingClientRect()));

      if (scrolledStageRef.current !== stage) {
        scrolledStageRef.current = stage;
        scrollTargetIntoView(
          found,
          getHeaderSafeTop(),
          tourBarRef.current?.offsetWidth ?? FALLBACK_BAR_SIZE.width,
          tourBarRef.current?.offsetHeight ?? FALLBACK_BAR_SIZE.height,
          activeStep.preferredPlacement,
        );
        scrollSettleTimer = window.setTimeout(() => {
          if (!controller.signal.aborted) {
            setTargetRect(toRectBox(found.getBoundingClientRect()));
          }
        }, 380);
      }

      if (!settled) {
        settled = true;
        if (timeoutTimer !== null) {
          window.clearTimeout(timeoutTimer);
          timeoutTimer = null;
        }
        if (pollTimer !== null) {
          window.clearInterval(pollTimer);
          pollTimer = null;
        }
      }
    };

    activeStep
      .setup(controller.signal)
      .then(() => {
        if (controller.signal.aborted) return;
        writeTourSearch(stage, 'replace');
        syncTargetElement();

        observer = new MutationObserver(() => {
          syncTargetElement();
        });
        observer.observe(document.body, {
          childList: true,
          subtree: true,
          attributes: true,
          attributeFilter: [
            'aria-busy',
            'aria-pressed',
            'aria-checked',
            'hidden',
            'class',
          ],
        });

        pollTimer = window.setInterval(syncTargetElement, 150);
        timeoutTimer = window.setTimeout(() => {
          if (controller.signal.aborted || settled) return;
          const fallback =
            activeStep.findTarget() ?? activeStep.fallbackTarget();
          setTargetElement(fallback);
          setTargetRect(
            fallback ? toRectBox(fallback.getBoundingClientRect()) : null,
          );
          setLoadingTarget(false);
          if (pollTimer !== null) {
            window.clearInterval(pollTimer);
            pollTimer = null;
          }
        }, TARGET_LOAD_TIMEOUT_MS);
      })
      .catch(() => {
        if (controller.signal.aborted) return;
        setLoadingTarget(false);
      });

    return () => {
      controller.abort();
      cleanupWatchers();
    };
  }, [stage, activeStep]);

  // Keep targetRect synced on scroll, window resize, and target element resize (Plotly).
  useEffect(() => {
    if (!targetElement) return;

    const updateRect = () => {
      if (!targetElement.isConnected) return;
      setTargetRect(toRectBox(targetElement.getBoundingClientRect()));
    };

    updateRect();
    const resizeObserver = new ResizeObserver(updateRect);
    resizeObserver.observe(targetElement);
    window.addEventListener('scroll', updateRect, {
      passive: true,
      capture: true,
    });
    window.addEventListener('resize', updateRect);

    return () => {
      resizeObserver.disconnect();
      window.removeEventListener('scroll', updateRect, { capture: true });
      window.removeEventListener('resize', updateRect);
    };
  }, [targetElement]);

  // Measure tour bar dimensions so collision avoidance adapts to actual text height.
  useLayoutEffect(() => {
    const el = tourBarRef.current;
    if (!el || stage === null) return;

    const measure = () => {
      const rect = el.getBoundingClientRect();
      if (rect.width > 0 && rect.height > 0) {
        setBarSize((prev) =>
          Math.abs(prev.width - rect.width) < 1 &&
          Math.abs(prev.height - rect.height) < 1
            ? prev
            : { width: rect.width, height: rect.height },
        );
      }
    };

    measure();
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    return () => ro.disconnect();
  }, [stage, loadingTarget]);

  const handleOpenMobileLatency = useCallback(() => {
    useDashboardStore.getState().openStatLabWithPreset(MOBILE_LATENCY_PRESET);
    exitTour(false);
  }, [exitTour]);

  const handleOpenDataTab = useCallback(() => {
    useDashboardStore.getState().setActiveNav('data');
    exitTour(false);
  }, [exitTour]);

  const barPosition: BarPosition =
    typeof window === 'undefined' || stage === null || stage === 'summary'
      ? {
          top: 96,
          left: 24,
          placement: 'floating',
        }
      : computeTourBarPosition({
          targetRect,
          barWidth: barSize.width,
          barHeight: barSize.height,
          viewportWidth: window.innerWidth,
          viewportHeight: window.innerHeight,
          safeTop: getHeaderSafeTop(),
          preferredPlacement: activeStep?.preferredPlacement ?? 'bottom',
        });

  const launcherContent =
    stage === null ? (
      <div
        data-testid="tour-launcher-bar"
        className="flex flex-wrap items-center justify-between gap-2 border-b border-border bg-accent-subtle/45 px-6 py-2 text-xs"
      >
        <div className="flex items-center gap-2 text-ink-secondary">
          <span
            aria-hidden="true"
            className="h-2 w-2 rounded-full bg-accent"
          />
          <span className="font-medium text-ink">NovaCart Recruiter Tour</span>
          <span className="hidden text-ink-muted sm:inline">
            · Walk through all 5 statistical blindspots and Stat Lab in ~2 minutes
          </span>
        </div>
        <button
          ref={launcherRef}
          type="button"
          data-testid="tour-launcher"
          onClick={startTour}
          className="inline-flex items-center gap-1.5 rounded-sm bg-accent px-3 py-1 text-xs font-semibold text-surface shadow-card transition-colors hover:bg-accent-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
        >
          <span>Take the 2-minute tour</span>
          <span aria-hidden="true">→</span>
        </button>
      </div>
    ) : null;

  const spotlightPad = 6;

  return (
    <>
      {slotElement
        ? createPortal(launcherContent, slotElement)
        : launcherContent && (
            <div className="fixed bottom-4 right-4 z-40 rounded-lg border border-border bg-surface p-2 shadow-elevated">
              {launcherContent}
            </div>
          )}

      {stage !== null && (
        <>
          {/* Spotlight Backdrop / Target Outline */}
          {stage === 'summary' ? (
            <div
              aria-hidden="true"
              className="fixed inset-0 z-40 bg-ink/35 backdrop-blur-[1px]"
            />
          ) : targetRect ? (
            <div
              aria-hidden="true"
              data-testid="tour-spotlight"
              style={{
                top: Math.max(4, targetRect.top - spotlightPad),
                left: Math.max(4, targetRect.left - spotlightPad),
                width: targetRect.width + spotlightPad * 2,
                height: targetRect.height + spotlightPad * 2,
                boxShadow: '0 0 0 9999px rgb(var(--sl-text-primary) / 0.36)',
              }}
              className="pointer-events-none fixed z-40 rounded-lg border-2 border-accent ring-4 ring-accent/20 transition-all duration-200"
            />
          ) : (
            <div
              aria-hidden="true"
              className="pointer-events-none fixed inset-0 z-40 bg-ink/20"
            />
          )}

          {/* Floating Tour Bar */}
          {stage === 'summary' ? (
            <div
              ref={tourBarRef}
              role="dialog"
              aria-modal="true"
              aria-label="Guided tour summary"
              data-testid="guided-tour-bar"
              className="fixed inset-x-0 top-1/2 z-50 mx-auto w-[min(520px,calc(100vw-24px))] -translate-y-1/2 rounded-lg border border-border bg-surface p-5 shadow-elevated"
            >
              <div className="flex items-center justify-between gap-2">
                <span className="inline-flex items-center gap-1.5 rounded-full border border-signal/30 bg-signal-subtle px-2.5 py-0.5 text-[11px] font-semibold text-signal">
                  <span aria-hidden="true">●</span>
                  Tour Complete · 5 of 5 Blindspots
                </span>
                <button
                  type="button"
                  data-testid="tour-exit"
                  onClick={() => exitTour(true)}
                  className="rounded-sm px-2 py-1 text-xs font-medium text-ink-muted transition-colors hover:bg-surface-muted hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                >
                  Exit
                </button>
              </div>

              <h3 className="mt-3 text-base font-semibold text-ink">
                Beyond the 5 Core Blindspots
              </h3>
              <p className="mt-1.5 text-xs leading-relaxed text-ink-secondary">
                You just walked through Phantom Crisis, Simpson&apos;s Paradox,
                Small-Sample Shrinkage, Whale Skew, and Confounded Promo Bias.
                Two more capabilities complete the platform:
              </p>

              <div className="mt-3.5 space-y-2.5">
                <div className="rounded-md border border-border bg-surface-subtle p-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="text-xs font-semibold text-ink">
                      Mobile Latency Changepoint (STL + CUSUM)
                    </span>
                    <button
                      type="button"
                      data-testid="tour-summary-timeseries"
                      onClick={handleOpenMobileLatency}
                      className="rounded-sm border border-accent/30 bg-surface px-2 py-0.5 text-[11px] font-medium text-accent-ink transition-colors hover:bg-accent-subtle focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                    >
                      Inspect in Stat Lab →
                    </button>
                  </div>
                  <p className="mt-1 text-[11px] leading-relaxed text-ink-secondary">
                    Time Series Intelligence isolates a real +21% (+170 ms)
                    mobile checkout slowdown on 2026-08-12 hidden inside
                    weekly seasonal noise.
                  </p>
                </div>

                <div className="rounded-md border border-border bg-surface-subtle p-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="text-xs font-semibold text-ink">
                      BYO CSV Upload &amp; Auto-Profiling
                    </span>
                    <button
                      type="button"
                      data-testid="tour-summary-csv"
                      onClick={handleOpenDataTab}
                      className="rounded-sm border border-border-strong bg-surface px-2 py-0.5 text-[11px] font-medium text-ink-secondary transition-colors hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                    >
                      Open Data &amp; CSV →
                    </button>
                  </div>
                  <p className="mt-1 text-[11px] leading-relaxed text-ink-secondary">
                    Upload any CSV in the Data tab—DuckDB ingests and profiles
                    it automatically, unlocking Statistical Lens checks and all
                    4 Stat Lab studios on your own dataset.
                  </p>
                </div>
              </div>

              <div className="mt-4 flex flex-wrap items-center justify-between gap-2 border-t border-border pt-3">
                <button
                  type="button"
                  data-testid="tour-back"
                  onClick={() => goToStage(TOUR_STEPS.length - 1)}
                  className="rounded-sm border border-border bg-surface px-3 py-1.5 text-xs font-medium text-ink-secondary transition-colors hover:border-border-strong hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                >
                  ← Back
                </button>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    data-testid="tour-restart"
                    onClick={() => goToStage(0)}
                    className="rounded-sm border border-border bg-surface px-3 py-1.5 text-xs font-medium text-ink-secondary transition-colors hover:border-border-strong hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                  >
                    Restart
                  </button>
                  <button
                    type="button"
                    data-testid="tour-finish"
                    onClick={() => exitTour(true)}
                    className="rounded-sm bg-accent px-3.5 py-1.5 text-xs font-semibold text-surface shadow-card transition-colors hover:bg-accent-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                  >
                    Finish &amp; Exit
                  </button>
                </div>
              </div>
            </div>
          ) : (
            activeStep && (
              <div
                ref={tourBarRef}
                role="dialog"
                aria-modal="false"
                aria-label={`Guided tour step ${activeStep.stepNumber} of ${TOUR_STEPS.length}`}
                data-testid="guided-tour-bar"
                data-tour-step={activeStep.id}
                style={{
                  top: `${Math.round(barPosition.top)}px`,
                  left: `${Math.round(barPosition.left)}px`,
                }}
                className="fixed z-50 w-[min(440px,calc(100vw-24px))] rounded-lg border border-accent/40 bg-surface p-3.5 shadow-elevated transition-[top,left] duration-200"
              >
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <span
                      data-testid="tour-progress"
                      className="tabular-nums rounded-full bg-accent-subtle px-2 py-0.5 text-[11px] font-semibold text-accent-ink"
                    >
                      Step {activeStep.stepNumber} of {TOUR_STEPS.length}
                    </span>
                    <div
                      aria-hidden="true"
                      className="flex items-center gap-1"
                    >
                      {TOUR_STEPS.map((step, idx) => (
                        <span
                          key={step.id}
                          className={`h-1.5 rounded-full transition-all ${
                            idx === stage
                              ? 'w-4 bg-accent'
                              : idx < (stage ?? 0)
                                ? 'w-1.5 bg-accent/55'
                                : 'w-1.5 bg-border-strong'
                          }`}
                        />
                      ))}
                    </div>
                  </div>
                  <button
                    type="button"
                    data-testid="tour-exit"
                    onClick={() => exitTour(true)}
                    className="rounded-sm px-2 py-0.5 text-xs font-medium text-ink-muted transition-colors hover:bg-surface-muted hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                  >
                    Exit
                  </button>
                </div>

                <h3 className="mt-2 text-sm font-semibold text-ink">
                  {activeStep.title}
                </h3>

                <p className="mt-1 text-xs leading-snug text-ink-secondary">
                  {activeStep.body}
                </p>

                <div className="mt-2 rounded-sm border border-border bg-surface-subtle px-2.5 py-1 text-[11px] font-medium text-ink-secondary">
                  {loadingTarget ? (
                    <span
                      data-testid="tour-loading"
                      className="inline-flex items-center gap-1.5 text-accent-ink"
                    >
                      <span
                        aria-hidden="true"
                        className="h-1.5 w-1.5 animate-pulse rounded-full bg-accent"
                      />
                      Loading view &amp; preparing target…
                    </span>
                  ) : (
                    <span>{activeStep.targetCue}</span>
                  )}
                </div>

                <div className="mt-2.5 flex items-center justify-between gap-2 border-t border-border pt-2">
                  <button
                    type="button"
                    data-testid="tour-back"
                    disabled={stage === 0}
                    onClick={() =>
                      goToStage(Math.max(0, (stage ?? 0) - 1))
                    }
                    className="rounded-sm border border-border bg-surface px-2.5 py-1 text-xs font-medium text-ink-secondary transition-colors hover:border-border-strong hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:cursor-not-allowed disabled:opacity-45"
                  >
                    Back
                  </button>

                  <span className="text-[10px] text-ink-muted">
                    Esc to exit
                  </span>

                  <button
                    type="button"
                    data-testid="tour-next"
                    onClick={() =>
                      goToStage(
                        (stage ?? 0) + 1 >= TOUR_STEPS.length
                          ? 'summary'
                          : (stage ?? 0) + 1,
                      )
                    }
                    className="rounded-sm bg-accent px-3 py-1 text-xs font-semibold text-surface shadow-card transition-colors hover:bg-accent-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                  >
                    {stage === TOUR_STEPS.length - 1 ? 'Next: Summary' : 'Next'}
                  </button>
                </div>
              </div>
            )
          )}
        </>
      )}
    </>
  );
}
