import { useEffect, useId, useRef, type KeyboardEvent } from 'react';
import type { components } from '../../api/types';
import { useSessionBudgetStore } from '../../state/sessionBudget';
import { semanticColors } from '../../theme';
import { Term } from '../explain';
import { formatPOrQ } from './format';

type SqlTraceEntry = components['schemas']['SqlTraceEntry'];

export interface SessionBudgetDrawerProps {
  onInspectSql: (title: string, traces: SqlTraceEntry[]) => void;
}

const FOCUSABLE_SELECTOR =
  'button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

const ALPHA_CHOICES = [0.01, 0.05, 0.1] as const;

const SOURCE_LABELS: Record<string, string> = {
  kpi: 'KPI',
  explore: 'Explore',
  root_cause: 'Root Cause',
  hypothesis: 'Hypothesis',
  regression: 'Driver',
  timeseries: 'Time Series',
  distribution: 'Distribution',
  event_impact: 'Event Impact',
};

export function SessionBudgetDrawer({ onInspectSql }: SessionBudgetDrawerProps) {
  const open = useSessionBudgetStore((s) => s.drawerOpen);
  const alpha = useSessionBudgetStore((s) => s.alpha);
  const budget = useSessionBudgetStore((s) => s.budget);
  const loading = useSessionBudgetStore((s) => s.loading);
  const error = useSessionBudgetStore((s) => s.error);
  const resetLog = useSessionBudgetStore((s) => s.resetLog);
  const setDrawerOpen = useSessionBudgetStore((s) => s.setDrawerOpen);
  const setAlpha = useSessionBudgetStore((s) => s.setAlpha);
  const resetSession = useSessionBudgetStore((s) => s.resetSession);

  const titleId = useId();
  const dialogRef = useRef<HTMLDialogElement>(null);
  const closeButtonRef = useRef<HTMLButtonElement>(null);
  const previousFocusRef = useRef<HTMLElement | null>(null);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;

    if (open) {
      previousFocusRef.current =
        document.activeElement instanceof HTMLElement ? document.activeElement : null;
      if (!dialog.open) {
        dialog.showModal();
      }
      closeButtonRef.current?.focus();
    } else if (dialog.open) {
      dialog.close();
      previousFocusRef.current?.focus();
      previousFocusRef.current = null;
    }

    return () => {
      if (dialog.open) {
        dialog.close();
      }
    };
  }, [open]);

  const handleKeyDown = (event: KeyboardEvent<HTMLDialogElement>) => {
    if (event.key !== 'Tab') return;
    const dialog = dialogRef.current;
    if (!dialog) return;
    const focusable = Array.from(
      dialog.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR),
    );
    if (focusable.length === 0) {
      event.preventDefault();
      return;
    }
    const first = focusable[0];
    const last = focusable[focusable.length - 1];
    const active = document.activeElement;
    if (event.shiftKey) {
      if (active === first || !dialog.contains(active)) {
        event.preventDefault();
        last.focus();
      }
    } else if (active === last || !dialog.contains(active)) {
      event.preventDefault();
      first.focus();
    }
  };

  const entries = budget?.entries ?? [];
  const auditSql = budget?.sql ?? [];
  const nTests = budget?.n_tests ?? 0;
  const nRaw = budget?.n_raw_significant ?? 0;
  const nFdr = budget?.n_fdr_significant ?? 0;
  const nFlipped = Math.max(0, nRaw - nFdr);

  const handleInspectFullAudit = () => {
    setDrawerOpen(false);
    onInspectSql(`Session SQL Audit Trail (${nTests} tests)`, auditSql);
  };

  return (
    <dialog
      ref={dialogRef}
      data-testid="session-budget-drawer"
      aria-labelledby={titleId}
      onCancel={(event) => {
        event.preventDefault();
        setDrawerOpen(false);
      }}
      onClick={(event) => {
        if (event.target === dialogRef.current) {
          setDrawerOpen(false);
        }
      }}
      onKeyDown={handleKeyDown}
      className="m-0 ml-auto h-full max-h-none w-full max-w-2xl overflow-hidden border-0 border-l border-border bg-surface p-0 text-ink shadow-elevated backdrop:bg-ink/25 backdrop:backdrop-blur-[1px]"
    >
      {open && (
        <div className="flex h-full flex-col">
          {/* Drawer Header */}
          <div className="flex items-start justify-between gap-4 border-b border-border px-6 py-4">
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-2">
                <span className="rounded-sm bg-accent-subtle px-1.5 py-0.5 font-mono text-[13px] font-medium text-accent-ink">
                  BH-FDR Budget
                </span>
                <span className="text-xs text-ink-muted">
                  Advisory · stored in sessionStorage
                </span>
              </div>
              <h2
                id={titleId}
                className="mt-1 text-base font-semibold tracking-tight text-ink"
              >
                Session Multiplicity Budget
              </h2>
            </div>

            <button
              ref={closeButtonRef}
              type="button"
              onClick={() => setDrawerOpen(false)}
              aria-label="Close session budget drawer"
              className="rounded-sm border border-border bg-surface p-1.5 text-ink-secondary transition-colors hover:bg-surface-muted hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
            >
              <svg
                className="h-4 w-4"
                viewBox="0 0 16 16"
                fill="none"
                stroke="currentColor"
                strokeWidth="1.75"
                aria-hidden="true"
              >
                <path d="M4 4l8 8M12 4l-8 8" strokeLinecap="round" />
              </svg>
            </button>
          </div>

          {/* Drawer Content */}
          <div className="flex-1 space-y-5 overflow-y-auto p-6">
            <p className="text-[13px] leading-relaxed text-ink-secondary">
              Every time you run a dashboard check, Explore scan, or Root Cause
              analysis, testing more hypotheses raises the chance of a false alarm.
              This advisory ledger tracks every test in your browser session and
              applies{' '}
              <Term id="bh_fdr">multiple-comparisons adjustment</Term> across all
              hypotheses tested so far.
            </p>

            {/* Summary Metrics */}
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
              <div className="rounded-md border border-border bg-surface-subtle p-3">
                <div className="text-[13px] font-medium text-ink-muted">
                  Hypotheses tested
                </div>
                <div
                  data-testid="budget-n-tests"
                  className="mt-1 tabular-nums text-lg font-semibold text-ink"
                >
                  {nTests}
                </div>
              </div>
              <div className="rounded-md border border-border bg-surface-subtle p-3">
                <div className="text-[13px] font-medium text-ink-muted">
                  Raw p &lt; {alpha}
                </div>
                <div className="mt-1 tabular-nums text-lg font-semibold text-ink">
                  {nRaw}
                </div>
              </div>
              <div className="rounded-md border border-border bg-surface-subtle p-3">
                <div className="text-[13px] font-medium text-ink-muted">
                  FDR q &lt; {alpha}
                </div>
                <div className="mt-1 tabular-nums text-lg font-semibold text-accent-ink">
                  {nFdr}
                </div>
              </div>
              <div className="rounded-md border border-border bg-surface-subtle p-3">
                <div className="text-[13px] font-medium text-ink-muted">
                  Flipped by FDR
                </div>
                <div
                  className="mt-1 tabular-nums text-lg font-semibold"
                  style={{
                    color:
                      nFlipped > 0
                        ? semanticColors.caution.fg
                        : undefined,
                  }}
                >
                  {nFlipped}
                </div>
              </div>
            </div>

            {/* Warning Banner when findings flip */}
            {budget?.warning && (
              <div
                role="status"
                data-testid="budget-fdr-warning"
                style={{
                  backgroundColor: semanticColors.caution.bg,
                  borderColor: semanticColors.caution.border,
                  color: semanticColors.caution.fg,
                }}
                className="rounded-md border px-4 py-3 text-[13px] font-medium"
              >
                {budget.warning}
              </div>
            )}

            {error && (
              <div
                role="alert"
                className="rounded-md border border-critical/30 bg-critical-subtle px-4 py-3 text-[13px] text-critical"
              >
                {error}
              </div>
            )}

            {/* Controls Bar */}
            <div className="flex flex-wrap items-center justify-between gap-3 rounded-md border border-border bg-surface-subtle px-4 py-2.5">
              <div className="flex items-center gap-2 text-xs">
                <span className="font-medium text-ink-muted">FDR α level:</span>
                <div
                  role="group"
                  aria-label="Session FDR alpha"
                  className="inline-flex rounded-sm border border-border bg-surface p-0.5"
                >
                  {ALPHA_CHOICES.map((val) => (
                    <button
                      key={val}
                      type="button"
                      aria-pressed={alpha === val}
                      onClick={() => setAlpha(val)}
                      className={`rounded-sm px-2 py-0.5 font-mono text-xs transition-colors ${
                        alpha === val
                          ? 'bg-accent text-surface'
                          : 'text-ink-secondary hover:text-ink'
                      }`}
                    >
                      {val}
                    </button>
                  ))}
                </div>
              </div>

              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  data-testid="budget-inspect-sql-audit"
                  disabled={auditSql.length === 0}
                  onClick={handleInspectFullAudit}
                  className="rounded-sm border border-accent/30 bg-accent-subtle px-3 py-1.5 text-xs font-medium text-accent-ink transition-colors hover:bg-accent hover:text-surface focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:cursor-not-allowed disabled:opacity-50"
                >
                  Inspect full SQL audit trail ({auditSql.length})
                </button>
                <button
                  type="button"
                  data-testid="budget-reset-session"
                  disabled={entries.length === 0 && nTests === 0}
                  onClick={resetSession}
                  className="rounded-sm border border-border bg-surface px-3 py-1.5 text-xs font-medium text-ink-secondary transition-colors hover:border-border-strong hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:cursor-not-allowed disabled:opacity-50"
                >
                  Reset session
                </button>
              </div>
            </div>

            {/* Logged Tests Table */}
            {loading && entries.length === 0 ? (
              <div className="rounded-md border border-border bg-surface-subtle p-6 text-center text-[13px] text-ink-muted">
                Computing BH-FDR adjustments…
              </div>
            ) : entries.length === 0 ? (
              <div className="rounded-md border border-dashed border-border-strong bg-surface-subtle p-6 text-center text-[13px] text-ink-muted">
                No statistical tests logged yet in this session. Toggle Statistical
                Lens on the Dashboard or run an Explore scan to start tracking your
                session FDR budget.
              </div>
            ) : (
              <div className="overflow-x-auto rounded-md border border-border">
                <table className="w-full border-collapse text-left text-[13px]">
                  <thead className="border-b border-border bg-surface-subtle text-xs font-semibold text-ink-secondary">
                    <tr>
                      <th className="px-3 py-2">Test</th>
                      <th className="px-3 py-2">Source</th>
                      <th className="px-3 py-2 text-right">Raw p</th>
                      <th className="px-3 py-2 text-right">BH q</th>
                      <th className="px-3 py-2">Status</th>
                      <th className="px-3 py-2 text-right">SQL</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border bg-surface">
                    {entries.map((entry) => (
                      <tr
                        key={entry.id}
                        data-testid={`budget-row-${entry.id}`}
                        className={
                          entry.flipped_by_fdr ? 'bg-warning-subtle/40' : undefined
                        }
                      >
                        <td className="max-w-[240px] px-3 py-2.5">
                          <div className="truncate font-medium text-ink" title={entry.label}>
                            {entry.label}
                          </div>
                          <div className="font-mono text-[13px] text-ink-muted">
                            {entry.metric}
                          </div>
                        </td>
                        <td className="whitespace-nowrap px-3 py-2.5 text-xs text-ink-secondary">
                          {SOURCE_LABELS[entry.source] ?? entry.source}
                        </td>
                        <td className="whitespace-nowrap px-3 py-2.5 text-right font-mono tabular-nums text-xs text-ink">
                          {formatPOrQ(entry.p_value)}
                        </td>
                        <td className="whitespace-nowrap px-3 py-2.5 text-right font-mono tabular-nums text-xs font-semibold text-ink">
                          {formatPOrQ(entry.q_value)}
                        </td>
                        <td className="whitespace-nowrap px-3 py-2.5 text-xs">
                          {entry.flipped_by_fdr ? (
                            <span
                              style={{
                                backgroundColor: semanticColors.caution.bg,
                                color: semanticColors.caution.fg,
                                borderColor: semanticColors.caution.border,
                              }}
                              className="inline-flex rounded-sm border px-1.5 py-0.5 text-[13px] font-semibold"
                            >
                              Flipped by FDR
                            </span>
                          ) : entry.fdr_significant ? (
                            <span className="inline-flex rounded-sm bg-accent-subtle px-1.5 py-0.5 text-[13px] font-semibold text-accent-ink">
                              FDR clear
                            </span>
                          ) : (
                            <span className="inline-flex rounded-sm bg-surface-muted px-1.5 py-0.5 text-[13px] font-medium text-ink-muted">
                              Not clear
                            </span>
                          )}
                        </td>
                        <td className="whitespace-nowrap px-3 py-2.5 text-right">
                          <button
                            type="button"
                            disabled={entry.sql.length === 0}
                            onClick={() => {
                              setDrawerOpen(false);
                              onInspectSql(`Session test · ${entry.label}`, entry.sql);
                            }}
                            className="rounded-sm border border-border bg-surface-subtle px-2 py-0.5 text-[13px] font-medium text-ink-secondary hover:border-border-strong hover:text-ink disabled:opacity-40"
                          >
                            SQL
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}

            {/* Logged Resets Audit Section */}
            {resetLog.length > 0 && (
              <div
                data-testid="budget-reset-log"
                className="rounded-md border border-border bg-surface-subtle p-3.5"
              >
                <div className="text-xs font-semibold text-ink-secondary">
                  Logged session resets
                </div>
                <ul className="mt-1.5 space-y-1 font-mono text-[13px] text-ink-muted">
                  {resetLog.slice(0, 5).map((item, idx) => (
                    <li key={`${item.resetAt}-${idx}`}>
                      Reset at {new Date(item.resetAt).toLocaleTimeString()} · cleared{' '}
                      {item.clearedTests} logged{' '}
                      {item.clearedTests === 1 ? 'hypothesis' : 'hypotheses'}
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        </div>
      )}
    </dialog>
  );
}
