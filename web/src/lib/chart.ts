/** Where the middle of bar ``i`` of ``n`` equal bars is, so an axis label sits right under it. */
export const tickAt = (i: number, n: number): string => `${((i + 0.5) / n) * 100}%`;
