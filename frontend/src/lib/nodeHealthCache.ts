import { LruCache } from "@/lib/lruCache";

/** Maximum number of reports whose node-health payloads stay in memory. */
export const NODE_HEALTH_CACHE_MAX_ENTRIES = 20;

/**
 * Per-report node-health payloads for instant tab switching. Bounded so a long
 * session cannot grow without limit; cleared on report delete and re-analysis.
 */
export const nodeHealthCache = new LruCache<unknown>(NODE_HEALTH_CACHE_MAX_ENTRIES);

export function clearNodeHealthCache(reportId: string | null | undefined): void {
  if (reportId) nodeHealthCache.delete(reportId);
}
