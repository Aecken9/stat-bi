import { useEffect, useMemo, useState } from 'react';
import { ApiError, post } from '../../api/client';
import { describeError } from '../../api/errors';
import type { components } from '../../api/types';
import { PlotlyChart } from '../../charts/PlotlyChart';
import { createPlotlyLayout } from '../../charts/layout';
import { useAnnounce } from '../../state/announce';
import { useSessionBudgetStore } from '../../state/sessionBudget';
import { DEFAULT_DATASET } from '../../state/urlSync';
import { semanticColors, theme } from '../../theme';
import { ConceptButton, EvidenceBadge, Term, VerdictPill } from '../explain';
import {
  type ComparisonMode,
  formatStatLabel,
  formatSignedEstimate,
  formatSignedInterval,
  formatVerdictDetail,
  isStudioHandoffAvailable,
  verdictDirection,
} from './format';

type Filters = components['schemas']['Filters'];
type RootCauseRequest = components['schemas']['RootCauseRequest'];
type RootCauseResponse = components['schemas']['RootCauseResponse'];
type RootCauseDimension = components['schemas']['RootCauseDimension'];
type SqlTraceEntry = components['schemas']['SqlTraceEntry'];
type StatLabPreset = components['schemas']['StatLabPreset'];
type StatLabOptionsResponse = components['schemas']['StatLabOptionsResponse'];

export interface RootCausePanelProps {
  filters: Filters;
  statLabOptions: StatLabOptionsResponse | null;
  onInspectSql: (title: string, traces: SqlTraceEntry[]) => void;
  onInvestigate: (preset: StatLabPreset) => void;
}

const NOVACART_METRICS: readonly { id: string; label: string }[] = [
  { id: 'converted', label: 'Conversion rate (%)' },
  { id: 'aov', label: 'Average order value ($)' },
  { id: 'net_margin', label: 'Net profit per order ($)' },
  { id: 'checkout_latency_ms', label: 'Checkout latency (ms)' },
];

function formatLevel(value: number, unit: RootCauseResponse['unit']): string {
  if (unit === 'pp') return `${value.toFixed(2)}%`;
  if (unit === 'usd') return `$${value.toLocaleString('en-US', { maximumFractionDigits: 2 })}`;
  if (unit === 'ms') return `${value.toFixed(1)} ms`;
  return Number(value.toPrecision(4)).toString();
}

function DimensionWaterfallChart({
  dim,
  unit,
}: {
  dim: RootCauseDimension;
  unit: RootCauseResponse['unit'];
}) {
  const unitSuffix = unit === 'pp' ? ' pp' : unit === 'usd' ? ' USD' : unit === 'ms' ? ' ms' : '';
  const data = useMemo(
    () => [
      {
        type: 'bar' as const,
        x: ['Rate effect (within segments)', 'Mix effect (share shift)', 'Total change'],
        y: [dim.rate_effect, dim.mix_effect, dim.total_change],
        marker: {
          color: [
            dim.rate_effect >= 0 ? theme.colors.up : theme.colors.down,
            dim.mix_effect >= 0 ? theme.colors.up : theme.colors.down,
            theme.colors.adjusted,
          ],
          line: { width: 0 },
        },
        error_y: {
          type: 'data' as const,
          symmetric: false,
          array: [
            dim.rate_effect_ci ? dim.rate_effect_ci[1] - dim.rate_effect : 0,
            dim.mix_effect_ci ? dim.mix_effect_ci[1] - dim.mix_effect : 0,
            dim.total_change_ci ? dim.total_change_ci[1] - dim.total_change : 0,
          ],
          arrayminus: [
            dim.rate_effect_ci ? dim.rate_effect - dim.rate_effect_ci[0] : 0,
            dim.mix_effect_ci ? dim.mix_effect - dim.mix_effect_ci[0] : 0,
            dim.total_change_ci ? dim.total_change - dim.total_change_ci[0] : 0,
          ],
          color: theme.colors.textSecondary,
          thickness: 1.5,
          width: 4,
        },
        hovertemplate: `%{x}: %{y:+.3f}${unitSuffix}<extra></extra>`,
      },
    ],
    [dim, unitSuffix],
  );

  const layout = useMemo(
    () =>
      createPlotlyLayout({
        height: 210,
        margin: { t: 16, r: 16, b: 44, l: 52 },
        yaxis: {
          zeroline: true,
          zerolinecolor: theme.colors.borderStrong,
          zerolinewidth: 1.5,
          gridcolor: theme.colors.gridLine,
          title: { text: unitSuffix.trim() || 'Change', font: { size: 11 } },
        },
        xaxis: {
          tickfont: { size: 11 },
        },
      }),
    [unitSuffix],
  );

  return (
    <div className="w-full" role="img" aria-label={`Rate vs mix breakdown chart for ${dim.dimension}`}>
      <PlotlyChart data={data} layout={layout} heightPx={210} />
    </div>
  );
}

