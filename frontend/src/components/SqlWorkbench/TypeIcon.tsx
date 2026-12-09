import type { SqlColumnRole } from './types';

export interface TypeIconProps {
  role: SqlColumnRole;
  dtype?: string;
}

const ROLE_META: Record<
  SqlColumnRole,
  { badge: string; label: string; className: string }
> = {
  numeric: {
    badge: '#',
    label: 'Numeric',
    className: 'bg-accent-subtle text-accent-ink border-accent/20',
  },
  categorical: {
    badge: 'Aa',
    label: 'Text / Categorical',
    className: 'bg-surface-muted text-ink-secondary border-border',
  },
  date: {
    badge: '📅',
    label: 'Date / Timestamp',
    className: 'bg-signal-subtle text-signal border-signal/20',
  },
  boolean: {
    badge: '0/1',
    label: 'Boolean',
    className: 'bg-warning-subtle text-warning border-warning/25',
  },
  id: {
    badge: 'ID',
    label: 'Identifier',
    className: 'bg-noise-subtle text-ink-muted border-border',
  },
};

export function TypeIcon({ role, dtype }: TypeIconProps) {
  const meta = ROLE_META[role] ?? ROLE_META.categorical;
  const tooltip = dtype ? `${meta.label} (${dtype})` : meta.label;

  return (
    <span
      role="img"
      title={tooltip}
      aria-label={tooltip}
      className={`inline-flex h-4 min-w-[22px] shrink-0 items-center justify-center rounded-sm border px-1 font-mono text-[13px] font-semibold leading-none ${meta.className}`}
    >
      {role === 'date' ? (
        <svg
          className="h-2.5 w-2.5"
          viewBox="0 0 16 16"
          fill="none"
          stroke="currentColor"
          strokeWidth="1.6"
          aria-hidden="true"
        >
          <rect x="2" y="3" width="12" height="11" rx="1.5" />
          <path d="M5 1.5V4M11 1.5V4M2 6.5h12" strokeLinecap="round" />
        </svg>
      ) : (
        meta.badge
      )}
    </span>
  );
}
