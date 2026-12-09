import { useEffect, useState } from 'react';
import { ApiError, post } from '../../api/client';
import { describeError } from '../../api/errors';
import type { components } from '../../api/types';
import { useAnnounce } from '../../state/announce';
import { useSessionBudgetStore } from '../../state/sessionBudget';
import { theme } from '../../theme';
import { EvidenceBadge, Term, VerdictPill } from '../explain';
import {
  type ComparisonMode,
  FAMILY_LABELS,
  MODULE_LABELS,
  formatAssociatedUsdPerMonth,
  formatStatLabel,
  formatSignedEstimate,
  formatVerdictDetail,
  isStudioHandoffAvailable,
  verdictDirection,
} from './format';

type Filters = components['schemas']['Filters'];
type WhatChangedRequest = components['schemas']['WhatChangedRequest'];
type WhatChangedResponse = components['schemas']['WhatChangedResponse'];
type SqlTraceEntry = components['schemas']['SqlTraceEntry'];
type StatLabPreset = components['schemas']['StatLabPreset'];
type StatLabOptionsResponse = components['schemas']['StatLabOptionsResponse'];

export interface WhatChangedBriefProps {
  filters: Filters;
  statLabOptions: StatLabOptionsResponse | null;
  onInspectSql: (title: string, traces: SqlTraceEntry[]) => void;
  onInvestigate: (preset: StatLabPreset) => void;
  onOpenExplore: () => void;
}

function isTourActive(): boolean {
  if (typeof window === 'undefined') return false;
  return new URLSearchParams(window.location.search).has('tour');
}

