import { semanticColors } from '../../theme';
import type { RowStatus } from './format';

const COPY: Record<RowStatus, { label: string; glyph: string; hover: string }> = {
  pass: {
    label: 'Within target',
    glyph: '✓',
    hover: 'The estimate is inside the target band.',
  },
  borderline: {
    label: 'Borderline',
    glyph: '≈',
    hover:
      'The estimate is just outside the target band, by no more than simulation noise could explain.',
  },
  fail: {
    label: 'Outside target',
    glyph: '✕',
    hover:
      'The estimate is outside the target band even after allowing for simulation noise. This is a real finding about the method.',
  },
  'contrast-shown': {
    label: 'Problem shown',
    glyph: '◆',
    hover:
      'A contrast: a naive shortcut, or a method used where its assumption is broken. It misses its target here, as expected.',
  },
  'contrast-missed': {
    label: 'Problem not shown',
    glyph: '✕',
    hover:
      'A deliberately naive variant that was expected to miss, but did not. The scenario is not stressing the method.',
  },
};

function styleFor(status: RowStatus) {
  switch (status) {
    case 'pass':
      return {
        backgroundColor: semanticColors.adjusted.bg,
        color: semanticColors.adjusted.fg,
        borderColor: semanticColors.adjusted.border,
        borderStyle: 'solid' as const,
      };
    case 'fail':
    case 'contrast-missed':
      return {
        backgroundColor: semanticColors.down.solidBg,
        color: semanticColors.down.solidFg,
        borderColor: semanticColors.down.solidBg,
        borderStyle: 'solid' as const,
      };
    case 'borderline':
      return {
        backgroundColor: semanticColors.caution.bg,
        color: semanticColors.caution.fg,
        borderColor: semanticColors.caution.border,
        borderStyle: 'solid' as const,
      };
    case 'contrast-shown':
    default:
      return {
        backgroundColor: semanticColors.neutral.bg,
        color: semanticColors.neutral.fg,
        borderColor: semanticColors.neutral.border,
        borderStyle: 'dashed' as const,
      };
  }
}

/** Result pill. Colour never carries the result alone: the glyph and the words do too. */
export function ResultPill({ status }: { status: RowStatus }) {
  const copy = COPY[status];
  return (
    <span
      title={copy.hover}
      data-status={status}
      className="inline-flex items-center gap-1 whitespace-nowrap rounded-full border px-2 py-0.5 text-[13px] font-medium"
      style={styleFor(status)}
    >
      <span aria-hidden="true">{copy.glyph}</span>
      {copy.label}
    </span>
  );
}
