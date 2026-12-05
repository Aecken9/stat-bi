export interface Box {
  top: number;
  left: number;
  width: number;
  height: number;
}

/** The part of the viewport between the sticky header and the tour bar. */
export interface Band {
  top: number;
  bottom: number;
}

export const DOCK_OFFSET_PX = 12;
const BAND_GAP_PX = 10;

export function visibleBand(dockHeight: number): Band {
  const header = document.querySelector('header');
  const top = (header?.offsetHeight ?? 0) + BAND_GAP_PX;
  const bottom = window.innerHeight - dockHeight - DOCK_OFFSET_PX - BAND_GAP_PX;
  return { top, bottom: Math.max(top, bottom) };
}

export function unionBox(elements: Element[]): Box {
  const rects = elements.map((element) => element.getBoundingClientRect());
  const top = Math.min(...rects.map((r) => r.top));
  const left = Math.min(...rects.map((r) => r.left));
  const right = Math.max(...rects.map((r) => r.right));
  const bottom = Math.max(...rects.map((r) => r.bottom));
  return {
    top: Math.round(top),
    left: Math.round(left),
    width: Math.round(right - left),
    height: Math.round(bottom - top),
  };
}

/** The largest candidate that fits in the band, else the smallest one. */
export function pickTarget(candidates: Element[][], band: Band): Box | null {
  let box: Box | null = null;
  for (const group of candidates) {
    box = unionBox(group);
    if (box.height <= band.bottom - band.top) break;
  }
  return box;
}

export function isInBand(box: Box, band: Band): boolean {
  if (box.height > band.bottom - band.top) return Math.abs(box.top - band.top) <= 4;
  return box.top >= band.top - 2 && box.top + box.height <= band.bottom + 2;
}

export function scrollIntoBand(box: Box, band: Band, instant: boolean): void {
  const spare = Math.max(0, band.bottom - band.top - box.height);
  const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  window.scrollTo({
    top: Math.max(0, window.scrollY + box.top - band.top - Math.min(24, spare / 2)),
    behavior: instant || reduceMotion ? 'instant' : 'smooth',
  });
}
