import { useEffect, useMemo, useRef, useState } from 'react';
import { PlotlyChart, type PlotlyChartProps } from '../../charts/PlotlyChart';

/**
 * Container-aware Plotly wrapper for Stat Lab cards.
 * Observes its own box width via ResizeObserver and passes an explicit pixel
 * width into Plotly layout so charts never overflow CSS grid cells (e.g. at
 * 1024 px) and resize cleanly when hidden module tabs become visible.
 */
export function ChartFrame({
  layout,
  heightPx = 250,
  className = '',
  ...rest
}: PlotlyChartProps) {
  const containerRef = useRef<HTMLDivElement>(null);
  const [measuredWidth, setMeasuredWidth] = useState<number>(0);

  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;

    const update = () => {
      const next = Math.floor(el.getBoundingClientRect().width);
      if (next > 0) {
        setMeasuredWidth((prev) => (prev === next ? prev : next));
      }
    };

    update();

    if (typeof ResizeObserver === 'undefined') {
      window.addEventListener('resize', update);
      return () => window.removeEventListener('resize', update);
    }

    const observer = new ResizeObserver((entries) => {
      for (const entry of entries) {
        const next = Math.floor(entry.contentRect.width);
        if (next > 0) {
          setMeasuredWidth((prev) => (prev === next ? prev : next));
        }
      }
    });
    observer.observe(el);
    return () => observer.disconnect();
  }, []);

  const sizedLayout = useMemo(() => {
    if (measuredWidth <= 0) return layout;
    return {
      ...layout,
      autosize: false,
      width: measuredWidth,
      height: heightPx,
    };
  }, [layout, measuredWidth, heightPx]);

  return (
    <div
      ref={containerRef}
      className={`min-w-0 w-full overflow-hidden ${className}`}
      style={measuredWidth > 0 ? undefined : { height: `${heightPx}px` }}
    >
      {measuredWidth > 0 ? (
        <PlotlyChart
          layout={sizedLayout}
          heightPx={heightPx}
          {...rest}
        />
      ) : (
        <div
          className="flex w-full items-center justify-center rounded bg-surface-muted/40 text-xs text-ink-muted"
          style={{ height: `${heightPx}px` }}
        >
          Preparing chart…
        </div>
      )}
    </div>
  );
}
