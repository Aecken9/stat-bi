import { useEffect, useRef, useState, type CSSProperties, type ReactNode } from 'react';
import type { components } from '../api/types';
import type { Notice } from '../state/coverage';
import {
  countActiveFilters,
  useDashboardStore,
  type KpiThresholds,
} from '../state/lens';
import { semanticColors, theme } from '../theme';
import { Term, VerdictPill } from './explain';
import { BlindspotPanel } from './lens';
import { EmptyPanel, ErrorPanel } from './PanelMessage';
import {
  fmtFull,
  fmtP,
  fmtPct,
  fmtPp,
  fmtUsd,
  fmtVerdictValue,
  verdictDetail,
  verdictDirection,
  type Verdict,
} from './RevenueBridgeFormat';

type Kpi = components['schemas']['Kpi'];
type SparklinePoint = components['schemas']['SparklinePoint'];
type SqlTraceEntry = components['schemas']['SqlTraceEntry'];
type Blindspot = components['schemas']['Blindspot'];
type StatLabPreset = components['schemas']['StatLabPreset'];

const DEFAULT_KPI_THRESHOLDS: Required<Record<keyof KpiThresholds, number>> = {
  sessions: 5,
  conversion: 0.5,
  revenue: 5,
  aov: 5,
  net_margin: 5,
};

const THRESHOLD_META: {
  key: keyof KpiThresholds;
  label: string;
  unit: string;
  step: number;
}[] = [
  { key: 'sessions', label: 'Sessions', unit: '% / day', step: 0.5 },
  { key: 'conversion', label: 'Conversion rate', unit: 'pp', step: 0.1 },
  { key: 'revenue', label: 'Revenue', unit: '% / day', step: 0.5 },
  { key: 'aov', label: 'AOV (retail)', unit: 'USD', step: 1 },
  { key: 'net_margin', label: 'Net profit', unit: '% / day', step: 0.5 },
];

/** True when `dateTo` ends before the last day of its month, so that month's point is partial. */
function endsMidMonth(dateTo: string | null | undefined): boolean {
  if (!dateTo || dateTo.length < 10) return false;
  const year = Number(dateTo.slice(0, 4));
  const month = Number(dateTo.slice(5, 7));
  const day = Number(dateTo.slice(8, 10));
  return day < new Date(Date.UTC(year, month, 0)).getUTCDate();
}

function KpiSparkline({
  kpiId,
  points,
  unit,
  isStatistical,
  partialLast,
}: {
  kpiId: string;
  points: SparklinePoint[];
  unit: Kpi['unit'];
  isStatistical: boolean;
  /** The last month is cut short by the date filter: drawn as a hollow dot and named in the title. */
  partialLast: boolean;
}) {
  if (points.length < 2) return null;
  const width = 140;
  const height = 28;
  const padX = 3;
  const padY = 4;
  const values = points.map((p) => p.value);
  const minVal = Math.min(...values);
  const maxVal = Math.max(...values);
  const span = maxVal - minVal || 1;
  const coords = points.map((pt, i) => {
    const x = padX + (i / (points.length - 1)) * (width - padX * 2);
    const y = padY + (1 - (pt.value - minVal) / span) * (height - padY * 2);
    return { x, y, pt };
  });
  const linePath = coords
    .map((c, idx) => `${idx === 0 ? 'M' : 'L'}${c.x.toFixed(1)},${c.y.toFixed(1)}`)
    .join(' ');
  const areaPath = `${linePath} L${coords[coords.length - 1].x.toFixed(1)},${height - 1} L${coords[0].x.toFixed(1)},${height - 1} Z`;
  const stroke = isStatistical ? theme.colors.adjusted : theme.colors.chartPalette[0];
  const last = coords[coords.length - 1];
  const first = points[0];
  const latest = points[points.length - 1];
  const summary = `Monthly trend (${first.period} to ${latest.period}): ${formatKpiValue(first.value, unit, true)} → ${formatKpiValue(latest.value, unit, true)}${
    partialLast ? ` (${latest.period} is a partial month)` : ''
  }`;

  return (
    <div
      className="mt-2"
      data-testid={`kpi-sparkline-${kpiId}`}
      title={summary}
    >
      <svg
        viewBox={`0 0 ${width} ${height}`}
        className="h-7 w-full overflow-visible"
        role="img"
        aria-label={summary}
        preserveAspectRatio="none"
      >
        <path d={areaPath} fill={stroke} fillOpacity={0.1} />
        <path
          d={linePath}
          fill="none"
          stroke={stroke}
          strokeWidth={1.6}
          strokeLinecap="round"
          strokeLinejoin="round"
          vectorEffect="non-scaling-stroke"
        />
        <circle
          cx={last.x}
          cy={last.y}
          r={2.5}
          fill={partialLast ? theme.colors.surface : stroke}
          stroke={stroke}
          strokeWidth={partialLast ? 1.4 : 0}
          data-testid={partialLast ? `kpi-sparkline-partial-${kpiId}` : undefined}
        />
      </svg>
    </div>
  );
}

