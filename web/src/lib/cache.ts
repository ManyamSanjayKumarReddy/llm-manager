// vLLM's prefix cache, as the pages show it.
//
// Cache reads: prompt tokens vLLM found in its prefix cache instead of computing them.
// Cache writes: the rest of those prompts, which it computed and kept for next time.
// Only requests that said how much was cached count (their model's container needs
// --enable-prompt-tokens-details); the others are left out rather than counted as misses.

import { compact, exact } from "./format";

export const NOT_REPORTED =
  "vLLM did not report its cache use: start the container with --enable-prompt-tokens-details";

// Missing figures (an older backend) read as "not reported".
type Count = number | null | undefined;

/** Share of the prompt tokens read from the cache, such as "34%"; "–" when nothing was reported. */
export function cacheShare(cached: Count, checked: Count): string {
  return checked ? `${Math.round(((cached ?? 0) / checked) * 100)}%` : "–";
}

/** A tooltip with the reads and writes behind a share. */
export function cacheTitle(cached: Count, checked: Count): string {
  if (!checked) return NOT_REPORTED;
  const read = cached ?? 0;
  return `${exact(read)} prompt tokens read from the cache, ${exact(checked - read)} computed and written to it`;
}

/** "1.2M read · 3.4M written", short. */
export function cacheSplit(cached: Count, checked: Count): string | undefined {
  if (!checked) return undefined;
  const read = cached ?? 0;
  return `${compact(read)} read · ${compact(checked - read)} written`;
}
