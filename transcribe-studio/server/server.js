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
 *   GET  /                 upload form (key accepted via ?key= or #key=)
 *   GET  /health
 *   POST /api/transcribe?model=&language=&transcript_mode=&timestamps=1
 *        body: raw audio bytes (Content-Type: audio/wav | audio/mpeg | ...)
 */
import { createServer } from 'node:http';
import { createHash } from 'node:crypto';
import { readFile, stat } from 'node:fs/promises';
import { extractToken, tokenMatches } from './auth.js';
import { ApiError, LANGUAGES, MODELS, transcribe } from './cohere.js';
import { createLimiter } from './ratelimit.js';

const PORT = Number(process.env.PORT || 8787);
const HOST = process.env.HOST || '127.0.0.1';
const MAX_BODY_BYTES = Math.max(1, Number(process.env.MAX_BODY_MB || 96)) * 1024 * 1024; // long WAVs are split server-side
const RATE_LIMIT = Number(process.env.RATE_LIMIT ?? 60);
const RATE_WINDOW_MS = Number(process.env.RATE_WINDOW_MS || 60_000);
const REQUEST_TIMEOUT_MS = Number(process.env.REQUEST_TIMEOUT_MS || 120_000);
const KEY = process.env.COHERE_API_KEY || process.env.TRIAL_KEY || '';
const TOKEN = process.env.PROXY_TOKEN || '';
const EXTRA_ORIGINS = (process.env.ALLOWED_ORIGINS || '').split(',').map((s) => s.trim()).filter(Boolean);
const takeToken = createLimiter({ limit: RATE_LIMIT, windowMs: RATE_WINDOW_MS });

/** Static files served next to the upload form. */
const ASSETS = {
  '/assets/uploader.css': ['./web/uploader.css', 'text/css; charset=utf-8'],
  '/assets/uploader.js': ['./web/uploader.js', 'text/javascript; charset=utf-8'],
  '/assets/subtitles.js': ['../extension/lib/subtitles.js', 'text/javascript; charset=utf-8'],
  '/assets/errors.js': ['../extension/lib/errors.js', 'text/javascript; charset=utf-8'],
  '/assets/docs.css': ['./web/docs.css', 'text/css; charset=utf-8'],
};

/** Bundled CC0 test clips (see web/samples/ATTRIBUTION.md). */
const SAMPLES_DIR = new URL('./web/samples/', import.meta.url);

let samplesHealth = { ok: true, checkedAt: 0, detail: '' };

async function refreshSamplesHealth() {
  try {
    const index = JSON.parse(await readFile(new URL('./web/samples/index.json', import.meta.url)));
    const dir = new URL('./web/samples/', import.meta.url);
    for (const sample of index.samples ?? []) {
      const st = await stat(new URL(sample.file, dir));
      if (st.size >= 1024 * 1024) throw new Error(`${sample.file} >= 1 MB`);
      if (!sample.reference?.trim().length) throw new Error(`${sample.id} empty reference`);
    }
    samplesHealth = { ok: true, checkedAt: Date.now(), detail: `${index.samples?.length ?? 0} samples` };
  } catch (err) {
    samplesHealth = { ok: false, checkedAt: Date.now(), detail: err.message };
  }
}

refreshSamplesHealth();
setInterval(refreshSamplesHealth, 5 * 60 * 1000);

const server = createServer(async (req, res) => {
  res.setHeader('X-Content-Type-Options', 'nosniff');
  res.setHeader('Referrer-Policy', 'no-referrer');
  res.setHeader('X-Frame-Options', 'DENY');

  const cors = corsFor(req);

  if (req.method === 'OPTIONS') {
    res.writeHead(204, cors);
    res.end();
    return;
  }

  const url = new URL(req.url, `http://${req.headers.host || 'localhost'}`);
  const readOnly = req.method === 'GET' || req.method === 'HEAD';
  const knownPath =
    url.pathname === '/' || url.pathname === '/index.html' || url.pathname === '/docs' ||
    url.pathname === '/docs.html' || url.pathname === '/health' || url.pathname === '/favicon.ico' ||
    url.pathname.startsWith('/assets/');
  const allowed = url.pathname === '/health' ? 'GET' : 'GET, HEAD';

  try {
    if (!readOnly && knownPath) {
      return methodNotAllowed(res, allowed, cors);
    }

    if (req.method !== 'POST' && url.pathname === '/api/transcribe') {
      return methodNotAllowed(res, 'POST, OPTIONS', cors);
    }
    if ((req.method === 'GET' || req.method === 'HEAD') && (url.pathname === '/' || url.pathname === '/index.html')) {
      const page = await readFile(new URL('./web/index.html', import.meta.url));
      return html(res, 200, page, {
        ...cors,
        'Referrer-Policy': 'no-referrer',
        'Content-Security-Policy':
          "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; media-src 'self' blob:; connect-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'",
      });
    }

    if ((req.method === 'GET' || req.method === 'HEAD') && (url.pathname === '/docs' || url.pathname === '/docs.html')) {
      const page = await readFile(new URL('./web/docs.html', import.meta.url));
      return html(res, 200, page, {
        ...cors,
        'Referrer-Policy': 'no-referrer',
        'Content-Security-Policy':
          "default-src 'none'; style-src 'self'; img-src 'self' data:; base-uri 'none'; frame-ancestors 'none'",
      });
    }

    const asset = ASSETS[url.pathname];
    if ((req.method === 'GET' || req.method === 'HEAD') && asset) {
      const body = await readFile(new URL(asset[0], import.meta.url));
      return send(res, 200, asset[1], body, { ...cors, 'Cache-Control': 'no-cache' });
    }

    if ((req.method === 'GET' || req.method === 'HEAD') && url.pathname.startsWith('/assets/samples/')) {
      const name = url.pathname.slice('/assets/samples/'.length);
      // Flat directory, no traversal: index.json plus <id>.mp3.
      if (!/^[a-z0-9]+(?:-[a-z0-9]+)*\.(?:mp3|json)$/.test(name)) {
        throw new ApiError(404, 'Sample not found', 'GET /assets/samples/index.json lists the bundled test clips.');
      }

      let body;
      try {
        body = await readFile(new URL(name, SAMPLES_DIR));
      } catch {
        throw new ApiError(404, 'Sample not found', 'GET /assets/samples/index.json lists the bundled test clips.');
      }

      const type = name.endsWith('.json') ? 'application/json; charset=utf-8' : 'audio/mpeg';
      // The manifest changes when samples are added or edited; the audio does not.
      const cache = name.endsWith('.json') ? 'no-cache' : 'public, max-age=86400';
      return send(res, 200, type, body, { ...cors, 'Cache-Control': cache });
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
        maxBodyMB: Math.round(MAX_BODY_BYTES / 1024 / 1024),
        rateLimitPerMinute: RATE_LIMIT,
        samples: samplesHealth,
      }, cors);
    }

    if (req.method === 'POST' && url.pathname === '/api/transcribe') {
      const started = Date.now();

      const gate = takeToken(clientKey(req));
      if (!gate.ok) {
        throw new ApiError(
          429,
          'Rate limit exceeded',
          `Wait ${gate.retryAfter}s before sending more audio.`,
          { 'Retry-After': String(gate.retryAfter) },
        );
      }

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

      return json(res, 200, { ...result, model, elapsedMs: Date.now() - started }, {
        ...cors,
        'RateLimit-Remaining': String(gate.remaining),
      });
    }

    json(res, 404, { error: 'Not found', hint: 'GET / for the upload form, GET /health for status, POST /api/transcribe for audio.' }, cors);
  } catch (err) {
    const status = err instanceof ApiError ? err.status : 500;
    if (status >= 500) console.error('[error]', err);
    const headers = { ...cors, ...(err.headers || {}) };
    if (status === 413) {
      headers.Connection = 'close';
      // Stop the sender from uploading the rest of a file we will not read.
      res.on('finish', () => req.destroy());
    }
    json(res, status, {
      error: err.message || 'Internal error',
      hint: err.hint || '',
    }, headers);
  }
});

