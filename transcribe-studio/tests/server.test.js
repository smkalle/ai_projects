import test from 'node:test';
import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { createServer } from 'node:net';
import { fileURLToPath } from 'node:url';

const ROOT = fileURLToPath(new URL('..', import.meta.url));
const TOKEN = 'test-token';

let proxy;
let mock;
let base;
let mockUrl;
let logs = '';

test.before(async () => {
  const mockPort = await freePort();
  const proxyPort = await freePort();

  mockUrl = `http://127.0.0.1:${mockPort}/v2/audio/transcriptions`;

  mock = spawn(process.execPath, ['tests/mock-cohere.js'], {
    cwd: ROOT,
    env: { ...process.env, MOCK_PORT: String(mockPort) },
    stdio: ['ignore', 'pipe', 'pipe'],
  });

  proxy = spawn(process.execPath, ['server/server.js'], {
    cwd: ROOT,
    env: {
      ...process.env,
      PORT: String(proxyPort),
      HOST: '127.0.0.1',
      PROXY_TOKEN: TOKEN,
      COHERE_API_KEY: '',
      COHERE_TRANSCRIPTIONS_URL: mockUrl,
      MAX_BODY_MB: '1',
      RATE_LIMIT: '1000',
    },
    stdio: ['ignore', 'pipe', 'pipe'],
  });
  proxy.stdout.on('data', (d) => { logs += d; });
  proxy.stderr.on('data', (d) => { logs += d; });

  base = `http://127.0.0.1:${proxyPort}`;
  await waitFor(() => logs.includes('Transcribe Studio proxy'), 'proxy did not start');
});

test.after(() => {
  proxy?.kill();
  mock?.kill();
});

test('GET / serves the upload form with a locked-down CSP', async () => {
  const res = await fetch(`${base}/`);
  const body = await res.text();

  assert.equal(res.status, 200);
  assert.match(res.headers.get('content-type'), /text\/html/);
  assert.equal(res.headers.get('cache-control'), 'no-store');
  assert.equal(res.headers.get('referrer-policy'), 'no-referrer');
  assert.match(res.headers.get('content-security-policy'), /default-src 'none'/);
  assert.match(res.headers.get('content-security-policy'), /connect-src 'self'/);
  assert.match(body, /<form id="form"/);
  assert.match(body, /id="key"[^>]*type="password"/);
  assert.match(body, /src="\/assets\/uploader\.js"/);
});

