import test from 'node:test';
import assert from 'node:assert/strict';
import { ApiError, transcribe } from '../server/cohere.js';
import { buildWav } from '../server/wav.js';

const FORMAT = { sampleRate: 16000, channels: 1, bitsPerSample: 16 };
const SMALL = buildWav(Buffer.alloc(32000 * 2), FORMAT); // 2 seconds
const BIG = buildWav(Buffer.alloc(26 * 1024 * 1024), FORMAT); // ~819 seconds

function mockFetch(handler) {
  const calls = [];
  const original = globalThis.fetch;
  globalThis.fetch = async (url, init) => {
    calls.push({ url, init });
    return handler(calls.length, init);
  };
  return {
    calls,
    restore() { globalThis.fetch = original; },
  };
}

function jsonResponse(body, status = 200) {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
}

const base = {
  model: 'cohere-transcribe-2.0',
  language: 'auto',
  apiKey: 'test-key',
};

test('sends a multipart request with the expected fields', async () => {
  const mock = mockFetch(() => jsonResponse({
    text: 'hello world',
    duration: 2,
    language: 'auto',
    words: [{ word: 'hello', start: 0.1, end: 0.4 }, { word: 'world', start: 0.5, end: 0.9 }],
  }));

  try {
    const result = await transcribe({
      ...base,
      buffer: SMALL,
      filename: 'clip.wav',
      mime: 'audio/wav',
      timestamps: true,
      transcriptMode: 'clean',
    });

    assert.equal(mock.calls.length, 1);
    const form = mock.calls[0].init.body;
    assert.equal(form.get('model'), 'cohere-transcribe-2.0');
    assert.equal(form.get('language'), 'auto');
    assert.equal(form.get('transcript_mode'), 'clean');
    assert.equal(form.get('response_format'), 'verbose_json');
    assert.equal(form.get('timestamp_granularities[]'), 'word');

    const file = form.get('file');
    assert.equal(file.name, 'clip.wav');
    assert.equal(file.size, SMALL.length);

    assert.equal(result.text, 'hello world');
    assert.equal(result.words.length, 2);
    assert.equal(result.chunks, 1);
  } finally {
    mock.restore();
  }
});

test('omits timestamp and mode fields when they are not requested', async () => {
  const mock = mockFetch(() => jsonResponse({ text: 'x' }));
  try {
    await transcribe({ ...base, buffer: SMALL, transcriptMode: undefined });
    const form = mock.calls[0].init.body;
    assert.equal(form.get('transcript_mode'), null);
    assert.equal(form.get('response_format'), null);
    assert.equal(form.get('timestamp_granularities[]'), null);
  } finally {
    mock.restore();
  }
});

test('splits oversized WAVs and offsets the merged word timestamps', async () => {
  const mock = mockFetch((call) => jsonResponse({
    text: `part ${call}`,
    duration: call === 1 ? 600 : 219,
    language: 'auto',
    words: [
      { word: `chunk${call}`, start: 0.25, end: 0.5 },
      { word: 'tail', start: 0.6, end: 0.9 },
    ],
  }));

  try {
    const result = await transcribe({ ...base, buffer: BIG, filename: 'long.wav', timestamps: true });

    assert.equal(mock.calls.length, 2, '819s WAV should split into 600s + 219s');
    assert.equal(result.chunks, 2);
    assert.equal(result.text, 'part 1 part 2');
    assert.equal(result.duration, 819);

    assert.deepEqual(result.words[0], { word: 'chunk1', start: 0.25, end: 0.5 });
    assert.deepEqual(result.words[2], { word: 'chunk2', start: 600.25, end: 600.5 });
    assert.equal(result.words.at(-1).end, 600.9);
  } finally {
    mock.restore();
  }
});

test('rejects oversized non-WAV audio with a pointer to the fix', async () => {
  const mock = mockFetch(() => jsonResponse({ text: 'should not happen' }));
  try {
    await assert.rejects(
      transcribe({ ...base, buffer: Buffer.alloc(26 * 1024 * 1024), filename: 'big.mp3', mime: 'audio/mpeg' }),
      (err) => err instanceof ApiError && err.status === 413 && /FLAC or MP3/.test(err.hint),
    );
    assert.equal(mock.calls.length, 0);
  } finally {
    mock.restore();
  }
});

test('surfaces Cohere errors with status and hint', async () => {
  const mock = mockFetch(() => jsonResponse({ message: 'invalid api token' }, 401));
  try {
    await assert.rejects(
      transcribe({ ...base, buffer: SMALL }),
      (err) => err instanceof ApiError && err.status === 401 && /dashboard\.cohere\.com/.test(err.hint),
    );
  } finally {
    mock.restore();
  }
});

test('requires an API key before calling out', async () => {
  const mock = mockFetch(() => jsonResponse({ text: 'nope' }));
  try {
    await assert.rejects(
      transcribe({ ...base, apiKey: '', buffer: SMALL }),
      (err) => err instanceof ApiError && err.status === 400 && /API key/.test(err.message),
    );
    assert.equal(mock.calls.length, 0);
  } finally {
    mock.restore();
  }
});

test('rejects unknown models before calling out', async () => {
  const mock = mockFetch(() => jsonResponse({ text: 'nope' }));
  try {
    await assert.rejects(
      transcribe({ ...base, model: 'gpt-4o-audio', buffer: SMALL }),
      (err) => err instanceof ApiError && /Unknown model/.test(err.message),
    );
    assert.equal(mock.calls.length, 0);
  } finally {
    mock.restore();
  }
});