server.requestTimeout = REQUEST_TIMEOUT_MS;
server.headersTimeout = 30_000;
server.keepAliveTimeout = 5_000;

server.listen(PORT, HOST, () => {
  console.log(`Transcribe Studio proxy → http://${HOST}:${PORT}`);
  console.log(KEY ? 'Cohere key: loaded from environment' : 'Cohere key: not set (expecting X-Cohere-Key from the extension)');
  console.log(TOKEN ? 'Auth: shared token required' : 'Auth: open (no PROXY_TOKEN set)');
  console.log(RATE_LIMIT ? `Rate limit: ${RATE_LIMIT} requests / ${RATE_WINDOW_MS / 1000}s` : 'Rate limit: off');
});

function readBody(req) {
  return new Promise((resolve, reject) => {
    const chunks = [];
    let size = 0;
    req.on('data', (chunk) => {
      size += chunk.length;
      if (size > MAX_BODY_BYTES) {
        req.pause();
        reject(new ApiError(413, 'Request body too large', 'Split the audio into shorter files.'));
        return;
      }
      chunks.push(chunk);
    });
    req.on('end', () => resolve(Buffer.concat(chunks)));
    req.on('error', reject);
  });
}

function methodNotAllowed(res, allow, headers = {}) {
  const payload = JSON.stringify({ error: 'Method not allowed', hint: `Use ${allow} on this path.` });
  res.writeHead(405, {
    ...headers,
    Allow: allow,
    'Content-Type': 'application/json; charset=utf-8',
    'Content-Length': Buffer.byteLength(payload),
  });
  res.end(payload);
}

/**
 * CORS is for the extension and for explicitly allowed origins. A random
 * website must not be able to spend the proxy's Cohere key from a visitor's
 * browser, so unknown origins get no `Access-Control-Allow-Origin` at all.
 */
function corsFor(req) {
  const origin = req.headers.origin || '';
  const host = req.headers.host || '';
  const allowed =
    !origin ||
    origin.startsWith('chrome-extension://') ||
    origin === `http://${host}` ||
    origin === `https://${host}` ||
    EXTRA_ORIGINS.includes(origin);

  if (!allowed) return { Vary: 'Origin' };

  return {
    'Access-Control-Allow-Origin': origin || '*',
    'Access-Control-Allow-Methods': 'GET, POST, OPTIONS',
    'Access-Control-Allow-Headers': 'Content-Type, Authorization, X-Cohere-Key, X-Proxy-Token',
    'Access-Control-Max-Age': '86400',
    Vary: 'Origin',
  };
}

/** Bucket per token (hashed, so the secret is not held as a map key) or per IP. */
function clientKey(req) {
  const token = extractToken(req.headers);
  if (token) return `t:${createHash('sha256').update(token).digest('hex').slice(0, 16)}`;
  return `ip:${req.socket.remoteAddress || 'unknown'}`;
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

function send(res, status, type, body, headers = {}) {
  res.writeHead(status, {
    ...headers,
    'Content-Type': type,
    'Content-Length': body.length,
  });
  res.end(body);
}