export function RootCausePanel({
  filters,
  statLabOptions,
  onInspectSql,
  onInvestigate,
}: RootCausePanelProps) {
  const isUpload = filters.dataset !== DEFAULT_DATASET;
  const metricOptions = useMemo(() => {
    if (!isUpload) return NOVACART_METRICS;
    const opts = statLabOptions?.hypothesis.metrics ?? [];
    return opts.map((m) => ({ id: m.name, label: m.label || m.name }));
  }, [isUpload, statLabOptions]);

  const [metric, setMetric] = useState<string>('converted');
  const [comparisonMode, setComparisonMode] = useState<ComparisonMode>('qoq');
  const [expandedDim, setExpandedDim] = useState<string | null>(null);
  const [data, setData] = useState<RootCauseResponse | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  useAnnounce(
    !loading && data
      ? `Root cause updated: ${data.dimensions.length} breakdowns for ${data.metric}.`
      : null,
    data,
  );

  const recordTests = useSessionBudgetStore((s) => s.recordTests);

  // Reset selected metric when switching datasets so upload columns are always valid.
  useEffect(() => {
    if (!isUpload) {
      if (!NOVACART_METRICS.some((m) => m.id === metric)) {
        setMetric('converted');
      }
      return;
    }
    if (metricOptions.length > 0 && !metricOptions.some((m) => m.id === metric)) {
      setMetric(metricOptions[0].id);
    }
  }, [isUpload, metric, metricOptions]);

  const filterKey = JSON.stringify(filters);

  useEffect(() => {
    if (isUpload && metricOptions.length === 0) {
      setLoading(false);
      setData(null);
      setNotice('Upload a dataset with a date column, numeric metric, and categorical dimensions to run root cause.');
      return;
    }
    const controller = new AbortController();
    setLoading(true);
    setError(null);
    setNotice(null);

    const parsedFilters = JSON.parse(filterKey) as Filters;
    const body: RootCauseRequest = {
      filters: parsedFilters,
      metric,
      comparison_mode: isUpload ? undefined : comparisonMode,
    };

    post<RootCauseResponse, RootCauseRequest>('/api/insights/root-cause', body, {
      signal: controller.signal,
    })
      .then((res) => {
        if (controller.signal.aborted) return;
        setData(res);
        setLoading(false);
        if (res.dimensions.length > 0) {
          setExpandedDim((prev) =>
            prev && res.dimensions.some((d) => d.dimension === prev)
              ? prev
              : res.dimensions[0].dimension,
          );
        }

        const now = new Date().toISOString();
        // The dimensions of one Root Cause run are one family of tests: they share a `scan_id`
        // (counted once however often the panel re-fetches) and carry the full p-value vector.
        const rcP = (d: (typeof res.dimensions)[number]) => d.cmh_p ?? d.verdict.p_value ?? null;
        const rcScanP = res.dimensions
          .map(rcP)
          .filter((p): p is number => typeof p === 'number' && Number.isFinite(p));
        const rcScanId = `rc-${res.metric}-${res.comparison_window}`;
        const records = res.dimensions.map((d) => ({
          id: `rc-${res.metric}-${d.dimension}-${res.comparison_window}`,
          ran_at: now,
          source: 'root_cause' as const,
          label: `Root cause (${res.metric} by ${d.dimension}, ${res.comparison_window})`,
          metric: res.metric,
          p_value: rcP(d),
          verdict_state: d.verdict.state,
          sql: d.sql,
          family_size: res.dimensions.length,
          scan_id: rcScanId,
          scan_p_values: rcScanP.length > 0 ? rcScanP : null,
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
  }, [filterKey, metric, comparisonMode, isUpload, metricOptions.length, recordTests]);

  return (
    <div data-testid="root-cause-panel" className="space-y-5">
      {/* Controls Bar */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-border bg-surface p-4 shadow-card">
        <div className="flex flex-wrap items-center gap-3">
          <div className="flex items-center gap-2">
            <label htmlFor="rc-metric-select" className="text-xs font-medium text-ink-muted">
              Metric
            </label>
            <select
              id="rc-metric-select"
              data-testid="root-cause-metric-select"
              value={metric}
              onChange={(e) => setMetric(e.target.value)}
              className="rounded-sm border border-border bg-surface-subtle px-2.5 py-1.5 text-xs font-medium text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
            >
              {metricOptions.map((opt) => (
                <option key={opt.id} value={opt.id}>
                  {opt.label}
                </option>
              ))}
            </select>
          </div>

          {!isUpload && (
            <div
              role="group"
              aria-label="Root cause comparison window"
              className="inline-flex rounded-sm border border-border bg-surface-subtle p-0.5"
            >
              {(['qoq', 'mom'] as const).map((mode) => (
                <button
                  key={mode}
                  type="button"
                  data-testid={`root-cause-mode-${mode}`}
                  aria-pressed={comparisonMode === mode}
                  onClick={() => setComparisonMode(mode)}
                  className={`rounded-sm px-2.5 py-1 text-xs font-medium uppercase transition-colors ${
                    comparisonMode === mode
                      ? 'bg-surface text-ink shadow-card'
                      : 'text-ink-muted hover:text-ink'
                  }`}
                >
                  {mode}
                </button>
              ))}
            </div>
          )}

          <div className="flex items-center gap-1.5 text-xs text-ink-muted">
            <Term id="kitagawa">Rate vs. mix breakdown</Term>
            <ConceptButton id="rate_vs_mix" label="Explain rate vs. mix breakdown" />
          </div>
        </div>

        <button
          type="button"
          disabled={!data || data.sql.length === 0}
          onClick={() =>
            data && onInspectSql(`Root Cause · ${data.metric} (${data.comparison_window})`, data.sql)
          }
          className="rounded-sm border border-border bg-surface-subtle px-3 py-1.5 text-xs font-medium text-ink-secondary transition-colors hover:border-border-strong hover:text-ink disabled:cursor-not-allowed disabled:opacity-50"
        >
          View Overview SQL
        </button>
      </div>

      {/* Loading / Error / Notice */}
      {loading && !data && (
        <div
          aria-busy="true"
          className="rounded-lg border border-border bg-surface p-8 text-center text-[13px] text-ink-muted shadow-card"
        >
          Decomposing rate and mix effects across dimensions…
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

      {notice && (
        <div className="rounded-lg border border-border bg-surface p-5 text-[13px] text-ink-secondary shadow-card">
          {notice}
        </div>
      )}

      {/* Results */}
      {data && (
        <>
          {/* Overall Change Strip */}
          <div className="flex flex-wrap items-center justify-between gap-4 rounded-lg border border-border bg-surface px-5 py-3.5 shadow-card">
            <div className="flex flex-wrap items-center gap-3">
              <span className="rounded-sm bg-accent-subtle px-2 py-0.5 text-xs font-medium text-accent-ink">
                {data.comparison_window}
              </span>
              <span className="text-[13px] font-medium text-ink">
                Overall{' '}
                {metricOptions.find((m) => m.id === data.metric)?.label.replace(/\s*\([^)]*\)$/, '') ??
                  data.metric}
                :{' '}
                <strong className="tabular-nums">
                  {formatLevel(data.overall_previous, data.unit)} →{' '}
                  {formatLevel(data.overall_current, data.unit)}
                </strong>{' '}
                (
                <span
                  className="tabular-nums font-semibold"
                  style={{
                    color:
                      data.total_change >= 0 ? theme.colors.up : theme.colors.down,
                  }}
                >
                  {formatSignedEstimate(data.total_change, data.unit)}
                </span>
                )
              </span>
            </div>
            <span className="text-xs text-ink-muted">
              {data.dimensions.length}{' '}
              {data.dimensions.length === 1 ? 'dimension' : 'dimensions'} ranked by
              explanatory strength
            </span>
          </div>

          {/* Dimension Cards */}
          <div className="space-y-4">
            {data.dimensions.map((dim) => {
              const isOpen = expandedDim === dim.dimension;
              const dir = verdictDirection(dim.verdict);
              const handoffOk = isStudioHandoffAvailable(dim.investigate, statLabOptions);

              return (
                <article
                  key={dim.dimension}
                  data-testid={`root-cause-dim-${dim.dimension}`}
                  className="overflow-hidden rounded-lg border border-border bg-surface shadow-card"
                >
                  {/* Dimension Header */}
                  <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border px-5 py-3.5">
                    <div className="flex flex-wrap items-center gap-2">
                      <h3 className="text-sm font-semibold capitalize text-ink">
                        By {dim.dimension}
                      </h3>
                      {dim.simpson_detected && (
                        <span
                          data-testid={`root-cause-simpson-${dim.dimension}`}
                          style={{
                            backgroundColor: semanticColors.caution.bg,
                            color: semanticColors.caution.fg,
                            borderColor: semanticColors.caution.border,
                          }}
                          className="inline-flex items-center gap-1 rounded-sm border px-2 py-0.5 text-xs font-semibold"
                        >
                          ◆ <Term id="simpsons_paradox">Simpson&apos;s paradox</Term>
                        </span>
                      )}
                      <VerdictPill
                        state={dim.verdict.state}
                        direction={dir}
                        detail={formatVerdictDetail(dim.verdict)}
                        size="sm"
                      />
                      <EvidenceBadge level={dim.evidence_level} size="sm" />
                      {dim.small_cells > 0 && (
                        <span className="rounded-sm border border-border bg-surface-muted px-2 py-0.5 text-[13px] font-medium text-ink-muted">
                          {dim.small_cells} small{' '}
                          {dim.small_cells === 1 ? 'cell' : 'cells'} dimmed
                        </span>
                      )}
                    </div>

                    <div className="flex flex-wrap items-center gap-2">
                      <button
                        type="button"
                        onClick={() =>
                          onInspectSql(
                            `Root Cause · ${data.metric} by ${dim.dimension}`,
                            dim.sql,
                          )
                        }
                        className="rounded-sm border border-border bg-surface-subtle px-2.5 py-1 text-xs font-medium text-ink-secondary hover:border-border-strong hover:text-ink"
                      >
                        View SQL
                      </button>
                      <button
                        type="button"
                        disabled={!handoffOk}
                        onClick={() => handoffOk && onInvestigate(dim.investigate)}
                        className="rounded-sm border border-accent/30 bg-accent-subtle px-2.5 py-1 text-xs font-medium text-accent-ink hover:bg-accent hover:text-surface disabled:opacity-50"
                      >
                        Open in studio →
                      </button>
                    </div>
                  </div>

                  {/* Summary Metrics + Waterfall */}
                  <div className="grid grid-cols-1 gap-4 p-5 lg:grid-cols-12">
                    <div className="space-y-3 lg:col-span-5">
                      <div className="grid grid-cols-2 gap-2.5">
                        <div className="rounded-md border border-border bg-surface-subtle p-3">
                          <div className="text-xs text-ink-muted">Within-segment rate</div>
                          <div
                            className="mt-0.5 tabular-nums text-base font-semibold"
                            style={{
                              color:
                                dim.rate_effect >= 0
                                  ? theme.colors.up
                                  : theme.colors.down,
                            }}
                          >
                            {formatSignedEstimate(dim.rate_effect, data.unit)}
                          </div>
                          {dim.rate_effect_ci && (
                            <div className="mt-0.5 tabular-nums text-[13px] text-ink-muted">
                              95% CI{' '}
                              {formatSignedInterval(
                                dim.rate_effect_ci[0],
                                dim.rate_effect_ci[1],
                                data.unit,
                              )}
                            </div>
                          )}
                        </div>

                        <div className="rounded-md border border-border bg-surface-subtle p-3">
                          <div className="text-xs text-ink-muted">Composition (mix)</div>
                          <div
                            className="mt-0.5 tabular-nums text-base font-semibold"
                            style={{
                              color:
                                dim.mix_effect >= 0
                                  ? theme.colors.up
                                  : theme.colors.down,
                            }}
                          >
                            {formatSignedEstimate(dim.mix_effect, data.unit)}
                          </div>
                          {dim.mix_effect_ci && (
                            <div className="mt-0.5 tabular-nums text-[13px] text-ink-muted">
                              95% CI{' '}
                              {formatSignedInterval(
                                dim.mix_effect_ci[0],
                                dim.mix_effect_ci[1],
                                data.unit,
                              )}
                            </div>
                          )}
                        </div>
                      </div>

                      <div className="space-y-1 text-[13px] text-ink-secondary">
                        <div className="flex flex-wrap items-center gap-x-3 gap-y-1 tabular-nums">
                          <span>
                            Segments up:{' '}
                            <strong className="text-ink">
                              {dim.segments_up}/{dim.segments_total}
                            </strong>
                          </span>
                          {dim.sign_test_p !== null && dim.sign_test_p !== undefined && (
                            <span>
                              <Term id="sign_test">Sign test</Term>{' '}
                              <span className="font-mono text-xs">
                                {formatStatLabel('p', dim.sign_test_p)}
                              </span>
                            </span>
                          )}
                          {dim.cmh_p !== null && dim.cmh_p !== undefined && (
                            <span>
                              <Term id="cmh_test">CMH</Term>{' '}
                              <span className="font-mono text-xs">
                                {formatStatLabel('p', dim.cmh_p)}
                              </span>
                            </span>
                          )}
                        </div>
                        {dim.mix_share_pct !== null && dim.mix_share_pct !== undefined && (
                          <div className="text-xs text-ink-muted">
                            Mix accounts for{' '}
                            <strong className="tabular-nums text-ink">
                              {dim.mix_share_pct.toFixed(1)}%
                            </strong>{' '}
                            of total |rate| + |mix| movement.
                          </div>
                        )}
                      </div>

                      <button
                        type="button"
                        onClick={() =>
                          setExpandedDim(isOpen ? null : dim.dimension)
                        }
                        className="text-xs font-medium text-accent-ink hover:underline"
                      >
                        {isOpen
                          ? `Hide ${dim.drivers.length} segment drivers`
                          : `Show ${dim.drivers.length} segment drivers`}
                      </button>
                    </div>

                    <div className="lg:col-span-7">
                      <DimensionWaterfallChart dim={dim} unit={data.unit} />
                    </div>
                  </div>

                  {/* Per-Segment Drivers Table */}
                  {isOpen && (
                    <div className="overflow-x-auto border-t border-border">
                      <table className="w-full border-collapse text-left text-[13px]">
                        <thead className="border-b border-border bg-surface-subtle text-xs font-semibold text-ink-secondary">
                          <tr>
                            <th className="px-4 py-2">Segment</th>
                            <th className="px-3 py-2 text-right">n (prev → curr)</th>
                            <th className="px-3 py-2 text-right">Share</th>
                            <th className="px-3 py-2 text-right">Value (prev → curr)</th>
                            <th className="px-3 py-2 text-right">Change (95% CI)</th>
                            <th className="px-3 py-2 text-right">Rate effect</th>
                            <th className="px-3 py-2 text-right">Mix effect</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-border bg-surface">
                          {dim.drivers.map((drv) => (
                            <tr
                              key={drv.segment}
                              className={
                                drv.small_cell
                                  ? 'bg-surface-muted/60 text-ink-muted italic'
                                  : undefined
                              }
                            >
                              <td className="px-4 py-2 font-medium text-ink">
                                <div className="flex flex-wrap items-center gap-1.5">
                                  <span>{drv.segment}</span>
                                  {drv.small_cell && (
                                    <span className="rounded-sm border border-border bg-surface px-1.5 py-0.5 text-[13px] font-medium text-ink-muted">
                                      Small cell
                                      {drv.adjusted_value !== null &&
                                      drv.adjusted_value !== undefined
                                        ? ` · Adj ${formatLevel(drv.adjusted_value, data.unit)}`
                                        : ''}
                                    </span>
                                  )}
                                </div>
                              </td>
                              <td className="whitespace-nowrap px-3 py-2 text-right font-mono tabular-nums text-xs text-ink-secondary">
                                {drv.n_previous.toLocaleString()} →{' '}
                                {drv.n_current.toLocaleString()}
                              </td>
                              <td className="whitespace-nowrap px-3 py-2 text-right font-mono tabular-nums text-xs text-ink-secondary">
                                {drv.previous_share_pct.toFixed(1)}% →{' '}
                                {drv.current_share_pct.toFixed(1)}%
                              </td>
                              <td className="whitespace-nowrap px-3 py-2 text-right font-mono tabular-nums text-xs">
                                {formatLevel(drv.previous_value, data.unit)} →{' '}
                                {formatLevel(drv.current_value, data.unit)}
                              </td>
                              <td className="whitespace-nowrap px-3 py-2 text-right font-mono tabular-nums text-xs">
                                <span
                                  style={{
                                    color:
                                      drv.change >= 0
                                        ? theme.colors.up
                                        : theme.colors.down,
                                  }}
                                >
                                  {formatSignedEstimate(drv.change, data.unit)}
                                </span>
                                {drv.change_ci && (
                                  <span className="ml-1 text-[13px] text-ink-muted">
                                    {formatSignedInterval(
                                      drv.change_ci[0],
                                      drv.change_ci[1],
                                      data.unit,
                                    )}
                                  </span>
                                )}
                              </td>
                              <td className="whitespace-nowrap px-3 py-2 text-right font-mono tabular-nums text-xs">
                                {formatSignedEstimate(drv.rate_effect, data.unit)}
                              </td>
                              <td className="whitespace-nowrap px-3 py-2 text-right font-mono tabular-nums text-xs">
                                {formatSignedEstimate(drv.mix_effect, data.unit)}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </article>
              );
            })}
          </div>
        </>
      )}
    </div>
  );
}
