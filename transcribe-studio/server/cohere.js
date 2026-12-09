import { isWav, splitWav } from './wav.js';

export const COHERE_TRANSCRIPTIONS_URL = 'https://api.cohere.com/v2/audio/transcriptions';

/** Overridable so tests and a local mock can stand in for the API. */
function endpoint() {
  return process.env.COHERE_TRANSCRIPTIONS_URL || COHERE_TRANSCRIPTIONS_URL;
}
export const MAX_UPLOAD_BYTES = 25 * 1024 * 1024;
export const CHUNK_SECONDS = 600;
export const MODELS = ['cohere-transcribe-2.0', 'cohere-transcribe-2.0-nano'];
export const LANGUAGES = [
  'auto', 'en', 'ar', 'fr', 'de', 'it', 'es', 'pt', 'el', 'nl',
  'pl', 'zh', 'ja', 'ko', 'vi',
];

export class ApiError extends Error {
  constructor(status, message, hint = '', headers = {}) {
    super(message);
    this.status = status;
    this.hint = hint;
    this.headers = headers;
  }
}

/**
 * Transcribe one audio buffer, splitting oversized PCM WAVs into chunks and
 * stitching the pieces back together with corrected timestamps.
 *
 * @param {object} opts
 * @param {Buffer} opts.buffer
 * @param {string} [opts.filename]
 * @param {string} [opts.mime]
 * @param {string} opts.model
 * @param {string} opts.language       ISO-639-1 code or "auto"
 * @param {'verbatim'|'clean'} [opts.transcriptMode]
 * @param {boolean} [opts.timestamps]
 * @param {number} [opts.temperature]
 * @param {string} opts.apiKey
 * @returns {Promise<{text:string, words?:Array, duration?:number, language:string, chunks:number}>}
 */
export async function transcribe(opts) {
  const {
    buffer, filename = 'audio.wav', mime = 'audio/wav', model,
    language = 'auto', transcriptMode, timestamps = false,
    temperature, apiKey,
  } = opts;

  if (!apiKey) throw new ApiError(400, 'Missing Cohere API key', 'Set COHERE_API_KEY on the proxy, or paste a key in the extension settings.');
  if (!MODELS.includes(model)) throw new ApiError(400, `Unknown model "${model}"`, `Use one of: ${MODELS.join(', ')}`);

  const tooBig = buffer.length > MAX_UPLOAD_BYTES;
  if (tooBig && !isWav(buffer)) {
    throw new ApiError(
      413,
      `File is ${mb(buffer.length)} MB; the limit is 25 MB`,
      'Convert to FLAC or MP3, or upload a PCM WAV so it can be split automatically.',
    );
  }

  if (tooBig) {
    const chunks = splitWav(buffer, CHUNK_SECONDS);
    const results = [];
    for (const chunk of chunks) {
      results.push({
        offset: chunk.offset,
        data: await callCohere({
          buffer: chunk.buffer,
          filename: `${baseName(filename)}-part${results.length + 1}.wav`,
          mime: 'audio/wav',
          model, language, transcriptMode, timestamps, temperature, apiKey,
        }),
      });
    }
    return mergeChunks(results, { model, language });
  }

  const data = await callCohere({
    buffer, filename, mime, model, language, transcriptMode, timestamps, temperature, apiKey,
  });
  return { ...data, chunks: 1 };
}

async function callCohere({ buffer, filename, mime, model, language, transcriptMode, timestamps, temperature, apiKey }) {
  const form = new FormData();
  form.append('model', model);
  form.append('language', language);
  if (transcriptMode) form.append('transcript_mode', transcriptMode);
  if (temperature !== undefined && temperature !== null) form.append('temperature', String(temperature));
  if (timestamps) {
    form.append('response_format', 'verbose_json');
    form.append('timestamp_granularities[]', 'word');
  }
  form.append('file', new Blob([buffer], { type: mime }), filename);

  let res;
  try {
    res = await fetch(endpoint(), {
      method: 'POST',
      headers: { Authorization: `Bearer ${apiKey}` },
      body: form,
    });
  } catch (err) {
    throw new ApiError(502, `Could not reach Cohere: ${err.message}`, 'Check the proxy machine\'s network access.');
  }

  const raw = await res.text();
  let body;
  try {
    body = raw ? JSON.parse(raw) : {};
  } catch {
    body = { message: raw.slice(0, 500) };
  }

  if (!res.ok) {
    const message = body.message || body.error?.message || `Cohere returned HTTP ${res.status}`;
    const hint = res.status === 401
      ? 'The API key was rejected. Create a fresh trial key at dashboard.cohere.com/api-keys.'
      : res.status === 429
        ? 'Rate limited. Wait a moment, or use the Nano model.'
        : '';
    throw new ApiError(res.status, message, hint);
  }

  return body;
}

function mergeChunks(results, { model, language }) {
  const text = results.map((r) => r.data.text ?? '').filter(Boolean).join(' ').trim();
  const hasWords = results.every((r) => Array.isArray(r.data.words) && r.data.words.length > 0);

  const words = hasWords
    ? results.flatMap((r) =>
        r.data.words.map((w) => ({
          word: w.word,
          start: round(w.start + r.offset),
          end: round(w.end + r.offset),
        })),
      )
    : undefined;

  const duration = round(
    results.reduce((sum, r) => sum + (Number(r.data.duration) || 0), 0),
  );

  return { text, words, duration, language, model, chunks: results.length };
}

function round(n) {
  return Math.round((Number(n) || 0) * 1000) / 1000;
}

function baseName(name) {
  return String(name).replace(/\.[^.]+$/, '') || 'audio';
}

function mb(bytes) {
  return (bytes / 1024 / 1024).toFixed(1);
}
