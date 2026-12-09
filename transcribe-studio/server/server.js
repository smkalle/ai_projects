#!/usr/bin/env node
/**
 * Transcribe Studio proxy.
 *
 * A tiny zero-dependency bridge between the browser extension and Cohere's
 * Audio Transcriptions API. It exists so the API key never has to live in a
 * web page, and so oversized PCM WAV recordings can be split and stitched.
 *
 *   COHERE_API_KEY=... npm start
 *
 * Endpoints
 *   GET  /health
 *   POST /api/transcribe?model=&language=&transcript_mode=&timestamps=1
 *        body: raw audio bytes (Content-Type: audio/wav | audio/mpeg | ...)
 */
import { createServer } from 'node:http';
import { extractToken, tokenMatches } from './auth.js';
import { ApiError, LANGUAGES, MODELS, transcribe } from './cohere.js';

const PORT = Number(process.env.PORT || 8787);
const HOST = process.env.HOST || '127.0.0.1';
const MAX_BODY_BYTES = 96 * 1024 * 1024; // long WAVs are split server-side
const KEY = process.env.COHERE_API_KEY || process.env.TRIAL_KEY || '';
const TOKEN = process.env.PROXY_TOKEN || '';

const server = createServer(async (req, res) => {
  const cors = {
    'Access-Control-Allow-Origin': req.headers.origin || '*',
    'Access-Control-Allow-Methods': 'GET, POST, OPTIONS',
    'Access-Control-Allow-Headers': 'Content-Type, Authorization, X-Cohere-Key, X-Proxy-Token',
    'Access-Control-Max-Age': '86400',
    Vary: 'Origin',
  };

  if (req.method === 'OPTIONS') {
    res.writeHead(204, cors);
    res.end();
    return;
  }

  const url = new URL(req.url, `http://${req.headers.host || 'localhost'}`);

  try {
    if ((req.method === 'GET' || req.method === 'HEAD') && (url.pathname === '/' || url.pathname === '/index.html')) {
      return html(res, 200, landing({ keyConfigured: Boolean(KEY), authRequired: Boolean(TOKEN) }), cors);
    }

    if (url.pathname === '/favicon.ico') {
      res.writeHead(204, cors);
      res.end();
      return;
    }

    if (req.method === 'GET' && url.pathname === '/health') {
      return json(res, 200, {
        ok: true,
        service: 'transcribe-studio-proxy',
        keyConfigured: Boolean(KEY),
        authRequired: Boolean(TOKEN),
        authOk: !TOKEN || tokenMatches(extractToken(req.headers), TOKEN),
        models: MODELS,
        maxUploadMB: 25,
      }, cors);
    }

    if (req.method === 'POST' && url.pathname === '/api/transcribe') {
      const started = Date.now();

      if (!tokenMatches(extractToken(req.headers), TOKEN)) {
        throw new ApiError(
          401,
          'Proxy token required',
          'Set PROXY_TOKEN on the proxy and paste the same token in the extension settings.',
        );
      }

      const model = url.searchParams.get('model') || MODELS[0];
      const language = url.searchParams.get('language') || 'auto';
      const transcriptMode = url.searchParams.get('transcript_mode') || undefined;
      const timestamps = url.searchParams.get('timestamps') === '1';

      if (!LANGUAGES.includes(language)) {
        throw new ApiError(400, `Unsupported language "${language}"`, `Use "auto" or one of: ${LANGUAGES.slice(1).join(', ')}`);
      }
      if (transcriptMode && !['verbatim', 'clean'].includes(transcriptMode)) {
        throw new ApiError(400, `Unknown transcript_mode "${transcriptMode}"`, 'Use "verbatim" or "clean".');
      }

      const apiKey = KEY || String(req.headers['x-cohere-key'] || '').trim();

      const buffer = await readBody(req);
      if (!buffer.length) throw new ApiError(400, 'Empty request body', 'Send raw audio bytes as the POST body.');

      const result = await transcribe({
        buffer,
        filename: url.searchParams.get('filename') || 'audio.wav',
        mime: req.headers['content-type'] || 'application/octet-stream',
        model,
        language,
        transcriptMode,
        timestamps,
        apiKey,
      });

      console.log(
        `[transcribe] ${model} lang=${language} mode=${transcriptMode ?? 'verbatim'} ` +
        `bytes=${buffer.length} chunks=${result.chunks} ms=${Date.now() - started} words=${result.words?.length ?? 0}`,
      );

      return json(res, 200, { ...result, model, elapsedMs: Date.now() - started }, cors);
    }

    json(res, 404, { error: 'Not found', hint: 'GET /health or POST /api/transcribe' }, cors);
  } catch (err) {
    const status = err instanceof ApiError ? err.status : 500;
    if (status >= 500) console.error('[error]', err);
    json(res, status, {
      error: err.message || 'Internal error',
      hint: err.hint || '',
    }, cors);
  }
});

