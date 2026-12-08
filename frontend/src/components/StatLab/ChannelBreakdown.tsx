/**
 * Conversion by channel for the two quarters a comparison is about: the split
 * behind the Simpson's paradox preset. It shows what the dashboard's channel
 * endpoint computes for that window and runs no test of its own.
 */
import { useMemo, useState } from 'react';
import type { Data, Layout } from 'plotly.js';
import type { components } from '../../api/types';
import { usePanel } from '../../state/usePanel';
import { theme } from '../../theme';
import {
  formatSignedPp,
  parseChannelData,
  parseChannelOverlay,
  wilsonCiPct,
  type ChannelChartData,
  type ChannelLensOverlay,
} from '../lens/types';
import { EmptyPanel, ErrorPanel } from '../PanelMessage';
import { ConceptButton, EvidenceBadge, Term } from '../explain';
import { ChartFrame } from './ChartFrame';
import { formatPercent, formatSignedMinus } from './format';
import type { QuarterWindow } from './quarters';
import type { Filters, SqlTraceEntry } from './types';

type ChartResponse = components['schemas']['ChartResponse'];

export interface ChannelBreakdownProps {
  /** The cohort of the comparison; its dates contain both quarters. */
  filters: Filters;
  window: QuarterWindow;
  onInspectSql: (title: string, traces: SqlTraceEntry[]) => void;
}

export function ChannelBreakdown({ filters, window, onInspectSql }: ChannelBreakdownProps) {
  const [attempt, setAttempt] = useState(0);
  const body = JSON.stringify({
    filters: { ...filters, date_from: window.from, date_to: window.to },
    lens: 'statistical',
  });
  const panel = usePanel<ChartResponse>({
    enabled: true,
    path: '/api/dashboard/chart/channel',
    body,
    keepStale: false,
    attempt,
  });
  const data = useMemo(() => (panel.data ? parseChannelData(panel.data.data) : null), [panel.data]);
  const overlay = useMemo(
    () => (panel.data ? parseChannelOverlay(panel.data.lens_overlay) : null),
    [panel.data],
  );
  const sql = panel.data?.sql ?? [];
  const [first, second] = window.labels;

  return (
    <section
      data-testid="statlab-channel-breakdown"
      aria-label="Conversion by channel"
      aria-busy={panel.loading}
      className="min-w-0 overflow-hidden rounded-lg border border-border bg-surface shadow-card"
    >
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border bg-surface-subtle px-5 py-3">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-1.5">
            <h3 className="text-xs font-semibold uppercase tracking-wider text-ink-muted">
              Per-channel view · {first} vs {second}
            </h3>
            <EvidenceBadge level="descriptive" />
            <ConceptButton id="rate_vs_mix" label="Explain rate vs. mix" />
          </div>
          <p className="mt-0.5 text-[11px] text-ink-muted">
            The same cohort split by acquisition channel, with{' '}
            <Term id="confidence_interval">95% intervals</Term> per bar. No channel is
            tested on its own here.
          </p>
        </div>
        <button
          type="button"
          disabled={sql.length === 0}
          onClick={() => onInspectSql('Stat Lab · Conversion by channel', sql)}
          className="rounded-sm border border-border bg-surface px-2.5 py-1 text-xs font-medium text-ink-secondary transition-colors hover:border-border-strong hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:cursor-not-allowed disabled:opacity-50"
        >
          View SQL
        </button>
      </div>
      <div className="space-y-3 p-4">
        {panel.error ? (
          <ErrorPanel
            title="Unable to load the per-channel view"
            message={panel.error}
            onRetry={() => setAttempt((n) => n + 1)}
          />
        ) : panel.notice ? (
          <EmptyPanel notice={panel.notice} />
        ) : !data ? (
          <div className="h-64 animate-pulse rounded-md bg-surface-muted" />
        ) : (
          <Breakdown data={data} overlay={overlay} />
        )}
      </div>
    </section>
  );
}

function simpsonDetail(
  data: ChannelChartData,
  overlay: ChannelLensOverlay,
): { against: number; total: number; direction: 'rose' | 'fell'; overallDir: 'fell' | 'rose' } | null {
  const total = overlay.kitagawa?.total_change_pp;
  if (!overlay.simpson_detected || total === undefined) return null;
  const against = data.rows.filter((row) => {
    const change = row.q3.conversion_pct - row.q2.conversion_pct;
    return total < 0 ? change > 0 : change < 0;
  }).length;
  return {
    against,
    total: data.rows.length,
    direction: total < 0 ? 'rose' : 'fell',
    overallDir: total < 0 ? 'fell' : 'rose',
  };
}

