export type TourPlacement = 'bottom' | 'top' | 'right' | 'left';

export interface RectBox {
  top: number;
  left: number;
  right: number;
  bottom: number;
  width: number;
  height: number;
}

export interface BarPosition {
  top: number;
  left: number;
  placement: TourPlacement | 'floating';
}

const VIEWPORT_MARGIN = 12;
const TARGET_GAP = 14;

export function toRectBox(rect: DOMRect | RectBox): RectBox {
  return {
    top: rect.top,
    left: rect.left,
    right: rect.right,
    bottom: rect.bottom,
    width: rect.width,
    height: rect.height,
  };
}

export function rectsOverlap(a: RectBox, b: RectBox, padding = 6): boolean {
  return (
    a.left < b.right + padding &&
    a.right > b.left - padding &&
    a.top < b.bottom + padding &&
    a.bottom > b.top - padding
  );
}

function clamp(value: number, min: number, max: number): number {
  if (max < min) return min;
  return Math.min(Math.max(value, min), max);
}

function makeBox(top: number, left: number, width: number, height: number): RectBox {
  return {
    top,
    left,
    right: left + width,
    bottom: top + height,
    width,
    height,
  };
}

function overlapArea(a: RectBox, b: RectBox): number {
  const xOverlap = Math.max(0, Math.min(a.right, b.right) - Math.max(a.left, b.left));
  const yOverlap = Math.max(0, Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top));
  return xOverlap * yOverlap;
}

function buildCandidates(
  target: RectBox,
  barWidth: number,
  barHeight: number,
  viewportWidth: number,
  viewportHeight: number,
  minTop: number,
  order: readonly TourPlacement[],
): { placement: TourPlacement; box: RectBox }[] {
  const maxLeft = Math.max(VIEWPORT_MARGIN, viewportWidth - barWidth - VIEWPORT_MARGIN);
  const maxTop = Math.max(minTop, viewportHeight - barHeight - VIEWPORT_MARGIN);
  const centeredLeft = clamp(
    target.left + (target.width - barWidth) / 2,
    VIEWPORT_MARGIN,
    maxLeft,
  );
  const centeredTop = clamp(
    target.top + (target.height - barHeight) / 2,
    minTop,
    maxTop,
  );

  const rawByPlacement: Record<TourPlacement, RectBox> = {
    bottom: makeBox(
      clamp(target.bottom + TARGET_GAP, minTop, maxTop),
      centeredLeft,
      barWidth,
      barHeight,
    ),
    top: makeBox(
      clamp(target.top - barHeight - TARGET_GAP, minTop, maxTop),
      centeredLeft,
      barWidth,
      barHeight,
    ),
    right: makeBox(
      centeredTop,
      clamp(target.right + TARGET_GAP, VIEWPORT_MARGIN, maxLeft),
      barWidth,
      barHeight,
    ),
    left: makeBox(
      centeredTop,
      clamp(target.left - barWidth - TARGET_GAP, VIEWPORT_MARGIN, maxLeft),
      barWidth,
      barHeight,
    ),
  };

  return order.map((placement) => ({
    placement,
    box: rawByPlacement[placement],
  }));
}

/**
 * Compute a viewport-clamped position for the floating tour bar that never covers
 * the highlighted target element whenever non-overlapping space exists.
 */