function ThresholdPopover() {
  const kpiThresholds = useDashboardStore((s) => s.kpiThresholds);
  const setKpiThresholds = useDashboardStore((s) => s.setKpiThresholds);
  const [open, setOpen] = useState(false);
  const containerRef = useRef<HTMLDivElement>(null);
  const [draft, setDraft] = useState<Record<keyof KpiThresholds, string>>(() => ({
    sessions: String(kpiThresholds?.sessions ?? DEFAULT_KPI_THRESHOLDS.sessions),
    conversion: String(kpiThresholds?.conversion ?? DEFAULT_KPI_THRESHOLDS.conversion),
    revenue: String(kpiThresholds?.revenue ?? DEFAULT_KPI_THRESHOLDS.revenue),
    aov: String(kpiThresholds?.aov ?? DEFAULT_KPI_THRESHOLDS.aov),
    net_margin: String(kpiThresholds?.net_margin ?? DEFAULT_KPI_THRESHOLDS.net_margin),
  }));

  useEffect(() => {
    setDraft({
      sessions: String(kpiThresholds?.sessions ?? DEFAULT_KPI_THRESHOLDS.sessions),
      conversion: String(kpiThresholds?.conversion ?? DEFAULT_KPI_THRESHOLDS.conversion),
      revenue: String(kpiThresholds?.revenue ?? DEFAULT_KPI_THRESHOLDS.revenue),
      aov: String(kpiThresholds?.aov ?? DEFAULT_KPI_THRESHOLDS.aov),
      net_margin: String(kpiThresholds?.net_margin ?? DEFAULT_KPI_THRESHOLDS.net_margin),
    });
  }, [kpiThresholds]);

  useEffect(() => {
    if (!open) return;
    function onPointerDown(e: MouseEvent) {
      if (containerRef.current && !containerRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    }
    function onKeyDown(e: KeyboardEvent) {
      if (e.key === 'Escape') setOpen(false);
    }
    document.addEventListener('mousedown', onPointerDown);
    document.addEventListener('keydown', onKeyDown);
    return () => {
      document.removeEventListener('mousedown', onPointerDown);
      document.removeEventListener('keydown', onKeyDown);
    };
  }, [open]);

  const hasCustom = kpiThresholds !== null;

  const handleApply = () => {
    const next: KpiThresholds = {};
    let anyDiff = false;
    for (const item of THRESHOLD_META) {
      const parsed = Number.parseFloat(draft[item.key]);
      if (Number.isFinite(parsed) && parsed > 0) {
        if (Math.abs(parsed - DEFAULT_KPI_THRESHOLDS[item.key]) > 1e-9) {
          next[item.key] = parsed;
          anyDiff = true;
        }
      }
    }
    setKpiThresholds(anyDiff ? next : null);
    setOpen(false);
  };

  return (
    <div ref={containerRef} className="relative">
      <button
        type="button"
        data-testid="kpi-thresholds-toggle"
        aria-expanded={open}
        onClick={() => setOpen((prev) => !prev)}
        className={`inline-flex items-center gap-1 rounded-sm border px-2.5 py-1 text-[13px] font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent ${
          hasCustom
            ? 'border-accent/40 bg-accent-subtle text-accent-ink'
            : 'border-border bg-surface text-ink-secondary hover:border-border-strong hover:text-ink'
        }`}
      >
        Thresholds{hasCustom ? ' (custom)' : ''}
      </button>

      {open && (
        <div
          role="dialog"
          aria-label="Action thresholds"
          data-testid="kpi-thresholds-popover"
          className="absolute right-0 top-full z-30 mt-1.5 w-72 rounded-md border border-border bg-surface p-3 shadow-elevated"
        >
          <div className="mb-1 text-[13px] font-semibold uppercase tracking-wide text-ink-muted">
            Smallest change worth acting on
          </div>
          <p className="mb-2.5 text-[13px] text-ink-muted">
            Changes whose 95% CI lies inside ±threshold are marked{' '}
            <span className="font-medium text-ink-secondary">No meaningful change</span>.
          </p>
          <div className="space-y-2">
            {THRESHOLD_META.map((item) => (
              <label
                key={item.key}
                className="flex items-center justify-between gap-2 text-[13px] text-ink"
              >
                <span className="truncate">{item.label}</span>
                <span className="inline-flex items-center gap-1">
                  <input
                    type="number"
                    min={0.05}
                    step={item.step}
                    data-testid={`threshold-input-${item.key}`}
                    value={draft[item.key]}
                    onChange={(e) =>
                      setDraft((prev) => ({ ...prev, [item.key]: e.target.value }))
                    }
                    className="w-16 rounded-sm border border-border bg-surface-subtle px-1.5 py-0.5 text-right text-[13px] tabular-nums text-ink"
                  />
                  <span className="w-12 text-[13px] text-ink-muted">{item.unit}</span>
                </span>
              </label>
            ))}
          </div>
          <div className="mt-3 flex items-center justify-between border-t border-border pt-2">
            <button
              type="button"
              data-testid="kpi-thresholds-reset"
              onClick={() => {
                setKpiThresholds(null);
                setOpen(false);
              }}
              className="text-[13px] font-medium text-ink-muted hover:text-ink"
            >
              Reset defaults
            </button>
            <button
              type="button"
              data-testid="kpi-thresholds-apply"
              onClick={handleApply}
              className="rounded-sm bg-accent px-2.5 py-1 text-[13px] font-medium text-surface hover:bg-accent-hover"
            >
              Apply
            </button>
          </div>
        </div>
      )}
    </div>
  );
}

export interface KpiStripProps {
  kpis: Kpi[];
  sql: SqlTraceEntry[];
  blindspots?: Blindspot[];
  blindspotsLoading?: boolean;
  blindspotsError?: string | null;
  loading?: boolean;
  error?: string | null;
  notice?: Notice | null;
  onRetry?: () => void;
  onInspectSql: (title: string, traces: SqlTraceEntry[]) => void;
  onInvestigate?: (preset: StatLabPreset) => void;
  renderBlindspotSlot?: (items: Blindspot[]) => ReactNode;
}

function formatKpiValue(value: number, unit: Kpi['unit'], compact = false): string {
  if (unit === 'pct') {
    return `${value.toFixed(2)}%`;
  }
  if (unit === 'usd') {
    if (compact && Math.abs(value) >= 1000) {
      const sign = value < 0 ? '-' : '';
      return `${sign}$${(Math.abs(value) / 1000).toFixed(1)}k`;
    }
    const maxFractionDigits = Math.abs(value) >= 1000 ? 0 : 2;
    return new Intl.NumberFormat('en-US', {
      style: 'currency',
      currency: 'USD',
      minimumFractionDigits: maxFractionDigits,
      maximumFractionDigits: maxFractionDigits,
    }).format(value);
  }
  if (compact && Math.abs(value) >= 10000) {
    const sign = value < 0 ? '-' : '';
    return `${sign}${(Math.abs(value) / 1000).toFixed(1)}k`;
  }
  return new Intl.NumberFormat('en-US', {
    maximumFractionDigits: 0,
  }).format(Math.round(value));
}

function formatDeltaPct(deltaPct: number): string {
  const sign = deltaPct > 0 ? '+' : '';
  return `${sign}${deltaPct.toFixed(1)}%`.replace('-', '−');
}

/** The change chip. Without a previous value there is no percentage and no direction. */
function deltaMeta(kpi: Kpi): { text: string; label: string; arrow: string | null } {
  if (kpi.delta_pct === null) {
    return kpi.value === 0
      ? { text: '—', label: 'No change to report: the previous period was 0', arrow: null }
      : { text: 'new', label: 'New: the previous period was 0', arrow: null };
  }
  const text = formatDeltaPct(kpi.delta_pct);
  const arrow = kpi.delta_pct > 0 ? '▲' : kpi.delta_pct < 0 ? '▼' : '—';
  return { text, label: `Change ${text}`, arrow };
}

/** Window shared by the tiles, e.g. "Nov 2026 vs Oct 2026" (Wave 5 pin 5). */
function stripWindow(kpis: Kpi[]): string | null {
  const window = kpis.find((kpi) => kpi.comparison_window)?.comparison_window;
  return window ? window.replace(/ · per day$/, '') : null;
}

function isFlow(kpi: Kpi): boolean {
  return kpi.basis === 'per_day' && kpi.per_day_value != null && kpi.per_day_previous != null;
}

/** The per-day change of a flow, in percent (pin 2's raw per-day ratio). */
function perDayChange(kpi: Kpi): number | null {
  if (!isFlow(kpi) || !kpi.per_day_previous) return null;
  return 100 * ((kpi.per_day_value ?? 0) / kpi.per_day_previous - 1);
}

/** The Lens chip: the change the verdict judges, in its own unit. */
function lensChip(kpi: Kpi, verdict: Verdict | null): string {
  const estimate = verdict?.estimate;
  if (estimate != null && verdict) {
    const text = fmtVerdictValue(estimate, verdict.unit);
    return verdict.basis === 'per_day' ? `${text}/day` : text;
  }
  const perDay = perDayChange(kpi);
  if (perDay !== null) return `${fmtPct(perDay)}/day`;
  if (kpi.id === 'conversion') return fmtPp(kpi.value - kpi.previous);
  return kpi.delta_pct === null ? '—' : fmtPct(kpi.delta_pct);
}

function chipStyle(verdict: Verdict | null): CSSProperties {
  const role =
    verdict?.state === 'clear_change' && verdict.estimate != null
      ? verdict.estimate > 0
        ? semanticColors.up
        : semanticColors.down
      : verdict?.state === 'insufficient_data'
        ? semanticColors.caution
        : semanticColors.neutral;
  return {
    color: role.fg,
    backgroundColor: role.bg,
    borderColor: role.border,
    borderStyle: verdict?.state === 'insufficient_data' ? 'dashed' : 'solid',
  };
}

/** The line under the value: what the change is, on both bases or in both units. */
function changeLine(kpi: Kpi): string | null {
  const perDay = perDayChange(kpi);
  if (perDay !== null) {
    const total = kpi.delta_pct === null ? 'n/a' : fmtPct(kpi.delta_pct);
    return `${total} total · ${fmtPct(perDay)} per day`;
  }
  if (kpi.id === 'conversion' && kpi.delta_pct !== null) {
    return `${fmtPp(kpi.value - kpi.previous)} (${fmtPct(kpi.delta_pct)})`;
  }
  return null;
}

function KpiDetails({
  kpi,
  verdict,
  alignRight,
}: {
  kpi: Kpi;
  verdict: Verdict;
  alignRight: boolean;
}) {
  const unit = verdict.unit === 'pp' ? ' pp' : verdict.unit === 'pct' ? '%' : verdict.unit === 'usd' ? ' USD' : '';
  const rows: [string, string][] = [
    ['Estimate', verdict.estimate == null ? 'n/a' : `${fmtFull(verdict.estimate)}${unit}`],
    [
      `${Math.round(verdict.ci_level * 100)}% CI`,
      verdict.ci_low == null || verdict.ci_high == null
        ? 'n/a'
        : `[${fmtFull(verdict.ci_low)}, ${fmtFull(verdict.ci_high)}]${unit}`,
    ],
    ['p-value', fmtFull(verdict.p_value)],
    ['TOST p', fmtFull(verdict.tost_p)],
    ['Threshold', verdict.threshold == null ? 'none' : `±${fmtFull(verdict.threshold)}${unit}`],
  ];
  if (kpi.per_day_value != null && kpi.per_day_previous != null) {
    rows.push(['Per day', `${fmtFull(kpi.per_day_previous)} → ${fmtFull(kpi.per_day_value)}`]);
  }
  return (
    // A popover below the summary, so opening one tile does not stretch the whole row.
    <details
      className="group relative text-[13px] text-ink-muted"
      data-testid={`kpi-details-${kpi.id}`}
    >
      <summary className="cursor-pointer select-none font-medium text-ink-secondary hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent">
        Statistical details
      </summary>
      {/* At 1024 px a tile is ~170 px wide: keep a readable minimum width, and open the last tile leftwards. */}
      <div
        className={`absolute top-full z-20 mt-1.5 min-w-[240px] rounded-md border border-border bg-surface p-3 shadow-card ${
          alignRight ? '-right-4' : '-left-4'
        }`}
      >
        <dl className="grid grid-cols-[auto_1fr] gap-x-2 gap-y-0.5 tabular-nums">
          {rows.map(([name, value]) => (
            <div key={name} className="contents">
              <dt className="text-ink-muted">{name}</dt>
              <dd className="text-right text-ink-secondary">{value}</dd>
            </div>
          ))}
        </dl>
        <p className="mt-1.5 leading-snug">{verdict.method}</p>
      </div>
    </details>
  );
}

function LensFooter({
  kpi,
  verdict,
  alignRight,
}: {
  kpi: Kpi;
  verdict: Verdict;
  alignRight: boolean;
}) {
  const perDay = verdict.basis === 'per_day';
  const tested = verdict.estimate != null && verdict.ci_low != null && verdict.ci_high != null;
  return (
    <div className="mt-3 space-y-1.5 border-t border-border pt-2.5">
      <div className="flex flex-wrap items-center gap-x-1.5 gap-y-1">
        <VerdictPill
          state={verdict.state}
          direction={verdictDirection(verdict)}
          detail={verdictDetail(verdict, perDay)}
        />
        {tested && (
          <span className="tabular-nums text-[13px] text-ink-muted">{fmtP(verdict.p_value)}</span>
        )}
      </div>
      {tested ? (
        <div className="tabular-nums text-[13px] leading-snug text-ink-secondary">
          <Term id="interval_change_vs_level" className="font-medium text-ink-muted">
            {Math.round(verdict.ci_level * 100)}% CI of the change
          </Term>{' '}
          <span className="whitespace-nowrap">
            [{fmtVerdictValue(verdict.ci_low ?? 0, verdict.unit)},
          </span>{' '}
          <span className="whitespace-nowrap">
            {fmtVerdictValue(verdict.ci_high ?? 0, verdict.unit)}]
          </span>
          {perDay ? ' per day' : ''}
        </div>
      ) : (
        <div className="text-[13px] leading-snug text-ink-muted">{verdict.method}</div>
      )}
      {verdict.threshold != null && (
        <div className="tabular-nums text-[13px] leading-snug text-ink-muted">
          <Term id="tost">Worth acting on</Term>: ±
          {fmtVerdictValue(verdict.threshold, verdict.unit, false)}
          {perDay ? ' per day' : ''}
        </div>
      )}
      {tested && <KpiDetails kpi={kpi} verdict={verdict} alignRight={alignRight} />}
    </div>
  );
}

export function KpiStrip({
  kpis,
  sql,
  blindspots = [],
  blindspotsLoading = false,
  blindspotsError = null,
  loading = false,
  error = null,
  notice = null,
  onRetry,
  onInspectSql,
  onInvestigate,
  renderBlindspotSlot,
}: KpiStripProps) {
  const lens = useDashboardStore((s) => s.lens);
  const comparisonMode = useDashboardStore((s) => s.comparisonMode);
  const isStatistical = lens === 'statistical';
  const resetFilters = useDashboardStore((s) => s.resetFilters);
  const hasFilters = useDashboardStore((s) => countActiveFilters(s.filters) > 0);
  const partialLastMonth = useDashboardStore((s) => endsMidMonth((s.returnFilters ?? s.filters).date_to));
  const isRefetching = loading && kpis.length > 0;
  const sqlDisabled = loading || Boolean(error) || sql.length === 0;
  const priorLabel =
    comparisonMode === 'qoq'
      ? 'vs. prior quarter'
      : comparisonMode === 'custom'
        ? 'vs. prior window'
        : 'vs. prior month';

  return (
    <section
      aria-label="KPI summary strip"
      aria-busy={loading}
      className="space-y-3"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2.5">
          <h2 className="text-[13px] font-semibold uppercase tracking-wider text-ink-muted">
            Key Performance Indicators
          </h2>
          <span className="text-[13px] text-ink-muted" data-testid="kpi-window">
            {stripWindow(kpis) ?? 'Latest period vs. previous'} ·{' '}
            <span className="font-medium text-ink-secondary">
              {isStatistical ? 'Statistical Lens' : 'Traditional BI'}
            </span>
          </span>
          {isRefetching && (
            <span className="rounded-sm bg-accent-subtle px-2 py-0.5 text-[13px] font-medium text-accent-ink">
              Updating…
            </span>
          )}
        </div>

        <div className="flex items-center gap-2">
          {isStatistical && <ThresholdPopover />}
          <button
            type="button"
            disabled={sqlDisabled}
            onClick={() => onInspectSql('KPI Summary', sql)}
            className="inline-flex items-center gap-1.5 rounded-sm border border-border bg-surface px-2.5 py-1 text-[13px] font-medium text-ink-secondary transition-colors hover:border-border-strong hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:cursor-not-allowed disabled:opacity-50"
          >
            <svg
              className="h-3.5 w-3.5 text-ink-muted"
              viewBox="0 0 16 16"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.6"
              aria-hidden="true"
            >
              <path
                d="M5.5 4.5L2 8l3.5 3.5M10.5 4.5L14 8l-3.5 3.5"
                strokeLinecap="round"
                strokeLinejoin="round"
              />
            </svg>
            View SQL
          </button>
        </div>
      </div>

      {/* Blindspot Audit Status & KPI-targeted Blindspot Slot (L-FE-LENS hook) */}
      <div data-slot="kpi-blindspots" aria-live="polite">
        {isStatistical && blindspotsError ? (
          <div
            role="alert"
            className="flex flex-wrap items-center gap-2 rounded-md border border-warning/30 bg-warning-subtle px-3.5 py-2 text-xs text-warning"
          >
            <span className="rounded-sm bg-surface/80 px-1.5 py-0.5 text-[13px] font-semibold uppercase tracking-wide">
              Audit unavailable
            </span>
            <span className="text-ink-secondary">{blindspotsError}</span>
          </div>
        ) : isStatistical && blindspotsLoading && blindspots.length === 0 ? (
          <div className="rounded-md border border-border bg-surface-subtle px-3.5 py-2 text-xs text-ink-muted">
            Auditing active cohort for statistical blindspots…
          </div>
        ) : (
          isStatistical &&
          blindspots.length > 0 &&
          (renderBlindspotSlot ? (
            renderBlindspotSlot(blindspots)
          ) : (
            <BlindspotPanel
              items={blindspots}
              isStatistical={isStatistical}
              variant="banners"
              onInvestigate={onInvestigate}
            />
          ))
        )}
      </div>

      {error ? (
        <ErrorPanel title="Unable to load KPIs" message={error} onRetry={onRetry} />
      ) : notice ? (
        <EmptyPanel
          notice={notice}
          actionLabel="Reset filters"
          onAction={hasFilters ? resetFilters : undefined}
        />
      ) : loading && kpis.length === 0 ? (
        <div className="grid grid-cols-1 gap-grid-gap sm:grid-cols-2 lg:grid-cols-5">
          {Array.from({ length: 5 }).map((_, idx) => (
            <div
              key={idx}
              className="h-32 animate-pulse rounded-lg border border-border bg-surface p-4 shadow-card"
            >
              <div className="h-3 w-24 rounded bg-surface-muted" />
              <div className="mt-4 h-7 w-28 rounded bg-surface-muted" />
              <div className="mt-4 h-3 w-36 rounded bg-surface-muted" />
            </div>
          ))}
        </div>
      ) : (
        <div
          aria-busy={isRefetching}
          className={`grid grid-cols-1 gap-grid-gap sm:grid-cols-2 lg:grid-cols-5 ${
            isRefetching ? 'cursor-progress' : ''
          }`}
        >
          {kpis.map((kpi, index) => {
            const isPositive = (kpi.delta_pct ?? 0) > 0;
            const isNegative = (kpi.delta_pct ?? 0) < 0;
            const delta = deltaMeta(kpi);
            const verdict = isStatistical ? (kpi.verdict ?? null) : null;
            const line = changeLine(kpi);

            const deltaToneClasses = isPositive
              ? 'border-signal/25 bg-signal-subtle text-signal'
              : isNegative
                ? 'border-critical/25 bg-critical-subtle text-critical'
                : 'border-border bg-surface-muted text-ink-secondary';

            return (
              <article
                key={kpi.id}
                data-kpi-id={kpi.id}
                className={`flex flex-col justify-between rounded-lg border bg-surface p-4 shadow-card transition-colors ${
                  isStatistical ? 'border-accent/25' : 'border-border'
                }`}
              >
                <div>
                  <div className="flex items-start justify-between gap-2">
                    <span className="text-xs font-medium text-ink-secondary">
                      {kpi.label}
                    </span>
                    {isStatistical ? (
                      <span
                        aria-label={`Change ${lensChip(kpi, verdict)}`}
                        data-testid={`kpi-delta-${kpi.id}`}
                        style={chipStyle(verdict)}
                        className="inline-flex shrink-0 items-center rounded-sm border px-1.5 py-0.5 tabular-nums text-[13px] font-medium"
                      >
                        {lensChip(kpi, verdict)}
                      </span>
                    ) : (
                      <span
                        aria-label={delta.label}
                        title={kpi.delta_pct === null ? delta.label : undefined}
                        data-testid={`kpi-delta-${kpi.id}`}
                        className={`inline-flex shrink-0 items-center gap-0.5 rounded-sm border px-1.5 py-0.5 tabular-nums text-[13px] font-medium ${deltaToneClasses}`}
                      >
                        {delta.arrow !== null && (
                          <span aria-hidden="true" className="text-[13px]">
                            {delta.arrow}
                          </span>
                        )}
                        {delta.text}
                      </span>
                    )}
                  </div>

                  <div className="mt-2 tabular-nums text-kpi font-semibold tracking-tight text-ink">
                    {formatKpiValue(kpi.value, kpi.unit)}
                  </div>

                  <div className="mt-1 tabular-nums text-[13px] text-ink-muted">
                    Prev: {formatKpiValue(kpi.previous, kpi.unit)}
                  </div>

                  {kpi.sparkline && kpi.sparkline.length >= 2 && (
                    <KpiSparkline
                      kpiId={kpi.id}
                      points={kpi.sparkline}
                      unit={kpi.unit}
                      isStatistical={isStatistical}
                      partialLast={partialLastMonth}
                    />
                  )}

                  {line && (
                    <div
                      data-testid={`kpi-change-${kpi.id}`}
                      className="mt-1 tabular-nums text-[13px] text-ink-secondary"
                    >
                      {line}
                    </div>
                  )}

                  {kpi.median != null && (
                    <div className="mt-1 tabular-nums text-[13px] text-ink-secondary">
                      <Term id="median_vs_mean">Median</Term> {fmtUsd(kpi.median)}
                      {kpi.median_previous != null && (
                        <span className="text-ink-muted">
                          {' '}
                          (prev {fmtUsd(kpi.median_previous)})
                        </span>
                      )}
                    </div>
                  )}

                  {kpi.segment_note && (
                    <div className="mt-0.5 text-[13px] leading-snug text-ink-muted">
                      {kpi.segment_note.charAt(0).toUpperCase() + kpi.segment_note.slice(1)}
                    </div>
                  )}
                </div>

                {isStatistical && verdict ? (
                  <LensFooter kpi={kpi} verdict={verdict} alignRight={index === kpis.length - 1} />
                ) : (
                  <div className="mt-3 flex flex-wrap items-center justify-between gap-x-2 border-t border-border pt-2.5 text-[13px] text-ink-muted">
                    <span>{priorLabel}</span>
                    <span className="font-medium text-ink-secondary">Point est.</span>
                  </div>
                )}
              </article>
            );
          })}
        </div>
      )}
    </section>
  );
}
