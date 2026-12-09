#!/usr/bin/env node
/**
 * One-command health gate for Transcribe Studio.
 *
 *   npm run verify            # tests + live checks against a throwaway proxy
 *   npm run verify -- --no-tests
 *
 * Boots the offline Cohere mock and a real proxy on free ports, then walks the
 * public surface the way a browser would: pages, headers, assets, samples,
 * auth, transcription, and log hygiene. Exits non-zero if any check fails, so
 * it can gate a deploy.
 */
import { spawn, spawnSync } from 'node:child_process';
import { createServer } from 'node:net';
import { readFile, stat } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';

const ROOT = fileURLToPath(new URL('..', import.meta.url));
const args = new Set(process.argv.slice(2));
const TOKEN = 'verify-token';
const SECRET = 'verify-secret-key-do-not-log';
const results = [];
let proxyLog = '';

const children = [];

try {
  if (!args.has('--no-tests')) {
    const tests = await step('unit tests (node --test)', () => {
      const run = spawnSync(process.execPath, ['--test', 'tests/'], { cwd: ROOT, encoding: 'utf8' });
      if (run.status !== 0) throw new Error(`exit ${run.status}\n${tail(run.stdout + run.stderr, 12)}`);
      const pass = /pass (\d+)/.exec(run.stdout)?.[1] ?? "?";
      return `${pass} passing`;
    });
    results.push(tests);
  }

  const mockPort = await freePort();
  const proxyPort = await freePort();
  const base = `http://127.0.0.1:${proxyPort}`;

  children.push(spawn(process.execPath, ['tests/mock-cohere.js'], {
    cwd: ROOT,
    env: { ...process.env, MOCK_PORT: String(mockPort) },
    stdio: ['ignore', 'ignore', 'ignore'],
  }));

  const proxy = spawn(process.execPath, ['server/server.js'], {
    cwd: ROOT,
    env: {
      ...process.env,
      PORT: String(proxyPort),
      HOST: '127.0.0.1',
      PROXY_TOKEN: TOKEN,
      COHERE_API_KEY: '',
      COHERE_TRANSCRIPTIONS_URL: `http://127.0.0.1:${mockPort}/v2/audio/transcriptions`,
      MAX_BODY_MB: '1',
      RATE_LIMIT: '1000',
    },
    stdio: ['ignore', 'pipe', 'pipe'],
  });
  children.push(proxy);
  proxy.stdout.on('data', (d) => { proxyLog += d; });
  proxy.stderr.on('data', (d) => { proxyLog += d; });

  await waitFor(`${base}/health`, 8000);

  const page = await get(`${base}/`);
  results.push(await step('GET / serves the form', () => {
    assert(page.status === 200, `status ${page.status}`);
    assert(/text\/html/.test(page.headers.get('content-type') ?? ''), 'content type');
    assert(/script-src 'self'/.test(page.headers.get('content-security-policy') ?? ''), 'CSP');
    assert(page.body.includes('id="form"'), 'form markup');
    assert(page.body.includes('href="/docs"'), 'docs link');
    assert(page.body.includes('class="skip" href="#main"'), 'skip link');
    assert(page.body.includes('id="cancel" hidden'), 'cancel affordance');
    assert(page.body.includes('id="retry" hidden'), 'retry affordance');
    assert(!/<script(?![^>]*\bsrc=)[^>]*>/.test(page.body), 'no inline script');
    return '200, CSP, skip link, docs, cancel/retry, security headers';
  }));

  const docs = await get(`${base}/docs`);
  results.push(await step('GET /docs serves the learner guide', () => {
    assert(docs.status === 200, `status ${docs.status}`);
    assert(/text\/html/.test(docs.headers.get('content-type') ?? ''), 'content type');
    assert(docs.body.includes('<h1'), 'has a heading');
    assert(docs.body.includes('/assets/docs.css'), 'own stylesheet');
    assert(docs.body.includes('id="troubleshooting"'), 'troubleshooting section');
    return `${(docs.body.length / 1024).toFixed(0)} KB`;
  }));

  results.push(await step('static assets have explicit types', async () => {
    const want = [
      ['/assets/uploader.css', 'text/css'],
      ['/assets/uploader.js', 'text/javascript'],
      ['/assets/subtitles.js', 'text/javascript'],
      ['/assets/errors.js', 'text/javascript'],
      ['/assets/subtitles.js', 'text/javascript'],
      ['/assets/docs.css', 'text/css'],
    ];
    for (const [path, type] of want) {
      const res = await get(`${base}${path}`);
      assert(res.status === 200, `${path} status ${res.status}`);
      assert((res.headers.get('content-type') ?? '').includes(type), `${path} type`);
      if (path.endsWith('uploader.js')) assert(res.body.includes("aria-busy"), 'busy state is scripted');
    }
    return `${want.length} assets`;
  }));

  results.push(await step('samples are present, small and attributable', async () => {
    const res = await get(`${base}/assets/samples/index.json`);
    assert(res.status === 200, `manifest status ${res.status}`);
    const index = JSON.parse(res.body);
    assert(Array.isArray(index.samples) && index.samples.length >= 5, 'five or more samples');
    assert(Array.isArray(index.sources) && index.sources.length >= 2, 'sources');
    const ids = new Set();
    for (const sample of index.samples) {
      assert(!ids.has(sample.id), `duplicate id ${sample.id}`);
      ids.add(sample.id);
      assert(sample.reference?.trim().length > 20, `${sample.id} reference`);
      const file = await stat(new URL(`../server/web/samples/${sample.file}`, import.meta.url));
      assert(file.size < 1024 * 1024, `${sample.id} is ${(file.size / 1024).toFixed(0)} KB`);
    }
    return `${index.samples.length} clips under 1 MB`;
  }));

  results.push(await step('GET /health describes the proxy', async () => {
    const res = await get(`${base}/health`);
    assert(res.status === 200, `status ${res.status}`);
    const body = await res.json();
    assert(body.ok === true, 'ok');
    assert(body.authRequired === true, 'authRequired');
    assert(body.models.length === 2, 'two models');
    assert(body.maxUploadMB === 25, 'upload cap');
    assert(body.samples?.ok === true, 'samples ok');
    assert(body.samples?.detail?.includes('samples'), 'samples detail');
    return 'ok, auth on, 2 models, samples ok';
  }));


  results.push(await step('wrong methods get a 405 with Allow', async () => {
    const page = await fetch(`${base}/`, { method: 'POST' });
    assert(page.status === 405, `POST / status ${page.status}`);
    assert(page.headers.get('allow') === 'GET, HEAD', `Allow: ${page.headers.get('allow')}`);
    const api = await fetch(`${base}/api/transcribe`, { method: 'DELETE' });
    assert(api.status === 405, `DELETE api status ${api.status}`);
    assert(/POST/.test(api.headers.get('allow') ?? ''), 'Allow header');
    return 'GET/HEAD on pages, POST on the API';
  }));

  results.push(await step('CORS is closed to unknown origins', async () => {
    const evil = await fetch(`${base}/health`, { headers: { Origin: 'https://evil.example' } });
    assert(evil.headers.get('access-control-allow-origin') === null, 'evil origin was allowed');
    const extension = await fetch(`${base}/health`, { headers: { Origin: 'chrome-extension://verify' } });
    assert(extension.headers.get('access-control-allow-origin') === 'chrome-extension://verify', 'extension origin');
    return 'extension yes, random site no';
  }));

  results.push(await step('oversized bodies get a 413, not a reset', async () => {
    const res = await fetch(`${base}/api/transcribe`, {
      method: 'POST',
      headers: { Authorization: `Bearer ${TOKEN}`, 'Content-Type': 'audio/wav' },
      body: Buffer.alloc(2 * 1024 * 1024, 1),
    });
    assert(res.status === 413, `status ${res.status}`);
    const body = await res.json();
    assert(/Split/.test(body.hint ?? ''), 'hint');
    return '413 with a hint';
  }));

  results.push(await step('POST /api/transcribe is closed without a token', async () => {
    const res = await post(`${base}/api/transcribe`, Buffer.from('not audio'));
    assert(res.status === 401, `status ${res.status}`);
    const body = await res.json();
    assert(/token/i.test(body.error), 'mentions the token');
    return '401 with a hint';
  }));

  results.push(await step('POST /api/transcribe returns words with a token', async () => {
    const audio = await readFile(new URL('../server/web/samples/tiny.mp3', import.meta.url));
    const res = await post(
      `${base}/api/transcribe?model=cohere-transcribe-2.0&language=auto&timestamps=1&filename=tiny.mp3`,
      audio,
      { 'Content-Type': 'audio/mpeg', Authorization: `Bearer ${TOKEN}`, 'X-Cohere-Key': SECRET },
    );
    assert(res.status === 200, `status ${res.status}`);
    const body = await res.json();
    assert(body.text?.trim().length > 0, 'text');
    assert(Array.isArray(body.words) && body.words.length > 0, 'words');
    assert(body.elapsedMs >= 0, 'elapsedMs');
    return `${body.words.length} words, ${body.language}`;
  }));

  results.push(await step('unknown routes return JSON with a hint', async () => {
    const res = await get(`${base}/nope`);
    assert(res.status === 404, `status ${res.status}`);
    const body = await res.json();
    assert(body.error && body.hint, 'error + hint');
    return '404 JSON';
  }));

  results.push(await step('request keys never reach the log', () => {
    assert(!proxyLog.includes(SECRET), 'secret found in proxy output');
    return 'no key material in stdout/stderr';
  }));

  results.push(await step('the form stays within a sane weight budget', async () => {
    const files = ['server/web/index.html', 'server/web/uploader.css', 'server/web/uploader.js', 'server/web/docs.html', 'server/web/docs.css'];
    let total = 0;
    for (const file of files) total += (await stat(new URL(`../${file}`, import.meta.url))).size;
    assert(total < 220 * 1024, `${(total / 1024).toFixed(0)} KB`);
    return `${(total / 1024).toFixed(0)} KB of HTML/CSS/JS`;
  }));
} catch (err) {
  results.push({ ok: false, name: 'verify harness', detail: err.stack || err.message, ms: 0 });
} finally {
  for (const child of children) child.kill('SIGTERM');
}

