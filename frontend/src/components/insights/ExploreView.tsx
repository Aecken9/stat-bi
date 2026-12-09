import { useEffect, useMemo, useRef, useState } from 'react';
import { ApiError, post } from '../../api/client';
import { describeError } from '../../api/errors';
import type { components } from '../../api/types';
import { useAnnounce } from '../../state/announce';
import { useSessionBudgetStore } from '../../state/sessionBudget';
import { DEFAULT_DATASET } from '../../state/urlSync';
import { semanticColors, theme } from '../../theme';
import { EvidenceBadge, Term, VerdictPill } from '../explain';
import { RootCausePanel } from './RootCausePanel';
import {
  type ComparisonMode,
  type ExploreFamily,
  FAMILY_LABELS,
  MODULE_LABELS,
  formatAssociatedUsdPerMonth,
  findingScope,
  formatStatLabel,
  formatSignedEstimate,
  formatSignedInterval,
  formatVerdictDetail,
  isStudioHandoffAvailable,
  verdictDirection,
} from './format';

type Filters = components['schemas']['Filters'];
type ExploreRequest = components['schemas']['ExploreRequest'];
type ExploreResponse = components['schemas']['ExploreResponse'];
type ExploreFinding = components['schemas']['ExploreFinding'];
type SqlTraceEntry = components['schemas']['SqlTraceEntry'];
type StatLabPreset = components['schemas']['StatLabPreset'];
type StatLabOptionsResponse = components['schemas']['StatLabOptionsResponse'];

export interface ExploreViewProps {
  filters: Filters;
  datasetName: string;
  statLabOptions: StatLabOptionsResponse | null;
  onInspectSql: (title: string, traces: SqlTraceEntry[]) => void;
  onInvestigate: (preset: StatLabPreset) => void;
}

type ExploreTab = 'scan' | 'root_cause';
type SortMode = 'default' | 'dollar' | 'q_value' | 'effect';

const ALL_FAMILIES: readonly ExploreFamily[] = [
  'rate_mix',
  'segment_diff',
  'changepoint',
  'association',
];

function sortFindings(findings: ExploreFinding[], sortMode: SortMode): ExploreFinding[] {
  if (sortMode === 'default') return findings;
  return [...findings].sort((a, b) => {
    if (sortMode === 'dollar') {
      const da = a.dollar_impact ? Math.abs(a.dollar_impact.per_month) : -1;
      const db = b.dollar_impact ? Math.abs(b.dollar_impact.per_month) : -1;
      if (db !== da) return db - da;
    } else if (sortMode === 'q_value') {
      const qa = a.q_value ?? 1;
      const qb = b.q_value ?? 1;
      if (qa !== qb) return qa - qb;
    } else if (sortMode === 'effect') {
      if (b.effect_rank_score !== a.effect_rank_score) {
        return b.effect_rank_score - a.effect_rank_score;
      }
    }
    return a.id.localeCompare(b.id);
  });
}

