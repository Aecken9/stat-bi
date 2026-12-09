import { useEffect } from 'react';
import { useSessionBudgetStore } from '../../state/sessionBudget';
import { semanticColors } from '../../theme';

export function SessionBudgetPill() {
  const budget = useSessionBudgetStore((s) => s.budget);
  const testsCount = useSessionBudgetStore((s) => s.tests.length);
  const loading = useSessionBudgetStore((s) => s.loading);
  const setDrawerOpen = useSessionBudgetStore((s) => s.setDrawerOpen);
  const syncBudget = useSessionBudgetStore((s) => s.syncBudget);

  useEffect(() => {
    if (testsCount > 0 && !budget) {
      void syncBudget();
    }
  }, [testsCount, budget, syncBudget]);

  const effectiveTests = budget?.n_tests ?? testsCount;
  const hasFlipped =
    budget !== null && budget.n_raw_significant > budget.n_fdr_significant;
  const label =
    budget?.badge_text ??
    `${effectiveTests} ${effectiveTests === 1 ? 'test' : 'tests'} this session · FDR-adjusted`;

  const pillStyle = hasFlipped
    ? {
        backgroundColor: semanticColors.caution.bg,
        color: semanticColors.caution.fg,
        borderColor: semanticColors.caution.border,
      }
    : undefined;

  return (
    <button
      type="button"
      data-testid="session-budget-pill"
      onClick={() => setDrawerOpen(true)}
      style={pillStyle}
      title="Open session multiplicity budget (BH-FDR adjustment and SQL audit trail)"
      className={`inline-flex items-center gap-1.5 rounded-sm border px-2.5 py-1.5 text-xs font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent ${
        hasFlipped
          ? 'hover:opacity-90'
          : 'border-border bg-surface text-ink-secondary hover:border-accent/40 hover:bg-accent-subtle hover:text-accent-ink'
      }`}
    >
      <span
        aria-hidden="true"
        className={`h-2 w-2 shrink-0 rounded-full ${
          hasFlipped
            ? 'bg-warning'
            : effectiveTests > 0
              ? 'bg-accent'
              : 'bg-border-strong'
        }`}
      />
      {/* Below xl the pill drops its suffix so the page title keeps room in the header. */}
      <span data-testid="session-budget-pill-label" className="tabular-nums whitespace-nowrap">
        <span className="xl:hidden" aria-hidden="true">
          {`${effectiveTests} ${effectiveTests === 1 ? 'test' : 'tests'} · FDR`}
        </span>
        <span className="sr-only xl:not-sr-only">{label}</span>
      </span>
      {loading && (
        <span className="sr-only">Updating session FDR budget…</span>
      )}
    </button>
  );
}