export function WhatChangedBrief({
  filters,
  statLabOptions,
  onInspectSql,
  onInvestigate,
  onOpenExplore,
}: WhatChangedBriefProps) {
  const [comparisonMode, setComparisonMode] = useState<ComparisonMode>('mom');
  // Collapsed by default during the guided tour so spotlight geometry over KPIs is untouched.
  const [expanded, setExpanded] = useState<boolean>(() => !isTourActive());
  const [data, setData] = useState<WhatChangedResponse | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  useAnnounce(!loading && data?.headline ? `What changed: ${data.headline}` : null, data);

  const recordTests = useSessionBudgetStore((s) => s.recordTests);

  const filterKey = JSON.stringify(filters);

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setError(null);
    setNotice(null);

    const parsedFilters = JSON.parse(filterKey) as Filters;
    const body: WhatChangedRequest = {
      filters: parsedFilters,
      limit: 3,
      comparison_mode: comparisonMode,
    };

    post<WhatChangedResponse, WhatChangedRequest>(
      '/api/insights/what-changed',
      body,
      { signal: controller.signal },
    )
      .then((res) => {
        if (controller.signal.aborted) return;
        setData(res);
        setLoading(false);

        const now = new Date().toISOString();
        const scanId = `what-changed-${comparisonMode}-${res.comparison_window}`;
        const records = res.findings
          .filter((f) => f.verdict.p_value !== null && f.verdict.p_value !== undefined)
          .map((f) => ({
            id: `wc-${comparisonMode}-${f.id}`,
            ran_at: now,
            source: 'explore' as const,
            label: `What changed · ${res.comparison_window}: ${f.title}`,
            metric: f.metric,
            p_value: f.verdict.p_value ?? null,
            verdict_state: f.verdict.state,
            sql: f.sql,
            family_size: res.n_total_scanned,
            scan_id: scanId,
          }));
        if (records.length > 0) {
          recordTests(records);
        }
      })
      .catch((err: unknown) => {
        if (controller.signal.aborted) return;
        if (err instanceof DOMException && err.name === 'AbortError') return;
        setData(null);
        setLoading(false);
        if (err instanceof ApiError && err.code === 'insufficient_data') {
          setNotice(err.message);
        } else {
          setError(describeError(err));
        }
      });

    return () => controller.abort();
  }, [filterKey, comparisonMode, recordTests]);

  return (
    <section
      data-testid="what-changed-brief"
      aria-label="What changed brief"
      className="rounded-lg border border-border bg-surface shadow-card"
    >
      {/* Header Strip */}
      <div className="flex flex-wrap items-center justify-between gap-3 px-4 py-3 xl:px-5">
        <div className="flex min-w-0 flex-1 flex-wrap items-center gap-2.5">
          <h2 className="m-0 inline-flex text-sm font-normal">
          <button
            type="button"
            data-testid="what-changed-toggle"
            aria-expanded={expanded}
            onClick={() => setExpanded((prev) => !prev)}
            className="inline-flex items-center gap-2 text-left text-sm font-semibold tracking-tight text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
          >
            <svg
              className={`h-3.5 w-3.5 shrink-0 text-ink-muted transition-transform ${
                expanded ? 'rotate-90' : ''
              }`}
              viewBox="0 0 16 16"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.75"
              aria-hidden="true"
            >
              <path d="M6 4l4 4-4 4" strokeLinecap="round" strokeLinejoin="round" />
            </svg>
            <span>What changed</span>
          </button>
          </h2>

          {data?.comparison_window && (
            <span
              data-testid="what-changed-window"
              className="rounded-sm bg-accent-subtle px-2 py-0.5 text-xs font-medium text-accent-ink"
            >
              {data.comparison_window}
            </span>
          )}

          {!expanded && data?.headline && (
            <span className="min-w-0 truncate text-[13px] text-ink-secondary">
              {data.headline}
            </span>
          )}
        </div>

        <div className="flex shrink-0 flex-wrap items-center gap-2">
          {/* MoM / QoQ window toggle */}
          <div
            role="group"
            aria-label="What changed comparison window"
            className="inline-flex rounded-sm border border-border bg-surface-subtle p-0.5"
          >
            {(['mom', 'qoq'] as const).map((mode) => (
              <button
                key={mode}
                type="button"
                data-testid={`what-changed-mode-${mode}`}
                aria-pressed={comparisonMode === mode}
                onClick={() => setComparisonMode(mode)}
                className={`rounded-sm px-2 py-0.5 text-xs font-medium uppercase transition-colors ${
                  comparisonMode === mode
                    ? 'bg-surface text-ink shadow-card'
                    : 'text-ink-muted hover:text-ink'
                }`}
              >
                {mode}
              </button>
            ))}
          </div>

          <button
            type="button"
            onClick={onOpenExplore}
            className="rounded-sm border border-accent/30 bg-accent-subtle px-2.5 py-1 text-xs font-medium text-accent-ink transition-colors hover:bg-accent hover:text-surface focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
          >
            Full Explore scan →
          </button>

          <button
            type="button"
            disabled={!data || data.sql.length === 0}
            onClick={() =>
              data &&
              onInspectSql(`What changed · ${data.comparison_window}`, data.sql)
            }
            className="rounded-sm border border-border bg-surface-subtle px-2.5 py-1 text-xs font-medium text-ink-secondary transition-colors hover:border-border-strong hover:text-ink disabled:cursor-not-allowed disabled:opacity-50"
          >
            View SQL
          </button>
        </div>
      </div>

      {/* Collapsible Body */}
      {expanded && (
        <div className="border-t border-border px-4 py-3.5 xl:px-5">
          {loading && !data ? (
            <div className="grid grid-cols-1 gap-3 lg:grid-cols-3">
              {[0, 1, 2].map((idx) => (
                <div
                  key={idx}
                  className="h-32 animate-pulse rounded-md border border-border bg-surface-subtle"
                />
              ))}
            </div>
          ) : error ? (
            <div
              role="alert"
              className="rounded-md border border-critical/30 bg-critical-subtle px-3.5 py-2.5 text-[13px] text-critical"
            >
              Unable to load What-changed brief: {error}
            </div>
          ) : notice ? (
            <div className="rounded-md border border-border bg-surface-subtle px-3.5 py-2.5 text-[13px] text-ink-secondary">
              {notice}
            </div>
          ) : data ? (
            <div className="space-y-3">
              <div className="flex flex-wrap items-baseline justify-between gap-2">
                <p
                  data-testid="what-changed-headline"
                  className="text-[13px] font-medium leading-snug text-ink"
                >
                  {data.headline}
                </p>
                <span className="text-xs text-ink-muted">
                  Top {data.findings.length} of {data.n_total_scanned} window checks ·{' '}
                  <Term id="bh_fdr">BH-FDR</Term> adjusted
                </span>
              </div>

              <div className="grid grid-cols-1 gap-3 lg:grid-cols-3">
                {data.findings.map((finding) => {
                  const dir = verdictDirection(finding.verdict);
                  const handoffEnabled = isStudioHandoffAvailable(
                    finding.investigate,
                    statLabOptions,
                  );
                  return (
                    <article
                      key={finding.id}
                      data-testid={`what-changed-card-${finding.rank}`}
                      className="flex flex-col justify-between rounded-md border border-border bg-surface-subtle/70 p-3.5"
                    >
                      <div className="space-y-2">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span className="tabular-nums rounded-sm bg-surface-muted px-1.5 py-0.5 font-mono text-[13px] font-semibold text-ink-secondary">
                            #{finding.rank}
                          </span>
                          <VerdictPill
                            state={finding.verdict.state}
                            direction={dir}
                            detail={formatVerdictDetail(finding.verdict)}
                            size="sm"
                          />
                          <EvidenceBadge level={finding.evidence_level} size="sm" />
                          <span className="rounded-sm border border-border bg-surface px-1.5 py-0.5 text-[13px] text-ink-muted">
                            {FAMILY_LABELS[finding.category]}
                          </span>
                        </div>

                        <h3 className="text-[13px] font-semibold leading-snug text-ink">
                          {finding.title}
                        </h3>
                        <p className="text-[13px] leading-relaxed text-ink-secondary">
                          {finding.summary}
                        </p>
                      </div>

                      <div className="mt-3 space-y-2 border-t border-border pt-2.5">
                        <div className="flex flex-wrap items-center justify-between gap-2 text-xs tabular-nums">
                          <span
                            className="font-semibold"
                            style={{
                              color:
                                dir === 'up'
                                  ? theme.colors.up
                                  : dir === 'down'
                                    ? theme.colors.down
                                    : theme.colors.textPrimary,
                            }}
                          >
                            {formatSignedEstimate(
                              finding.verdict.estimate,
                              finding.verdict.unit,
                            )}
                          </span>
                          <span className="font-mono text-[13px] text-ink-muted">
                            {formatStatLabel('q', finding.q_value)}
                          </span>
                          {finding.dollar_impact && (
                            <span className="rounded-sm bg-surface px-1.5 py-0.5 font-mono text-[13px] font-medium text-ink">
                              {formatAssociatedUsdPerMonth(finding.dollar_impact.per_month)}
                            </span>
                          )}
                        </div>

                        <div className="flex items-center justify-between gap-2">
                          <button
                            type="button"
                            onClick={() =>
                              onInspectSql(
                                `What changed #${finding.rank} · ${finding.metric}`,
                                finding.sql,
                              )
                            }
                            className="text-xs font-medium text-ink-secondary underline-offset-2 hover:text-ink hover:underline"
                          >
                            View SQL
                          </button>

                          <button
                            type="button"
                            disabled={!handoffEnabled}
                            title={
                              handoffEnabled
                                ? `Open in ${MODULE_LABELS[finding.investigate.module]}`
                                : 'The Event Impact studio is not available for this dataset'
                            }
                            onClick={() =>
                              handoffEnabled && onInvestigate(finding.investigate)
                            }
                            className="rounded-sm border border-accent/30 bg-surface px-2.5 py-1 text-xs font-medium text-accent-ink transition-colors hover:bg-accent-subtle disabled:cursor-not-allowed disabled:border-border disabled:bg-surface-muted disabled:text-ink-muted"
                          >
                            {handoffEnabled
                              ? 'Open in studio →'
                              : 'Event Impact unavailable'}
                          </button>
                        </div>
                      </div>
                    </article>
                  );
                })}
              </div>
            </div>
          ) : null}
        </div>
      )}
    </section>
  );
}
