import { forwardRef, useEffect, useRef } from 'react';
import { useDashboardStore } from '../state';
import { presetFrom, type TourAudit } from './audit';
import { changepointSummary } from './copy';
import { DOCK_OFFSET_PX } from './layout';
import type { ActiveStage } from './navigation';
import { TOUR_STEPS, type TourStep } from './steps';
import type { TargetState } from './useStepTarget';

export interface TourDockProps {
  stage: ActiveStage;
  audit: TourAudit;
  target: TargetState;
  onGoTo: (stage: ActiveStage) => void;
  /** Close the tour and return focus to the launcher. */
  onExit: () => void;
  /** Close the tour because the user is following a link out of it. */
  onLeave: () => void;
}

const FOCUS_RING = 'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent';
const QUIET_BUTTON = `shrink-0 rounded-sm px-2 py-0.5 text-xs font-medium text-ink-muted transition-colors hover:bg-surface-muted hover:text-ink ${FOCUS_RING}`;
const SECONDARY_BUTTON = `shrink-0 rounded-sm border border-border bg-surface px-3 py-1 text-xs font-medium text-ink-secondary transition-colors hover:border-border-strong hover:text-ink disabled:cursor-not-allowed disabled:opacity-45 ${FOCUS_RING}`;
const PRIMARY_BUTTON = `shrink-0 rounded-sm bg-accent px-3.5 py-1 text-xs font-semibold text-surface shadow-card transition-colors hover:bg-accent-hover focus-visible:ring-offset-2 ${FOCUS_RING}`;
const LINK_BUTTON = `rounded-sm border border-accent/30 bg-surface px-2.5 py-0.5 text-[11px] font-medium text-accent-ink transition-colors hover:bg-accent-subtle ${FOCUS_RING}`;

function StatusLine({
  step,
  stepNumber,
  target,
  onReturn,
}: {
  step: TourStep;
  stepNumber: number;
  target: TargetState;
  onReturn: () => void;
}) {
  const lens = useDashboardStore((s) => s.lens);
  const toggleLens = useDashboardStore((s) => s.toggleLens);

  const message: Record<TargetState['status'], string> = {
    ready: step.cue,
    loading: 'Loading this view…',
    slow: 'Still loading. You can wait or move on with Next.',
    error: 'This view could not load. Check that the API is running, or move on with Next.',
    away: 'You have moved away from this step.',
  };

  return (
    <div className="flex min-w-0 flex-1 flex-wrap items-center gap-x-2 gap-y-1 text-[11px] text-ink-muted">
      <span data-testid="tour-status" data-status={target.status} role="status">
        {message[target.status]}
      </span>
      {target.status === 'away' ? (
        <button type="button" data-testid="tour-return" onClick={onReturn} className={LINK_BUTTON}>
          Return to step {stepNumber}
        </button>
      ) : (
        stepNumber === 1 && (
          <button
            type="button"
            data-testid="tour-lens-compare"
            onClick={toggleLens}
            className={LINK_BUTTON}
          >
            {lens === 'statistical' ? 'Compare with Traditional BI' : 'Turn the Lens back on'}
          </button>
        )
      )}
    </div>
  );
}

const FOCUS_WAIT_MS = 3000;

/** Move focus to a link's destination once it has rendered. */
function focusWhenShown(selector: string): void {
  const until = Date.now() + FOCUS_WAIT_MS;
  const attempt = () => {
    const destination = document.querySelector<HTMLElement>(selector);
    if (destination) destination.focus({ preventScroll: true });
    else if (Date.now() < until) requestAnimationFrame(attempt);
  };
  requestAnimationFrame(attempt);
}

function Summary({ audit, onLeave }: { audit: TourAudit; onLeave: () => void }) {
  // No waiting on the audit here: a late navigation would pull the user back.
  const openLatency = () => {
    onLeave();
    useDashboardStore.getState().openStatLabWithPreset(presetFrom(audit, 'changepoint'));
    window.scrollTo({ top: 0, behavior: 'instant' });
    focusWhenShown('[data-testid="statlab-tab-timeseries"][aria-selected="true"]');
  };
  // The upload modal's state lives in App; the header button is its way in.
  const openUpload = () => {
    const upload = document.querySelector<HTMLButtonElement>('[data-testid="upload-csv-button"]');
    onLeave();
    if (!upload) {
      useDashboardStore.getState().setActiveNav('data');
      return;
    }
    // Focus first, so that closing the modal returns focus to the header button.
    upload.focus({ preventScroll: true });
    upload.click();
  };

  return (
    <div className="mt-2 grid gap-2 sm:grid-cols-2">
      <div className="flex flex-col items-start gap-1.5 rounded-md border border-border bg-surface-subtle p-2.5">
        <p className="text-xs leading-snug text-ink-secondary">
          <strong className="text-ink">One more catch. </strong>
          {changepointSummary(audit)}
        </p>
        <button
          type="button"
          data-testid="tour-summary-timeseries"
          onClick={openLatency}
          className={`mt-auto ${LINK_BUTTON}`}
        >
          Inspect in Stat Lab →
        </button>
      </div>
      <div className="flex flex-col items-start gap-1.5 rounded-md border border-border bg-surface-subtle p-2.5">
        <p className="text-xs leading-snug text-ink-secondary">
          <strong className="text-ink">Bring your own CSV. </strong>
          Upload a file to have it profiled and checked with the same statistical methods,
          then explore it in the Stat Lab.
        </p>
        <button
          type="button"
          data-testid="tour-summary-csv"
          onClick={openUpload}
          className={`mt-auto ${LINK_BUTTON}`}
        >
          Upload a CSV →
        </button>
      </div>
    </div>
  );
}

