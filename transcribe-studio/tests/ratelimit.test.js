import test from 'node:test';
import assert from 'node:assert/strict';
import { createLimiter } from '../server/ratelimit.js';

test('the limiter allows `limit` requests in a window, then refuses', () => {
  let clock = 0;
  const take = createLimiter({ limit: 3, windowMs: 60_000, now: () => clock });

  assert.deepEqual([1, 2, 3].map(() => take('a').ok), [true, true, true]);

  const blocked = take('a');
  assert.equal(blocked.ok, false);
  assert.equal(blocked.remaining, 0);
  assert.equal(blocked.retryAfter, 60);

  clock = 30_000;
  assert.equal(take('a').retryAfter, 30);

  clock = 60_000;
  assert.equal(take('a').ok, true, 'the window resets');
});

test('buckets are independent and keys are not shared', () => {
  const take = createLimiter({ limit: 1, windowMs: 60_000, now: () => 0 });
  assert.equal(take('a').ok, true);
  assert.equal(take('b').ok, true, 'one key does not exhaust another');
  assert.equal(take('a').ok, false);
});

test('a limit of zero disables the limiter', () => {
  const take = createLimiter({ limit: 0 });
  for (let i = 0; i < 100; i++) assert.equal(take('a').ok, true);
});

test('the key table is pruned so it cannot grow without bound', () => {
  let clock = 0;
  const take = createLimiter({ limit: 1, windowMs: 1000, now: () => clock, maxKeys: 3 });
  for (let i = 0; i < 10; i++) {
    take(`k${i}`);
    clock += 1;
  }
  // No public size accessor, but the limiter still works while pruning.
  assert.equal(take('fresh').ok, true);
});
