import type { ReactNode } from 'react';

/**
 * A pulsing placeholder with a readable label. Only the background pulses: fading the text
 * with it would drop its contrast below 4.5:1 for part of every cycle.
 */
export function LoadingBlock({ heightPx, children }: { heightPx: number; children: ReactNode }) {
  return (
    <div
      role="status"
      style={{ height: `${heightPx}px` }}
      className="relative flex items-center justify-center rounded-md text-[13px] text-ink-secondary"
    >
      <span aria-hidden="true" className="absolute inset-0 animate-pulse rounded-md bg-surface-muted/60" />
      <span className="relative">{children}</span>
    </div>
  );
}
