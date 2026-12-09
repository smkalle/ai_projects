import { timingSafeEqual } from 'node:crypto';

/**
 * Shared-token check for the proxy.
 *
 * Unset token = open (loopback development). Set token = every transcribe
 * request must carry `Authorization: Bearer <token>` or `X-Proxy-Token`.
 * Comparison is constant-time; the token is never logged.
 */

export function extractToken(headers = {}) {
  const auth = headers.authorization;
  if (typeof auth === 'string') {
    const match = /^Bearer\s+(.+)$/i.exec(auth.trim());
    if (match) return match[1].trim();
  }
  const header = headers['x-proxy-token'];
  if (typeof header === 'string') return header.trim();
  return '';
}

export function tokenMatches(provided, expected) {
  if (!expected) return true;
  if (!provided) return false;

  const a = Buffer.from(provided, 'utf8');
  const b = Buffer.from(expected, 'utf8');
  if (a.length !== b.length) return false;
  return timingSafeEqual(a, b);
}
