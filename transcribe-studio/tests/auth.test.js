import test from 'node:test';
import assert from 'node:assert/strict';
import { extractToken, tokenMatches } from '../server/auth.js';

test('no configured token means open access', () => {
  assert.equal(tokenMatches('', ''), true);
  assert.equal(tokenMatches('anything', ''), true);
});

test('a configured token rejects missing or wrong values', () => {
  assert.equal(tokenMatches('', 'secret-token'), false);
  assert.equal(tokenMatches('nope', 'secret-token'), false);
  assert.equal(tokenMatches('secret-token ', 'secret-token'), false, 'length must match exactly');
  assert.equal(tokenMatches('secret-token', 'secret-token'), true);
});

test('extractToken reads bearer auth and the fallback header', () => {
  assert.equal(extractToken({ authorization: 'Bearer abc123' }), 'abc123');
  assert.equal(extractToken({ authorization: 'bearer   abc123  ' }), 'abc123');
  assert.equal(extractToken({ 'x-proxy-token': 'xyz' }), 'xyz');
  assert.equal(extractToken({ authorization: 'Basic abc' }), '');
  assert.equal(extractToken({}), '');
});

test('bearer header wins over the fallback header', () => {
  assert.equal(extractToken({ authorization: 'Bearer one', 'x-proxy-token': 'two' }), 'one');
});