export function computeTourBarPosition(params: {
  targetRect: RectBox | null;
  barWidth: number;
  barHeight: number;
  viewportWidth: number;
  viewportHeight: number;
  safeTop: number;
  preferredPlacement?: TourPlacement;
}): BarPosition {
  const {
    targetRect,
    barWidth,
    barHeight,
    viewportWidth,
    viewportHeight,
    safeTop,
    preferredPlacement = 'bottom',
  } = params;

  const clampedSafeTop = clamp(safeTop, VIEWPORT_MARGIN, Math.max(VIEWPORT_MARGIN, viewportHeight - barHeight - VIEWPORT_MARGIN));
  const maxLeft = Math.max(VIEWPORT_MARGIN, viewportWidth - barWidth - VIEWPORT_MARGIN);
  const maxTop = Math.max(VIEWPORT_MARGIN, viewportHeight - barHeight - VIEWPORT_MARGIN);

  if (!targetRect) {
    return {
      top: clamp((viewportHeight - barHeight) / 2, clampedSafeTop, maxTop),
      left: clamp((viewportWidth - barWidth) / 2, VIEWPORT_MARGIN, maxLeft),
      placement: 'floating',
    };
  }

  const order: TourPlacement[] = Array.from(
    new Set<TourPlacement>([preferredPlacement, 'bottom', 'top', 'right', 'left']),
  );

  // Pass 1: strictly below sticky header & zero overlap with target.
  const safeCandidates = buildCandidates(
    targetRect,
    barWidth,
    barHeight,
    viewportWidth,
    viewportHeight,
    clampedSafeTop,
    order,
  );
  for (const candidate of safeCandidates) {
    if (!rectsOverlap(candidate.box, targetRect, 8)) {
      return {
        top: candidate.box.top,
        left: candidate.box.left,
        placement: candidate.placement,
      };
    }
  }

  // Pass 2: allow floating near top of viewport (over header, never over target).
  const fullCandidates = buildCandidates(
    targetRect,
    barWidth,
    barHeight,
    viewportWidth,
    viewportHeight,
    VIEWPORT_MARGIN,
    order,
  );
  for (const candidate of fullCandidates) {
    if (!rectsOverlap(candidate.box, targetRect, 8)) {
      return {
        top: candidate.box.top,
        left: candidate.box.left,
        placement: candidate.placement,
      };
    }
  }

  // Pass 3: check all 4 viewport corners for zero overlap.
  const corners: { placement: TourPlacement; box: RectBox }[] = [
    { placement: 'top', box: makeBox(VIEWPORT_MARGIN, maxLeft, barWidth, barHeight) },
    { placement: 'bottom', box: makeBox(maxTop, maxLeft, barWidth, barHeight) },
    { placement: 'top', box: makeBox(VIEWPORT_MARGIN, VIEWPORT_MARGIN, barWidth, barHeight) },
    { placement: 'bottom', box: makeBox(maxTop, VIEWPORT_MARGIN, barWidth, barHeight) },
  ];
  for (const corner of corners) {
    if (!rectsOverlap(corner.box, targetRect, 6)) {
      return {
        top: corner.box.top,
        left: corner.box.left,
        placement: corner.placement,
      };
    }
  }

  // Fallback on constrained viewports: choose placement with minimum overlap area.
  const allFallback = [...fullCandidates, ...corners];
  let best = allFallback[0];
  let bestArea = overlapArea(best.box, targetRect);
  for (const candidate of allFallback.slice(1)) {
    const area = overlapArea(candidate.box, targetRect);
    if (area < bestArea) {
      best = candidate;
      bestArea = area;
    }
  }
  return {
    top: best.box.top,
    left: best.box.left,
    placement: best.placement,
  };
}

/**
 * Scroll the page smoothly so the target element and its preferred tour-bar margin
 * are comfortably inside the viewport below the sticky header.
 */
export function scrollTargetIntoView(
  element: HTMLElement,
  safeTop: number,
  barWidth: number,
  barHeight: number,
  preferredPlacement: TourPlacement,
): void {
  const rect = element.getBoundingClientRect();
  const viewportW = window.innerWidth;
  const viewportH = window.innerHeight;
  const bottomMargin = 12;

  const hasHorizontalRoom =
    (preferredPlacement === 'left' &&
      rect.left >= barWidth + TARGET_GAP + VIEWPORT_MARGIN) ||
    (preferredPlacement === 'right' &&
      viewportW - rect.right >= barWidth + TARGET_GAP + VIEWPORT_MARGIN);

  if (hasHorizontalRoom) {
    const desiredTop = safeTop + 12;
    if (rect.top >= safeTop + 6 && rect.bottom <= viewportH - bottomMargin) {
      return;
    }
    window.scrollTo({
      top: Math.max(0, window.scrollY + (rect.top - desiredTop)),
      behavior: 'smooth',
    });
    return;
  }

  // When floating above/below is needed (e.g. 1024px wide), guarantee room for the bar.
  const minSpaceForTopBar = VIEWPORT_MARGIN + barHeight + TARGET_GAP;
  const maxTopForBottomFit = Math.max(
    VIEWPORT_MARGIN,
    viewportH - rect.height - bottomMargin,
  );

  // Prefer placing above if target is tall or preferredPlacement is top; otherwise below sticky header.
  const useTopPlacement =
    preferredPlacement === 'top' ||
    rect.height > viewportH - safeTop - barHeight - TARGET_GAP - bottomMargin;

  if (useTopPlacement) {
    const desiredTop =
      maxTopForBottomFit >= minSpaceForTopBar
        ? maxTopForBottomFit
        : minSpaceForTopBar;
    if (
      rect.top >= minSpaceForTopBar &&
      rect.bottom <= viewportH - bottomMargin
    ) {
      return;
    }
    window.scrollTo({
      top: Math.max(0, window.scrollY + (rect.top - desiredTop)),
      behavior: 'smooth',
    });
    return;
  }

  const desiredTop = safeTop + 12;
  const fitsWithBarBelow =
    rect.bottom + TARGET_GAP + barHeight + VIEWPORT_MARGIN <= viewportH;
  if (rect.top >= safeTop + 6 && fitsWithBarBelow) {
    return;
  }
  window.scrollTo({
    top: Math.max(0, window.scrollY + (rect.top - desiredTop)),
    behavior: 'smooth',
  });
}