export function ExploreView({
  filters,
  datasetName,
  statLabOptions,
  onInspectSql,
  onInvestigate,
}: ExploreViewProps) {
  const isUpload = filters.dataset !== DEFAULT_DATASET;
  const [subTab, setSubTab] = useState<ExploreTab>('scan');
  const [selectedFamilies, setSelectedFamilies] = useState<ExploreFamily[]>([]);
  const [comparisonMode, setComparisonMode] = useState<ComparisonMode>('qoq');
  const [minN, setMinN] = useState<number>(30);
  const [sortMode, setSortMode] = useState<SortMode>('default');
  const [onlySignificant, setOnlySignificant] = useState<boolean>(false);
  const [refreshTick, setRefreshTick] = useState<number>(0);

  const [data, setData] = useState<ExploreResponse | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);
  useAnnounce(
    !loading && data
      ? `Scan finished: ${data.n_tests} tests, ${data.n_significant} clear after multiple-comparison control.`
      : null,
    data,
  );

  const recordExploreScan = useSessionBudgetStore((s) => s.recordExploreScan);
  const scanCounterRef = useRef<number>(0);

  const filterKey = JSON.stringify(filters);
  const familiesKey = JSON.stringify(selectedFamilies);

  useEffect(() => {
    if (subTab !== 'scan') return;
    const controller = new AbortController();
    setLoading(true);
    setError(null);

    const parsedFilters = JSON.parse(filterKey) as Filters;
    const parsedFamilies = JSON.parse(familiesKey) as ExploreFamily[];
    const body: ExploreRequest = {
      filters: parsedFilters,
      families: parsedFamilies.length > 0 ? parsedFamilies : undefined,
      alpha: 0.05,
      min_n: minN,
      max_findings: 20,
      comparison_mode: isUpload ? undefined : comparisonMode,
    };

    post<ExploreResponse, ExploreRequest>('/api/insights/explore', body, {
      signal: controller.signal,
    })
      .then((res) => {
        if (controller.signal.aborted) return;
        setData(res);
        setLoading(false);
        scanCounterRef.current += 1;
        const scanId = `explore-${parsedFilters.dataset}-${comparisonMode}-${scanCounterRef.current}`;
        recordExploreScan(scanId, res);
      })
      .catch((err: unknown) => {
        if (controller.signal.aborted) return;
        if (err instanceof DOMException && err.name === 'AbortError') return;
        setData(null);
        setLoading(false);
        if (err instanceof ApiError) {
          setError(err.message);
        } else {
          setError(describeError(err));
        }
      });

    return () => controller.abort();
  }, [subTab, filterKey, familiesKey, comparisonMode, minN, isUpload, refreshTick, recordExploreScan]);

  const toggleFamily = (family: ExploreFamily) => {
    setSelectedFamilies((prev) =>
      prev.includes(family)
        ? prev.filter((item) => item !== family)
        : [...prev, family],
    );
  };

  const displayedFindings = useMemo(() => {
    const raw = data?.findings ?? [];
    const filtered = onlySignificant
      ? raw.filter((f) => f.significant_after_fdr)
      : raw;
    return sortFindings(filtered, sortMode);
  }, [data, onlySignificant, sortMode]);

  return (
    <div data-testid="explore-view" className="mx-auto max-w-[1440px] space-y-5">
      {/* Top Banner & Sub-tab Switcher */}
      <div className="rounded-lg border border-border bg-surface shadow-card">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border px-5 py-4">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="text-base font-semibold tracking-tight text-ink">
                Explore &amp; Automated Root Cause
              </h2>
              <span className="rounded-sm bg-accent-subtle px-2 py-0.5 text-[13px] font-medium text-accent-ink">
                {datasetName}
              </span>
            </div>
            <p className="mt-0.5 text-[13px] text-ink-muted">
              Scans every dimension with fast analytic tests, controls false discoveries
              via <Term id="bh_fdr">BH-FDR</Term>, and hands off directly to the Stat Lab.
            </p>
          </div>

          <div
            role="tablist"
            aria-label="Explore sections"
            className="inline-flex rounded-md border border-border bg-surface-subtle p-1"
          >
            <button
              type="button"
              role="tab"
              data-testid="explore-subtab-scan"
              aria-selected={subTab === 'scan'}
              onClick={() => setSubTab('scan')}
              className={`rounded-sm px-3 py-1.5 text-xs font-semibold transition-colors ${
                subTab === 'scan'
                  ? 'bg-surface text-accent-ink shadow-card'
                  : 'text-ink-secondary hover:text-ink'
              }`}
            >
              Dataset Scan (BH-FDR)
            </button>
            <button
              type="button"
              role="tab"
              data-testid="explore-subtab-root-cause"
              aria-selected={subTab === 'root_cause'}
              onClick={() => setSubTab('root_cause')}
              className={`rounded-sm px-3 py-1.5 text-xs font-semibold transition-colors ${
                subTab === 'root_cause'
                  ? 'bg-surface text-accent-ink shadow-card'
                  : 'text-ink-secondary hover:text-ink'
              }`}
            >
              Automated Root Cause
            </button>
          </div>
        </div>

        {/* Scan Controls (when on Dataset Scan tab) */}
        {subTab === 'scan' && (
          <div className="flex flex-wrap items-center justify-between gap-3 bg-surface-subtle/70 px-5 py-3">
            {/* Family Filter Chips */}
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="mr-1 text-xs font-medium text-ink-muted">Families:</span>
              <button
                type="button"
                aria-pressed={selectedFamilies.length === 0}
                onClick={() => setSelectedFamilies([])}
                className={`rounded-sm border px-2.5 py-1 text-xs font-medium transition-colors ${
                  selectedFamilies.length === 0
                    ? 'border-accent/40 bg-accent-subtle text-accent-ink'
                    : 'border-border bg-surface text-ink-secondary hover:text-ink'
                }`}
              >
                All (4)
              </button>
              {ALL_FAMILIES.map((fam) => {
                const active = selectedFamilies.includes(fam);
                return (
                  <button
                    key={fam}
                    type="button"
                    data-testid={`explore-family-${fam}`}
                    aria-pressed={active}
                    onClick={() => toggleFamily(fam)}
                    className={`rounded-sm border px-2.5 py-1 text-xs font-medium transition-colors ${
                      active
                        ? 'border-accent/40 bg-accent-subtle text-accent-ink'
                        : 'border-border bg-surface text-ink-secondary hover:text-ink'
                    }`}
                  >
                    {FAMILY_LABELS[fam]}
                  </button>
                );
              })}
            </div>

            {/* Sort, Window, Min N, Actions */}
            <div className="flex flex-wrap items-center gap-2.5">
              {!isUpload && (
                <div
                  role="group"
                  aria-label="Scan period comparison mode"
                  className="inline-flex rounded-sm border border-border bg-surface p-0.5"
                >
                  {(['qoq', 'mom'] as const).map((mode) => (
                    <button
                      key={mode}
                      type="button"
                      data-testid={`explore-mode-${mode}`}
                      aria-pressed={comparisonMode === mode}
                      onClick={() => setComparisonMode(mode)}
                      className={`rounded-sm px-2 py-0.5 text-xs font-medium uppercase ${
                        comparisonMode === mode
                          ? 'bg-accent text-surface'
                          : 'text-ink-muted hover:text-ink'
                      }`}
                    >
                      {mode}
                    </button>
                  ))}
                </div>
              )}

              <label className="inline-flex items-center gap-1.5 text-xs text-ink-muted">
                <span>Sort:</span>
                <select
                  data-testid="explore-sort-select"
                  value={sortMode}
                  onChange={(e) => setSortMode(e.target.value as SortMode)}
                  className="rounded-sm border border-border bg-surface px-2 py-1 text-xs font-medium text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                >
                  <option value="default">FDR clear + impact</option>
                  <option value="dollar">Monthly $ impact</option>
                  <option value="q_value">Smallest q-value</option>
                  <option value="effect">Largest effect score</option>
                </select>
              </label>

              <label className="inline-flex items-center gap-1.5 text-xs text-ink-muted">
                <span>Min n:</span>
                <select
                  value={minN}
                  onChange={(e) => setMinN(Number(e.target.value))}
                  className="rounded-sm border border-border bg-surface px-2 py-1 font-mono text-xs font-medium text-ink"
                >
                  <option value={15}>15</option>
                  <option value={30}>30</option>
                  <option value={50}>50</option>
                </select>
              </label>

              <label className="inline-flex cursor-pointer items-center gap-1.5 text-xs text-ink-secondary">
                <input
                  type="checkbox"
                  checked={onlySignificant}
                  onChange={(e) => setOnlySignificant(e.target.checked)}
                  className="h-3.5 w-3.5 rounded-sm accent-accent"
                />
                <span>FDR clear only</span>
              </label>

              <button
                type="button"
                onClick={() => setRefreshTick((n) => n + 1)}
                className="rounded-sm border border-border bg-surface px-2.5 py-1 text-xs font-medium text-ink-secondary hover:border-border-strong hover:text-ink"
              >
                Re-scan
              </button>

              <button
                type="button"
                disabled={!data || data.sql.length === 0}
                onClick={() =>
                  data && onInspectSql(`Explore Scan · ${datasetName}`, data.sql)
                }
                className="rounded-sm border border-border bg-surface px-2.5 py-1 text-xs font-medium text-ink-secondary hover:border-border-strong hover:text-ink disabled:opacity-50"
              >
                View SQL
              </button>
            </div>
          </div>
        )}
      </div>

      {/* Sub-tab Content */}
      {subTab === 'root_cause' ? (
        <RootCausePanel
          filters={filters}
          statLabOptions={statLabOptions}
          onInspectSql={onInspectSql}
          onInvestigate={onInvestigate}
        />
      ) : (
        <div className="space-y-4">
          {/* Scan Summary Strip */}
          {data && (
            <div
              data-testid="explore-summary-strip"
              className="grid grid-cols-2 gap-3 sm:grid-cols-4"
            >
              <div className="rounded-lg border border-border bg-surface p-3.5 shadow-card">
                <div className="text-xs text-ink-muted">Hypotheses tested</div>
                <div
                  data-testid="explore-n-tests"
                  className="mt-1 tabular-nums text-xl font-semibold text-ink"
                >
                  {data.n_tests}
                </div>
                <div className="mt-0.5 text-[13px] text-ink-muted">
                  Fast analytic scan · {data.comparison_window ?? 'Full range'}
                </div>
              </div>

              <div className="rounded-lg border border-border bg-surface p-3.5 shadow-card">
                <div className="text-xs text-ink-muted">
                  Clear after <Term id="bh_fdr">BH-FDR</Term>
                </div>
                <div
                  data-testid="explore-n-significant"
                  className="mt-1 tabular-nums text-xl font-semibold text-accent-ink"
                >
                  {data.n_significant}
                </div>
                <div className="mt-0.5 text-[13px] text-ink-muted">
                  q &lt; {data.alpha} across all {data.n_tests} tests
                </div>
              </div>

              <div className="rounded-lg border border-border bg-surface p-3.5 shadow-card">
                <div className="text-xs text-ink-muted">Small cells protected</div>
                <div
                  data-testid="explore-small-cells"
                  className="mt-1 tabular-nums text-xl font-semibold text-ink"
                >
                  {data.small_cells_suppressed}
                </div>
                <div className="mt-0.5 text-[13px] text-ink-muted">
                  Slices with n &lt; {data.min_n} dimmed &amp; adjusted
                </div>
              </div>

              <div className="rounded-lg border border-border bg-surface p-3.5 shadow-card">
                <div className="text-xs text-ink-muted">Findings shown</div>
                <div className="mt-1 tabular-nums text-xl font-semibold text-ink">
                  {displayedFindings.length}
                </div>
                <div className="mt-0.5 text-[13px] text-ink-muted">
                  Every finding carries exact SQL + studio handoff
                </div>
              </div>
            </div>
          )}

          {loading && !data && (
            <div
              aria-busy="true"
              className="rounded-lg border border-border bg-surface p-10 text-center text-[13px] text-ink-muted shadow-card"
            >
              Scanning {datasetName} across rate/mix, segment differences, changepoints,
              and associations…
            </div>
          )}

          {error && (
            <div
              role="alert"
              className="rounded-lg border border-critical/30 bg-critical-subtle p-4 text-[13px] text-critical"
            >
              {error}
            </div>
          )}

          {data && displayedFindings.length === 0 && (
            <div className="rounded-lg border border-dashed border-border-strong bg-surface p-8 text-center text-[13px] text-ink-muted">
              No findings match the current filter selection. Try turning off
              &ldquo;FDR clear only&rdquo; or broadening the selected families.
            </div>
          )}

          {/* Findings List */}
          {data && displayedFindings.length > 0 && (
            <div className="space-y-3" data-testid="explore-findings-list">
              {displayedFindings.map((finding) => {
                const dir = verdictDirection(finding.verdict);
                const handoffEnabled = isStudioHandoffAvailable(
                  finding.investigate,
                  statLabOptions,
                );
                const ciText = formatSignedInterval(
                  finding.verdict.ci_low,
                  finding.verdict.ci_high,
                  finding.verdict.unit,
                );

                return (
                  <article
                    key={finding.id}
                    data-testid={`explore-finding-${finding.id}`}
                    data-small-cell={finding.small_cell ? 'true' : 'false'}
                    data-fdr-significant={finding.significant_after_fdr ? 'true' : 'false'}
                    className={`rounded-lg border p-4 shadow-card transition-colors ${
                      finding.small_cell
                        ? 'border-dashed border-border-strong bg-surface-muted/70'
                        : finding.significant_after_fdr
                          ? 'border-accent/35 bg-surface'
                          : 'border-border bg-surface'
                    }`}
                  >
                    <div className="flex flex-wrap items-start justify-between gap-4">
                      {/* Left: Badges + Title + Summary */}
                      <div className="min-w-0 flex-1 space-y-2">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <VerdictPill
                            state={finding.verdict.state}
                            direction={dir}
                            detail={formatVerdictDetail(finding.verdict)}
                            size="sm"
                          />
                          <EvidenceBadge level={finding.evidence_level} size="sm" />
                          <span className="rounded-sm border border-border bg-surface-subtle px-2 py-0.5 text-[13px] font-medium text-ink-secondary">
                            {FAMILY_LABELS[finding.family]}
                          </span>
                          <span
                            data-testid={`explore-scope-${finding.id}`}
                            className="rounded-sm border border-border bg-surface px-2 py-0.5 text-[13px] text-ink-muted"
                          >
                            {findingScope(finding, data.comparison_window).label}
                          </span>
                          {finding.significant_after_fdr ? (
                            <span className="rounded-sm bg-accent-subtle px-2 py-0.5 text-[13px] font-semibold text-accent-ink">
                              FDR clear · {formatStatLabel('q', finding.q_value)}
                            </span>
                          ) : (
                            <span className="rounded-sm bg-surface-muted px-2 py-0.5 text-[13px] font-medium text-ink-muted">
                              Did not clear BH-FDR · {formatStatLabel('q', finding.q_value)}
                            </span>
                          )}
                          {finding.small_cell && (
                            <span
                              style={{
                                backgroundColor: semanticColors.caution.bg,
                                color: semanticColors.caution.fg,
                                borderColor: semanticColors.caution.border,
                              }}
                              className="rounded-sm border px-2 py-0.5 text-[13px] font-semibold"
                            >
                              Small cell (n &lt; {data.min_n})
                              {finding.adjusted_estimate !== null &&
                              finding.adjusted_estimate !== undefined
                                ? ` · Adjusted: ${finding.adjusted_estimate.toFixed(2)}${
                                    finding.verdict.unit === 'pp' ? '%' : ''
                                  }`
                                : ''}
                            </span>
                          )}
                        </div>

                        <h3 className="text-sm font-semibold leading-snug text-ink">
                          {finding.title}
                        </h3>
                        <p className="text-[13px] leading-relaxed text-ink-secondary">
                          {finding.summary}
                        </p>

                        <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-ink-muted">
                          <span className="font-mono">
                            Metric: <strong className="text-ink-secondary">{finding.metric}</strong>
                          </span>
                          {finding.dimension && (
                            <span className="font-mono">
                              Slice:{' '}
                              <strong className="text-ink-secondary">
                                {finding.dimension}
                                {finding.segment ? ` = ${finding.segment}` : ''}
                              </strong>
                            </span>
                          )}
                          <span className="font-mono tabular-nums">
                            {formatStatLabel('raw p', finding.p_value)} ·{' '}
                            {formatStatLabel('BH q', finding.q_value)}
                          </span>
                          <span className="truncate text-[13px]">
                            Method: {finding.verdict.method}
                          </span>
                        </div>
                      </div>

                      {/* Right: Key Number + Actions */}
                      <div className="flex shrink-0 flex-col items-end justify-between gap-2.5 sm:min-w-[190px]">
                        <div className="text-right">
                          <div
                            className="tabular-nums text-lg font-semibold"
                            style={{
                              color: finding.small_cell
                                ? theme.colors.textMuted
                                : dir === 'up'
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
                          </div>
                          {ciText && (
                            <div className="tabular-nums text-[13px] text-ink-muted">
                              95% CI {ciText}
                            </div>
                          )}
                          {finding.dollar_impact && (
                            <div className="mt-1 inline-block rounded-sm border border-border bg-surface-subtle px-2 py-0.5 font-mono tabular-nums text-xs font-semibold text-ink">
                              {formatAssociatedUsdPerMonth(finding.dollar_impact.per_month)}
                            </div>
                          )}
                        </div>

                        <div className="flex items-center gap-2">
                          <button
                            type="button"
                            onClick={() =>
                              onInspectSql(`Explore · ${finding.title}`, finding.sql)
                            }
                            className="rounded-sm border border-border bg-surface-subtle px-2.5 py-1.5 text-xs font-medium text-ink-secondary transition-colors hover:border-border-strong hover:text-ink"
                          >
                            View SQL
                          </button>

                          <button
                            type="button"
                            data-testid={`explore-open-studio-${finding.id}`}
                            disabled={!handoffEnabled}
                            title={
                              handoffEnabled
                                ? `Open in ${MODULE_LABELS[finding.investigate.module]}`
                                : 'The Event Impact studio is not available for this dataset'
                            }
                            onClick={() =>
                              handoffEnabled && onInvestigate(finding.investigate)
                            }
                            className="rounded-sm border border-accent/30 bg-accent-subtle px-2.5 py-1.5 text-xs font-medium text-accent-ink transition-colors hover:bg-accent hover:text-surface focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:cursor-not-allowed disabled:border-border disabled:bg-surface-muted disabled:text-ink-muted"
                          >
                            {handoffEnabled
                              ? 'Open in studio →'
                              : 'Event Impact unavailable'}
                          </button>
                        </div>
                      </div>
                    </div>
                  </article>
                );
              })}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
