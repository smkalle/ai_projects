/**
 * Turn whatever went wrong into something a person can act on.
 *
 * Shared by the web form and the extension popup, so a network drop or a 429
 * reads the same in both places. Pure: no DOM, no globals — easy to test.
 */

/**
 * @param {Error & { status?: number, hint?: string, serverMessage?: string }} err
 * @returns {{ message: string, hint: string, retryable: boolean }}
 */
export function describeError(err) {
  const status = Number(err?.status) || 0;

  if (status >= 400) {
    switch (status) {
      case 401:
        return {
          message: err.message || 'The proxy wants a token.',
          hint: err.hint || 'Open Credentials, paste the proxy token, and try again. If the proxy sets none, leave it empty.',
          retryable: false,
        };
      case 413:
        return {
          message: 'That audio is larger than the proxy accepts.',
          hint: 'Use a WAV (the proxy splits it automatically) or compress to MP3/FLAC. The limit is 25 MB per upload.',
          retryable: false,
        };
      case 429:
        return {
          message: 'Too many requests right now.',
          hint: 'Wait a few seconds, then try again.',
          retryable: true,
        };
      case 400:
        return {
          message: err.message || 'The proxy rejected the request.',
          hint: err.hint || 'Check the model, language and audio format, then try again.',
          retryable: false,
        };
      default:
        return {
          message: err.message || `The proxy returned HTTP ${status}.`,
          hint: err.hint || 'Try again. If it keeps happening, check the proxy log and GET /health.',
          retryable: status >= 500,
        };
    }
  }

  if (err?.name === 'AbortError') {
    return { message: 'Request cancelled.', hint: 'The file is still loaded if you want to retry.', retryable: true };
  }

  return {
    message: 'Could not reach the proxy.',
    hint: 'Check that the proxy is running, and that this page was opened from the proxy itself (not as a local file).',
    retryable: true,
  };
}

/** True when retrying the same request could plausibly succeed. */
export function isRetryable(err) {
  return describeError(err).retryable;
}