function Breakdown({
  data,
  overlay,
}: {
  data: ChannelChartData;
  overlay: ChannelLensOverlay | null;
}) {
  const [first = 'Earlier', second = 'Later'] = data.periods;
  const rows = useMemo(
    () => [
      ...data.rows.map((row) => ({
        ...row,
        lens: overlay?.channels.find((c) => c.channel === row.channel) ?? null,
      })),
      ...(data.overall ? [{ channel: 'Overall', ...data.overall, lens: null }] : []),
    ],
    [data, overlay],
  );

  const plot = useMemo(() => {
    const bar = (quarter: 'q2' | 'q3', name: string, color: string): Data => {
      const rates = rows.map((row) => row[quarter].conversion_pct);
      // The response has no interval for the overall column: Wilson, as on the dashboard.
      const intervals = rows.map(
        (row, i) =>
          row.lens?.[`${quarter}_ci_pct`] ??
          wilsonCiPct(row[quarter].orders, row[quarter].sessions) ?? [rates[i], rates[i]],
      );
      return {
        type: 'bar',
        name,
        x: rows.map((row) => row.channel),
        y: rates,
        marker: { color },
        error_y: {
          type: 'data',
          symmetric: false,
          array: intervals.map(([, high], i) => Math.max(0, high - rates[i])),
          arrayminus: intervals.map(([low], i) => Math.max(0, rates[i] - low)),
          color: theme.colors.textPrimary,
          thickness: 1.25,
          width: 3,
        },
        hovertemplate: `<b>%{x}</b><br>${name}: %{y:.2f}%<extra></extra>`,
      };
    };
    const layout: Partial<Layout> = {
      barmode: 'group',
      showlegend: true,
      margin: { l: 48, r: 12, t: 28, b: 36 },
      yaxis: { title: { text: 'Conversion (%)' }, ticksuffix: '%', rangemode: 'tozero' },
    };
    return {
      data: [
        bar('q2', first, theme.colors.chartPalette[4]),
        bar('q3', second, theme.colors.chartPalette[0]),
      ],
      layout,
    };
  }, [rows, first, second]);

  const simpson = overlay ? simpsonDetail(data, overlay) : null;
  const kitagawa = overlay?.kitagawa ?? null;
  const share = (value: number | null | undefined) =>
    value === null || value === undefined ? '—' : `${value.toFixed(1)}%`;
  const points = (value: number | null | undefined) =>
    value === null || value === undefined ? '—' : formatSignedMinus(formatSignedPp(value));
  const formatChangeCell = (prev: number, curr: number) => {
    const diffPp = formatSignedMinus(formatSignedPp(curr - prev));
    if (prev <= 0) return diffPp;
    const relPct = ((curr - prev) / prev) * 100;
    return `${diffPp} (${formatSignedMinus(formatPercent(relPct, 1, true))})`;
  };

  return (
    <>
      {simpson && (
        <p
          role="status"
          className="rounded-md border border-critical/30 bg-critical-subtle/50 px-3 py-2 text-xs font-semibold text-critical"
        >
          <Term id="simpsons_paradox">Simpson&apos;s paradox</Term>: conversion{' '}
          {simpson.direction} in {simpson.against} of {simpson.total} channels while the
          overall rate {simpson.overallDir}.
        </p>
      )}
      {kitagawa && (
        <p className="tabular-nums text-xs text-ink-secondary">
          Overall change {formatSignedMinus(formatSignedPp(kitagawa.total_change_pp))} ={' '}
          <Term id="kitagawa">rate effect</Term>{' '}
          {formatSignedMinus(formatSignedPp(kitagawa.rate_effect_pp))} (conversion within channels) +{' '}
          <Term id="kitagawa">mix effect</Term>{' '}
          {formatSignedMinus(formatSignedPp(kitagawa.mix_effect_pp))} (where the sessions came from).
        </p>
      )}
      <ChartFrame data={plot.data} layout={plot.layout} heightPx={260} />
      <div className="overflow-x-auto rounded-md border border-border">
        <table className="w-full text-left text-xs">
          <thead className="border-b border-border bg-surface-subtle text-[11px] font-semibold text-ink-muted">
            <tr>
              <th className="px-3 py-2">Channel</th>
              <th className="px-3 py-2 text-right">{first}</th>
              <th className="px-3 py-2 text-right">{second}</th>
              <th className="px-3 py-2 text-right">Change</th>
              <th className="px-3 py-2 text-right">Share of sessions</th>
              <th className="px-3 py-2 text-right">Rate effect</th>
              <th className="px-3 py-2 text-right">Mix effect</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-border tabular-nums">
            {rows.map((row) => (
              <tr
                key={row.channel}
                className={row.channel === 'Overall' ? 'bg-surface-subtle font-semibold' : ''}
              >
                <td className="px-3 py-1.5 text-ink">{row.channel}</td>
                <td className="px-3 py-1.5 text-right text-ink-secondary">
                  {row.q2.conversion_pct.toFixed(2)}%
                </td>
                <td className="px-3 py-1.5 text-right text-ink-secondary">
                  {row.q3.conversion_pct.toFixed(2)}%
                </td>
                <td className="px-3 py-1.5 text-right text-ink">
                  {formatChangeCell(row.q2.conversion_pct, row.q3.conversion_pct)}
                </td>
                <td className="px-3 py-1.5 text-right text-ink-secondary">
                  {row.lens
                    ? `${share(row.lens.q2_share_pct)} → ${share(row.lens.q3_share_pct)}`
                    : row.channel === 'Overall'
                      ? '100%'
                      : '—'}
                </td>
                <td className="px-3 py-1.5 text-right text-ink-secondary">
                  {points(row.lens ? row.lens.rate_effect_pp : kitagawa?.rate_effect_pp)}
                </td>
                <td className="px-3 py-1.5 text-right text-ink-secondary">
                  {points(row.lens ? row.lens.mix_effect_pp : kitagawa?.mix_effect_pp)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}