test('the uploader assets are served from the same origin', async () => {
  const css = await fetch(`${base}/assets/uploader.css`);
  assert.equal(css.status, 200);
  assert.match(css.headers.get('content-type'), /text\/css/);
  assert.match(await css.text(), /\.drop\s*\{/);

  const js = await fetch(`${base}/assets/uploader.js`);
  assert.equal(js.status, 200);
  assert.match(js.headers.get('content-type'), /javascript/);
  const source = await js.text();
  assert.match(source, /X-Cohere-Key/);
  assert.match(source, /location\.hash/);

  const subtitles = await fetch(`${base}/assets/subtitles.js`);
  assert.equal(subtitles.status, 200);
  assert.match(await subtitles.text(), /export function toSrt/);
});

test('unknown paths get a JSON 404 that points at the form', async () => {
  const res = await fetch(`${base}/nope`);
  assert.equal(res.status, 404);
  const body = await res.json();
  assert.match(body.hint, /GET \//);
});

test('the bundled samples are listed with their licence and transcripts', async () => {
  const res = await fetch(`${base}/assets/samples/index.json`);
  const body = await res.json();

  assert.equal(res.status, 200);
  assert.match(res.headers.get('content-type'), /application\/json/);
  assert.ok(body.sources.length >= 2);
  for (const source of body.sources) {
    assert.match(source.license, /CC0/);
    assert.match(source.source, /^https:\/\/www\.kaggle\.com\/datasets\//);
  }
  assert.ok(body.samples.length >= 3);
  assert.ok(body.samples.some((s) => s.language === 'ja'), 'one Japanese sample');
  assert.ok(body.samples.some((s) => s.language === 'en'), 'one English sample');

  for (const sample of body.samples) {
    assert.match(sample.file, /^[a-z0-9-]+\.mp3$/);
    assert.ok(sample.reference?.length > 10, `${sample.id} needs a reference transcript`);
    assert.ok(sample.seconds > 0);
  }
});

test('sample audio is served as MP3 and nothing else is', async () => {
  const index = await (await fetch(`${base}/assets/samples/index.json`)).json();
  const first = index.samples[0];

  const mp3 = await fetch(`${base}/assets/samples/${first.file}`);
  assert.equal(mp3.status, 200);
  assert.equal(mp3.headers.get('content-type'), 'audio/mpeg');
  assert.ok((await mp3.arrayBuffer()).byteLength > 1000);
  assert.match(mp3.headers.get('cache-control'), /max-age/);

  for (const path of ['/assets/samples/nope.mp3', '/assets/samples/..%2F..%2Fserver.js', '/assets/samples/index.txt']) {
    const res = await fetch(`${base}${path}`);
    assert.equal(res.status, 404, `${path} must not be served`);
  }
});

test('GET /docs serves the learner guide with references', async () => {
  const res = await fetch(`${base}/docs`);
  const body = await res.text();

  assert.equal(res.status, 200);
  assert.match(res.headers.get('content-type'), /text\/html/);
  assert.match(res.headers.get('content-security-policy'), /style-src 'self'/);
  assert.match(body, /docs for learners/i);
  assert.match(body, /Word error rate/i);
  assert.match(body, /docs\.cohere\.com\/docs\/transcribe/);
  assert.match(body, /arxiv\.org\/abs\/2212\.04356/);
  assert.match(body, /id="glossary"/);
  assert.match(body, /id="troubleshooting"/);
  assert.match(body, /Proxy token required/);
  assert.match(body, /Rate limit exceeded/);
  assert.match(body, /Could not reach Cohere/);

  const css = await fetch(`${base}/assets/docs.css`);
  assert.equal(css.status, 200);
  assert.match(css.headers.get('content-type'), /text\/css/);
});

test('the form links to the docs from the header and the footer', async () => {
  const body = await (await fetch(`${base}/`)).text();
  assert.match(body, /class="help" href="\/docs"/);
  assert.match(body, /docs for learners/);
  assert.match(body, /id="sampleList"/);
});

test('POST /api/transcribe still requires the proxy token', async () => {
  const res = await fetch(`${base}/api/transcribe`, { method: 'POST', body: 'x' });
  assert.equal(res.status, 401);
  assert.match((await res.json()).error, /token/i);
});

test('a key from the page header reaches Cohere and returns a transcript', async () => {
  const res = await fetch(`${base}/api/transcribe?model=cohere-transcribe-2.0&language=en&timestamps=1&filename=clip.wav`, {
    method: 'POST',
    headers: {
      Authorization: `Bearer ${TOKEN}`,
      'X-Cohere-Key': 'key-from-the-url',
      'Content-Type': 'audio/wav',
    },
    body: Buffer.alloc(2048),
  });
  const body = await res.json();

  assert.equal(res.status, 200, JSON.stringify(body));
  assert.match(body.text, /I speak only one language/);
  assert.ok(body.words.length > 0);
  assert.equal(body.model, 'cohere-transcribe-2.0');

  // The key must never be echoed back, and never written to the proxy's log.
  assert.doesNotMatch(JSON.stringify(body), /key-from-the-url/);
  assert.doesNotMatch(logs, /key-from-the-url/);
});


test('every response carries basic security headers and wrong methods are 405', async () => {
  const page = await fetch(`${base}/`);
  assert.equal(page.headers.get('x-content-type-options'), 'nosniff');
  assert.equal(page.headers.get('x-frame-options'), 'DENY');
  assert.match(page.headers.get('content-security-policy'), /frame-ancestors 'none'/);

  const post = await fetch(`${base}/`, { method: 'POST' });
  assert.equal(post.status, 405);
  assert.equal(post.headers.get('allow'), 'GET, HEAD');
  assert.match((await post.json()).hint, /GET/);

  const del = await fetch(`${base}/api/transcribe`, { method: 'DELETE' });
  assert.equal(del.status, 405);
  assert.match(del.headers.get('allow'), /POST/);

  const health = await fetch(`${base}/health`, { method: 'POST' });
  assert.equal(health.status, 405);
});

test('CORS answers the extension and same-origin, not random websites', async () => {
  const evil = await fetch(`${base}/health`, { headers: { Origin: 'https://evil.example' } });
  assert.equal(evil.headers.get('access-control-allow-origin'), null);

  const extension = await fetch(`${base}/health`, { headers: { Origin: 'chrome-extension://abcdefghijkl' } });
  assert.equal(extension.headers.get('access-control-allow-origin'), 'chrome-extension://abcdefghijkl');

  const preflight = await fetch(`${base}/api/transcribe`, {
    method: 'OPTIONS',
    headers: { Origin: 'https://evil.example', 'Access-Control-Request-Method': 'POST' },
  });
  assert.equal(preflight.status, 204);
  assert.equal(preflight.headers.get('access-control-allow-origin'), null);
});

test('an oversized body gets a 413 with a hint, not a dropped socket', async () => {
  const res = await fetch(`${base}/api/transcribe`, {
    method: 'POST',
    headers: { Authorization: `Bearer ${TOKEN}`, 'Content-Type': 'audio/wav' },
    body: Buffer.alloc(2 * 1024 * 1024, 1),
  });

  assert.equal(res.status, 413);
  const body = await res.json();
  assert.match(body.error, /too large/i);
  assert.match(body.hint, /Split/);
});

test('the rate limiter refuses with 429 and a Retry-After', async () => {
  const port = await freePort();
  const limited = spawn(process.execPath, ['server/server.js'], {
    cwd: ROOT,
    env: {
      ...process.env,
      PORT: String(port),
      HOST: '127.0.0.1',
      PROXY_TOKEN: TOKEN,
      COHERE_API_KEY: '',
      COHERE_TRANSCRIPTIONS_URL: mockUrl,
      RATE_LIMIT: '1',
      RATE_WINDOW_MS: '60000',
    },
    stdio: 'ignore',
  });

  try {
    const url = `http://127.0.0.1:${port}/health`;
    for (let i = 0; i < 60; i++) {
      try {
        if ((await fetch(url)).ok) break;
      } catch {
        // not up yet
      }
      await new Promise((r) => setTimeout(r, 50));
    }

    const send = () => fetch(`http://127.0.0.1:${port}/api/transcribe`, {
      method: 'POST',
      headers: { Authorization: `Bearer ${TOKEN}`, 'X-Cohere-Key': 'test-key', 'Content-Type': 'audio/wav' },
      body: Buffer.alloc(2048),
    });

    assert.equal((await send()).status, 200);
    const blocked = await send();
    assert.equal(blocked.status, 429);
    assert.match(blocked.headers.get('retry-after'), /^\d+$/);
    assert.match((await blocked.json()).hint, /Wait/);
  } finally {
    limited.kill();
  }
});

function freePort() {
  return new Promise((resolve, reject) => {
    const srv = createServer();
    srv.on('error', reject);
    srv.listen(0, '127.0.0.1', () => {
      const { port } = srv.address();
      srv.close(() => resolve(port));
    });
  });
}

function waitFor(predicate, message, timeoutMs = 5000) {
  return new Promise((resolve, reject) => {
    const started = Date.now();
    const tick = () => {
      if (predicate()) return resolve();
      if (Date.now() - started > timeoutMs) return reject(new Error(message));
      setTimeout(tick, 50);
    };
    tick();
  });
}
