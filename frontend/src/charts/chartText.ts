import type { Layout } from 'plotly.js';

/** One drawn series, reduced to what a text alternative can say about it. */
export interface SeriesText {
  name: string;
  points: number;
  /** Every point when the series is short enough to list; otherwise null. */
  rows: { x: string; y: string }[] | null;
  /** Range and ends of the x and y values, for long series and the spoken summary. */
  xRange: string | null;
  yRange: string | null;
}

export interface ChartText {
  xTitle: string;
  yTitle: string;
  summary: string;
  series: SeriesText[];
}

/** A series with more points than this is summarised in the table, not listed. */
const MAX_LISTED_POINTS = 40;
const MAX_SPOKEN_SERIES = 5;

type Loose = Record<string, unknown>;

export function axisTitle(axis: unknown): string {
  if (!axis || typeof axis !== 'object') return '';
  const title = (axis as { title?: unknown }).title;
  if (typeof title === 'string') return title;
  if (title && typeof title === 'object' && typeof (title as { text?: unknown }).text === 'string') {
    return (title as { text: string }).text;
  }
  return '';
}

function plain(text: string): string {
  return text.replace(/<[^>]*>/g, ' ').replace(/\s+/g, ' ').trim();
}

function asArray(value: unknown): unknown[] | null {
  if (Array.isArray(value)) return value;
  if (ArrayBuffer.isView(value) && 'length' in value) {
    return Array.from(value as unknown as ArrayLike<number>);
  }
  return null;
}

export function formatChartValue(value: unknown): string {
  if (value === null || value === undefined) return 'none';
  if (typeof value === 'number') {
    if (!Number.isFinite(value)) return 'none';
    return value.toLocaleString('en-US', { maximumFractionDigits: Math.abs(value) < 10 ? 3 : 1 });
  }
  if (value instanceof Date) return value.toISOString().slice(0, 10);
  return plain(String(value));
}

function rangeOf(values: unknown[] | null): string | null {
  if (!values || values.length === 0) return null;
  const numeric = values.filter((v): v is number => typeof v === 'number' && Number.isFinite(v));
  if (numeric.length === values.length) {
    // A loop, not Math.min(...values): spreading a large array overflows the call stack.
    let low = numeric[0];
    let high = numeric[0];
    for (const v of numeric) {
      if (v < low) low = v;
      if (v > high) high = v;
    }
    return `${formatChartValue(low)} to ${formatChartValue(high)}`;
  }
  const first = formatChartValue(values[0]);
  const last = formatChartValue(values[values.length - 1]);
  return first === last ? first : `${first} to ${last}`;
}

function isDrawnSeries(trace: Loose): boolean {
  if (trace.visible === false || trace.visible === 'legendonly') return false;
  if (trace.hoverinfo === 'skip' && !trace.name) return false;
  return true;
}

function seriesOf(trace: Loose, index: number): SeriesText | null {
  if (!isDrawnSeries(trace)) return null;
  const x = asArray(trace.x);
  const y = asArray(trace.y);
  const base = asArray(trace.base);
  const values = asArray(trace.values) ?? asArray(trace.r);
  const labels = asArray(trace.labels) ?? asArray(trace.theta);
  // A horizontal bar lists its categories on y and its values on x; read it as category, value.
  const flip = trace.orientation === 'h' && x !== null && y !== null;
  const xs = flip ? y : (x ?? labels);
  const ys = flip ? x : (y ?? values ?? asArray(trace.measure) ?? null);
  if (!xs && !ys) return null;
  const length = Math.max(xs?.length ?? 0, ys?.length ?? 0);
  if (length === 0) return null;
  const name =
    typeof trace.name === 'string' && trace.name.trim() !== ''
      ? plain(trace.name)
      : `Series ${index + 1}`;
  const listed = length <= MAX_LISTED_POINTS && !(base && !ys);
  const rows = listed
    ? Array.from({ length }, (_, i) => ({
        x: xs ? formatChartValue(xs[i]) : String(i + 1),
        y: ys ? formatChartValue(ys[i]) : '',
      }))
    : null;
  return { name, points: length, rows, xRange: rangeOf(xs), yRange: rangeOf(ys) };
}

/** The text alternative of a Plotly chart, read from its traces and axis titles. */
export function describeChart(data: readonly unknown[] | undefined, layout?: Partial<Layout>): ChartText {
  const horizontal = (data ?? []).some((t) => (t as Loose | null)?.orientation === 'h');
  const xTitle = plain(axisTitle(horizontal ? layout?.yaxis : layout?.xaxis));
  const yTitle = plain(axisTitle(horizontal ? layout?.xaxis : layout?.yaxis));
  const series: SeriesText[] = [];
  (data ?? []).forEach((trace, index) => {
    const entry = seriesOf(trace as unknown as Loose, index);
    if (entry) series.push(entry);
  });

  const axes = yTitle && xTitle ? `${yTitle} by ${xTitle}` : yTitle || xTitle;
  const head = `Chart${axes ? `: ${axes}` : ''}.`;
  if (series.length === 0) {
    return { xTitle, yTitle, series, summary: `${head} No plotted values.` };
  }
  const spoken = series.slice(0, MAX_SPOKEN_SERIES).map((s) => {
    const parts = [`${s.points} ${s.points === 1 ? 'point' : 'points'}`];
    if (s.yRange) parts.push(`values ${s.yRange}`);
    return `${s.name} (${parts.join(', ')})`;
  });
  const more = series.length > MAX_SPOKEN_SERIES ? `, and ${series.length - MAX_SPOKEN_SERIES} more` : '';
  const count = series.length === 1 ? '1 series' : `${series.length} series`;
  return {
    xTitle,
    yTitle,
    series,
    summary: `${head} ${count}: ${spoken.join('; ')}${more}. Use "Show data table" below for the values.`,
  };
}
