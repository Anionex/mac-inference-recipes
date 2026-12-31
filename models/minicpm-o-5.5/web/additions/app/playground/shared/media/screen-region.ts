// Relative to the source pixels, never to the letterboxed preview.
export type Region = { x: number; y: number; w: number; h: number };
export const screenRegions = new WeakMap<MediaStream, Region>();
export function regionPixels(region: Region, width: number, height: number) {
  const x = Math.min(width - 1, Math.round(region.x * width));
  const y = Math.min(height - 1, Math.round(region.y * height));
  return {
    x,
    y,
    w: Math.max(1, Math.min(width - x, Math.round(region.w * width))),
    h: Math.max(1, Math.min(height - y, Math.round(region.h * height))),
  };
}