/** The tour bar, docked to the bottom of the viewport. */
export const TourDock = forwardRef<HTMLDivElement, TourDockProps>(function TourDock(
  { stage, audit, target, onGoTo, onExit, onLeave },
  ref,
) {
  const nextRef = useRef<HTMLButtonElement>(null);
  const step = typeof stage === 'number' ? TOUR_STEPS[stage - 1] : undefined;
  const stepNumber = typeof stage === 'number' ? stage : TOUR_STEPS.length + 1;

  // Keep keyboard users in the bar when the button they pressed disappears.
  useEffect(() => {
    if (document.activeElement === document.body) {
      nextRef.current?.focus({ preventScroll: true });
    }
  }, [stage]);

  return (
    <div
      ref={ref}
      role="dialog"
      aria-modal="false"
      aria-label="Guided tour"
      data-testid="guided-tour-bar"
      data-tour-step={step?.id ?? 'summary'}
      style={{ bottom: DOCK_OFFSET_PX }}
      className="fixed left-1/2 z-50 max-h-[60vh] w-[min(880px,calc(100vw-24px))] -translate-x-1/2 overflow-y-auto rounded-lg border border-accent/40 bg-surface px-4 py-3 shadow-elevated"
    >
      <div className="flex items-center gap-2.5">
        <span
          data-testid="tour-progress"
          className="shrink-0 rounded-full bg-accent-subtle px-2 py-0.5 text-[11px] font-semibold tabular-nums text-accent-ink"
        >
          {step ? `Step ${stepNumber} of ${TOUR_STEPS.length}` : 'Summary'}
        </span>
        <span aria-hidden="true" className="hidden shrink-0 items-center gap-1 sm:flex">
          {TOUR_STEPS.map((item, index) => (
            <span
              key={item.id}
              className={`h-1.5 rounded-full ${
                index + 1 === stepNumber
                  ? 'w-4 bg-accent'
                  : index + 1 < stepNumber
                    ? 'w-1.5 bg-accent/55'
                    : 'w-1.5 bg-border-strong'
              }`}
            />
          ))}
        </span>
        <h2 className="min-w-0 flex-1 truncate text-sm font-semibold text-ink">
          {step?.title ?? 'Tour complete: every blindspot, one lens'}
        </h2>
        <button type="button" data-testid="tour-exit" onClick={onExit} className={QUIET_BUTTON}>
          Exit <span className="text-[10px]">(Esc)</span>
        </button>
      </div>

      <div aria-live="polite">
        {step ? (
          <p className="mt-1.5 text-xs leading-snug text-ink-secondary">{step.body(audit)}</p>
        ) : (
          <Summary audit={audit} onLeave={onLeave} />
        )}
      </div>

      <div className="mt-2 flex items-center gap-2 border-t border-border pt-2">
        {step ? (
          <StatusLine
            step={step}
            stepNumber={stepNumber}
            target={target}
            onReturn={() => {
              // The Return button is about to unmount; keep focus in the bar.
              nextRef.current?.focus({ preventScroll: true });
              onGoTo(stepNumber);
            }}
          />
        ) : (
          <div className="flex-1">
            <button
              type="button"
              data-testid="tour-restart"
              onClick={() => onGoTo(1)}
              className={QUIET_BUTTON}
            >
              Restart tour
            </button>
          </div>
        )}
        <button
          type="button"
          data-testid="tour-back"
          disabled={stepNumber === 1}
          onClick={() => onGoTo(stepNumber - 1)}
          className={SECONDARY_BUTTON}
        >
          Back
        </button>
        <button
          ref={nextRef}
          type="button"
          data-testid={step ? 'tour-next' : 'tour-finish'}
          onClick={() => {
            if (!step) onExit();
            else onGoTo(stepNumber < TOUR_STEPS.length ? stepNumber + 1 : 'summary');
          }}
          className={PRIMARY_BUTTON}
        >
          {step ? 'Next' : 'Finish'}
        </button>
      </div>
    </div>
  );
});
