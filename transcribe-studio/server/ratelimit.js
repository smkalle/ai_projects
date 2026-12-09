/**
 * A fixed-window rate limiter, small enough to keep in memory.
 *
 * Single-user tools do not need a distributed limiter; they need a ceiling so a
 * runaway script cannot burn the Cohere quota in a minute.
 */

/**
 * @param {{ limit?: number, windowMs?: number, now?: () => number, maxKeys?: number }} options
 * @returns {(key: string) => { ok: boolean, remaining: number, retryAfter: number }}
 */
export function createLimiter({ limit = 60, windowMs = 60_000, now = Date.now, maxKeys = 1000 } = {}) {
  const buckets = new Map();

  return function take(key) {
    if (!limit || limit < 1) return { ok: true, remaining: Infinity, retryAfter: 0 };

    const t = now();
    const bucket = buckets.get(key);

    if (!bucket || t - bucket.start >= windowMs) {
      if (buckets.size >= maxKeys) prune(buckets, t, windowMs, maxKeys);
      buckets.set(key, { start: t, count: 1 });
      return { ok: true, remaining: limit - 1, retryAfter: 0 };
    }

    if (bucket.count >= limit) {
      return { ok: false, remaining: 0, retryAfter: Math.max(1, Math.ceil((windowMs - (t - bucket.start)) / 1000)) };
    }

    bucket.count += 1;
    return { ok: true, remaining: limit - bucket.count, retryAfter: 0 };
  };
}

function prune(buckets, t, windowMs, maxKeys) {
  for (const [key, bucket] of buckets) {
    if (t - bucket.start >= windowMs) buckets.delete(key);
  }
  // Still full of live keys: drop the oldest, so memory has a hard ceiling.
  while (buckets.size >= maxKeys) {
    buckets.delete(buckets.keys().next().value);
  }
}
