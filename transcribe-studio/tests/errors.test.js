import test from 'node:test';
import assert from 'node:assert/strict';
import { describeError, isRetryable } from '../extension/lib/errors.js';

test('a rejected token is not retryable and points at credentials', () => {
  const info = describeError(Object.assign(new Error('Proxy token required'), { status: 401 }));
  assert.match(info.message, /token/i);
  assert.match(info.hint, /Credentials/);
  assert.equal(info.retryable, false);
});

test('an oversized upload explains the WAV escape hatch', () => {
  const info = describeError(Object.assign(new Error('Request body too large'), { status: 413 }));
  assert.match(info.message, /larger/);
  assert.match(info.hint, /WAV/);
  assert.equal(info.retryable, false);
});

test('a 429 says to wait and is retryable', () => {
  const info = describeError(Object.assign(new Error('Rate limit'), { status: 429 }));
  assert.match(info.hint, /Wait/);
  assert.equal(isRetryable({ status: 429 }), true);
});

test('server-side errors keep their message and are retryable', () => {
  const info = describeError(Object.assign(new Error('Cohere rejected the key'), { status: 500 }));
  assert.equal(info.message, 'Cohere rejected the key');
  assert.equal(info.retryable, true);
});

test('a 400 keeps the proxy hint instead of inventing one', () => {
  const err = Object.assign(new Error('Unsupported language "xx"'), { status: 400, hint: 'Use "auto" or one of: en, ja' });
  const info = describeError(err);
  assert.equal(info.message, 'Unsupported language "xx"');
  assert.equal(info.hint, 'Use "auto" or one of: en, ja');
  assert.equal(info.retryable, false);
});

test('a dropped connection blames the proxy, not the user', () => {
  const info = describeError(new TypeError('Failed to fetch'));
  assert.match(info.message, /reach the proxy/);
  assert.match(info.hint, /running/);
  assert.equal(info.retryable, true);
});

test('an abort is described as a cancellation', () => {
  const err = new Error('aborted');
  err.name = 'AbortError';
  const info = describeError(err);
  assert.match(info.message, /cancelled/i);
  assert.equal(info.retryable, true);
});