server.listen(PORT, HOST, () => {
  console.log(`Transcribe Studio proxy → http://${HOST}:${PORT}`);
  console.log(KEY ? 'Cohere key: loaded from environment' : 'Cohere key: not set (expecting X-Cohere-Key from the extension)');
  console.log(TOKEN ? 'Auth: shared token required' : 'Auth: open (no PROXY_TOKEN set)');
});

function readBody(req) {
  return new Promise((resolve, reject) => {
    const chunks = [];
    let size = 0;
    req.on('data', (chunk) => {
      size += chunk.length;
      if (size > MAX_BODY_BYTES) {
        reject(new ApiError(413, 'Request body too large', 'Split the audio into shorter files.'));
        req.destroy();
        return;
      }
      chunks.push(chunk);
    });
    req.on('end', () => resolve(Buffer.concat(chunks)));
    req.on('error', reject);
  });
}

function json(res, status, body, headers = {}) {
  const payload = JSON.stringify(body);
  res.writeHead(status, {
    ...headers,
    'Content-Type': 'application/json; charset=utf-8',
    'Content-Length': Buffer.byteLength(payload),
  });
  res.end(payload);
}

function html(res, status, body, headers = {}) {
  res.writeHead(status, {
    ...headers,
    'Content-Type': 'text/html; charset=utf-8',
    'Content-Length': Buffer.byteLength(body),
    'Cache-Control': 'no-store',
  });
  res.end(body);
}

function landing({ keyConfigured, authRequired }) {
  const pill = (ok, text) => `<span class="pill ${ok ? 'ok' : 'warn'}">${text}</span>`;

  return `<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>Transcribe Studio proxy</title>
<style>
  :root { color-scheme: dark; }
  body { margin: 0; min-height: 100vh; display: grid; place-items: center; padding: 24px;
         background: radial-gradient(700px 300px at 80% -10%, rgba(79,240,192,.14), transparent 60%), #0c1118;
         color: #e8eef6; font: 15px/1.55 ui-sans-serif, system-ui, -apple-system, "Segoe UI", Roboto, sans-serif; }
  .card { width: min(560px, 100%); background: #121a24; border: 1px solid #24313f; border-radius: 16px; padding: 26px 26px 22px; }
  h1 { margin: 0 0 4px; font-size: 19px; letter-spacing: .2px; }
  .sub { margin: 0 0 16px; color: #8fa3b8; font-size: 12.5px; }
  .pill { display: inline-block; font-size: 11px; padding: 2px 9px; border-radius: 999px; margin: 0 6px 6px 0; border: 1px solid #24313f; }
  .pill.ok { color: #4ff0c0; border-color: rgba(79,240,192,.35); background: rgba(79,240,192,.07); }
  .pill.warn { color: #ffc46b; border-color: rgba(255,196,107,.3); background: rgba(255,196,107,.07); }
  code { background: #0e151d; border: 1px solid #24313f; border-radius: 6px; padding: 1px 6px; font-size: 12.5px; }
  .row { display: flex; gap: 10px; padding: 7px 0; border-top: 1px solid #1c2733; font-size: 12.5px; }
  .row:first-of-type { border-top: 0; }
  .m { color: #4ff0c0; width: 46px; flex: none; font-variant: small-caps; }
  .note { margin: 16px 0 0; padding-top: 14px; border-top: 1px solid #1c2733; color: #8fa3b8; font-size: 12px; }
  a { color: #7fd8ff; }
</style>
</head>
<body>
  <main class="card">
    <h1>Transcribe Studio proxy</h1>
    <p class="sub">Cohere Transcribe 2 · local bridge for the browser extension</p>

    ${pill(true, 'online')}
    ${pill(keyConfigured, keyConfigured ? 'Cohere key on server' : 'Cohere key from extension')}
    ${pill(!authRequired, authRequired ? 'shared token required' : 'open (no token)')}

    <div class="row"><span class="m">GET</span><code>/health</code><span>status JSON</span></div>
    <div class="row"><span class="m">POST</span><code>/api/transcribe</code><span>raw audio body</span></div>

    <p class="note">
      This URL is an API, not a web app — open the extension popup to record or upload.
      Health check: <a href="/health">/health</a>.
      ${authRequired ? 'Requests need <code>Authorization: Bearer &lt;token&gt;</code>.' : ''}
    </p>
  </main>
</body>
</html>`;
}
