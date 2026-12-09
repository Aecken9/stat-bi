import type { ValidationCheck } from '../../methods/results';
import { semanticColors } from '../../theme';
import { bandText, pct, stripWindow } from './format';

const WIDTH = 132;
const HEIGHT = 18;

/** The estimate (dot) and its simulation error (whisker) against the target band (shaded). */
export function EstimateStrip({ check }: { check: ValidationCheck }) {
  const [lo, hi] = stripWindow(check.metric);
  const x = (v: number) => ((Math.min(Math.max(v, lo), hi) - lo) / (hi - lo)) * WIDTH;
  const bandLeft = x(check.target_lo);
  const bandRight = x(check.target_hi);
  const failing = check.role === 'guarantee' ? !check.pass : false;
  const ink = failing ? semanticColors.down.fg : semanticColors.adjusted.fg;
  const label = `Estimate ${pct(check.estimate)}, plus or minus ${pct(check.mc_se)} simulation error; target ${bandText(check)}`;
  return (
    <svg
      role="img"
      aria-label={label}
      width={WIDTH}
      height={HEIGHT}
      viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
      className="shrink-0"
    >
      <title>{label}</title>
      <rect x={0} y={7} width={WIDTH} height={4} rx={2} fill={semanticColors.raw.bg} />
      <rect
        x={bandLeft}
        y={3}
        width={Math.max(bandRight - bandLeft, 2)}
        height={12}
        rx={2}
        fill={semanticColors.adjusted.bg}
        stroke={semanticColors.adjusted.border}
      />
      <line
        x1={x(check.estimate - check.mc_se)}
        x2={x(check.estimate + check.mc_se)}
        y1={9}
        y2={9}
        stroke={ink}
        strokeWidth={1.5}
      />
      <circle cx={x(check.estimate)} cy={9} r={4} fill={ink} />
    </svg>
  );
}
