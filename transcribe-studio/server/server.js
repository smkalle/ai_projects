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
import { ApiError, LANGUAGES, MODELS, transcribe } from './cohere.js';

const PORT = Number(process.env.PORT || 8787);
const HOST = process.env.HOST || '127.0.0.1';
const MAX_BODY_BYTES = 96 * 1024 * 1024; // long WAVs are split server-side
const KEY = process.env.COHERE_API_KEY || process.env.TRIAL_KEY || '';

const server = createServer(async (req, res) => {
  const cors = {
    'Access-Control-Allow-Origin': req.headers.origin || '*',
    'Access-Control-Allow-Methods': 'GET, POST, OPTIONS',
    'Access-Control-Allow-Headers': 'Content-Type, X-Cohere-Key',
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
    if (req.method === 'GET' && url.pathname === '/health') {
      return json(res, 200, {
        ok: true,
        service: 'transcribe-studio-proxy',
        keyConfigured: Boolean(KEY),
        models: MODELS,
        maxUploadMB: 25,
      }, cors);
    }

    if (req.method === 'POST' && url.pathname === '/api/transcribe') {
      const started = Date.now();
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
