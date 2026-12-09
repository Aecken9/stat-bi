import type { Data } from 'plotly.js';
import { PlotlyChart } from '../../charts/PlotlyChart';
import type { ValidationCheck } from '../../methods/results';
import { semanticColors, theme } from '../../theme';
import { effectUnitLabel } from './format';

interface Curve {
  name: string;
  unit: string | undefined;
  points: ValidationCheck[];
}

/** Group the checks that carry a `curve` name, each ordered by effect size. */
function powerCurves(checks: ValidationCheck[]): Curve[] {
  const byName = new Map<string, Curve>();
  for (const check of checks) {
    if (check.curve === undefined || check.effect === undefined) continue;
    const curve = byName.get(check.curve) ?? {
      name: check.curve,
      unit: check.effect_unit,
      points: [],
    };
    curve.points.push(check);
    byName.set(check.curve, curve);
  }
  return [...byName.values()].map((curve) => ({
    ...curve,
    points: [...curve.points].sort((a, b) => (a.effect ?? 0) - (b.effect ?? 0)),
  }));
}

/** The reference power the harness compared against, when the check recorded one. */
function referencePower(check: ValidationCheck): number | undefined {
  return check.detail?.analytic_power ?? check.detail?.t_test_power;
}

function referenceLabel(check: ValidationCheck): string {
  return check.detail?.t_test_power === undefined ? 'Theory' : 't-test (for comparison)';
}

function CurveChart({ curve }: { curve: Curve }) {
  const effects = curve.points.map((p) => p.effect as number);
  const reference = curve.points.map(referencePower);
  const hasReference = reference.every((v) => v !== undefined);
  const data: Data[] = [
    {
      type: 'scatter',
      mode: 'lines+markers',
      name: 'Simulated',
      x: effects,
      y: curve.points.map((p) => p.estimate),
      error_y: {
        type: 'data',
        array: curve.points.map((p) => 1.96 * p.mc_se),
        visible: true,
        color: semanticColors.adjusted.fg,
        thickness: 1.5,
      },
      line: { color: semanticColors.adjusted.fg, width: 2 },
      marker: { color: semanticColors.adjusted.fg, size: 7 },
      hovertemplate: '%{y:.1%} at %{x}<extra>Simulated</extra>',
    },
  ];
  if (hasReference) {
    data.push({
      type: 'scatter',
      mode: 'lines',
      name: referenceLabel(curve.points[0]),
      x: effects,
      y: reference as number[],
      line: { color: semanticColors.raw.fg, width: 1.5, dash: 'dash' },
      hovertemplate: `%{y:.1%} at %{x}<extra>${referenceLabel(curve.points[0])}</extra>`,
    });
  }
  return (
    <figure className="min-w-0 rounded-md border border-border bg-surface p-3">
      <figcaption className="text-[13px] font-medium text-ink">{curve.name}</figcaption>
      <PlotlyChart
        heightPx={230}
        data={data}
        layout={{
          font: { size: 13, color: theme.colors.textPrimary },
          margin: { l: 52, r: 12, t: 12, b: 52 },
          xaxis: {
            title: { text: effectUnitLabel(curve.unit), font: { size: 13 } },
            tickfont: { size: 13 },
            tickvals: effects,
          },
          yaxis: {
            title: { text: 'Detection rate', font: { size: 13 } },
            range: [0, 1.05],
            tickformat: '.0%',
            tickfont: { size: 13 },
          },
          legend: { orientation: 'h', y: -0.42, x: 0, font: { size: 13 } },
        }}
      />
    </figure>
  );
}

/** Power curves as small multiples: how often each method finds an effect of a given size. */
export function PowerCurves({ checks }: { checks: ValidationCheck[] }) {
  const curves = powerCurves(checks);
  if (curves.length === 0) return null;
  return (
    <div data-testid="power-curves" className="grid grid-cols-1 gap-3 md:grid-cols-2 2xl:grid-cols-4">
      {curves.map((curve) => (
        <CurveChart key={curve.name} curve={curve} />
      ))}
    </div>
  );
}