const failed = results.filter((r) => !r.ok);
for (const r of results) {
  const mark = r.ok ? 'PASS' : 'FAIL';
  console.log(`${mark}  ${r.name}${r.detail ? ` — ${r.detail}` : ''}`);
}
console.log(`\n${results.length - failed.length}/${results.length} checks passed`);
process.exit(failed.length ? 1 : 0);

/* ------------------------------------------------------------------ */

async function step(name, fn) {
  const started = Date.now();
  try {
    const detail = await fn();
    return { ok: true, name, detail, ms: Date.now() - started };
  } catch (err) {
    return { ok: false, name, detail: err.message, ms: Date.now() - started };
  }
}

function assert(condition, message) {
  if (!condition) throw new Error(message);
}

async function get(url) {
  const res = await fetch(url);
  const body = await res.text();
  return { status: res.status, headers: res.headers, body, json: async () => JSON.parse(body) };
}

async function post(url, body, headers = {}) {
  const res = await fetch(url, { method: 'POST', headers, body });
  const text = await res.text();
  return { status: res.status, headers: res.headers, body: text, json: async () => JSON.parse(text) };
}

function freePort() {
  return new Promise((resolve, reject) => {
    const srv = createServer();
    srv.unref();
    srv.on('error', reject);
    srv.listen(0, '127.0.0.1', () => {
      const { port } = srv.address();
      srv.close(() => resolve(port));
    });
  });
}

async function waitFor(url, ms) {
  const deadline = Date.now() + ms;
  while (Date.now() < deadline) {
    try {
      const res = await fetch(url, { signal: AbortSignal.timeout(500) });
      if (res.ok) return;
    } catch {
      // not up yet
    }
    await new Promise((r) => setTimeout(r, 120));
  }
  throw new Error(`timed out waiting for ${url}`);
}

function tail(text, lines) {
  return String(text).trim().split('\n').slice(-lines).join('\n');
}
