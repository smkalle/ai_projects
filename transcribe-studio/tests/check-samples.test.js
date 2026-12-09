import test from 'node:test';
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { join } from 'node:path';

const ROOT = fileURLToPath(new URL('..', import.meta.url));
const CHECK = join(ROOT, 'scripts/check-samples.js');

test('the sample checker passes on the current manifest', () => {
  const res = spawnSync(process.execPath, [CHECK], { cwd: ROOT, encoding: 'utf8' });
  assert.equal(res.status, 0, res.stdout + res.stderr);
  assert.match(res.stdout, /OK  5 samples, 2 sources/);
});

test('the checker fails on a missing file', async () => {
  const bad = join(ROOT, 'tests/fixtures/bad-index.json');
  const res = spawnSync(process.execPath, [CHECK, '--index', bad, '--json'], { cwd: ROOT, encoding: 'utf8' });
  console.log('DEBUG: status=', res.status, 'stdout=', res.stdout, 'stderr=', res.stderr);
  assert.notEqual(res.status, 0, `exit code 0: ${res.stderr}`);
  const out = JSON.parse(res.stdout);
  assert.equal(out.ok, false);
  assert.match(out.errors.join(' '), /not found/);
});
