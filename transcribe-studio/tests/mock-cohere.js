#!/usr/bin/env node
/**
 * A tiny stand-in for Cohere's Audio Transcriptions endpoint, for offline UI
 * work and demos. It ignores the audio: if the uploaded filename matches one of
 * the bundled samples it replays that sample's reference transcript (with
 * synthetic word timings), otherwise it returns the example transcript from
 * Cohere's quickstart.
 *
 *   node tests/mock-cohere.js                          # http://127.0.0.1:8899
 *   COHERE_TRANSCRIPTIONS_URL=http://127.0.0.1:8899/v2/audio/transcriptions \
 *     COHERE_API_KEY=mock npm start
 */
import { createServer } from 'node:http';
import { readFileSync } from 'node:fs';

const PORT = Number(process.env.MOCK_PORT || 8899);

const WORDS = `I speak only one language, and it's not my own, but the poet is the man of metaphor.`
  .split(' ')
  .reduce((acc, word, i) => {
    const start = Math.round((0.32 + i * 0.27) * 100) / 100;
    acc.push({ word, start, end: Math.round((start + 0.22) * 100) / 100 });
    return acc;
  }, []);

/** filename -> { text, duration }, so the form's accuracy chip is meaningful offline. */
const SAMPLES = new Map();
try {
  const index = JSON.parse(readFileSync(new URL('../server/web/samples/index.json', import.meta.url)));
  for (const sample of index.samples ?? []) {
    SAMPLES.set(sample.file, {
      text: sample.reference,
      duration: sample.seconds,
      language: sample.language ?? 'auto',
    });
  }
} catch {
  // Samples are optional; the mock still works without them.
}

/** Spread words evenly over the clip so timestamps look plausible. */
function spread(text, duration) {
  const words = text.split(/\s+/).filter(Boolean);
  const usable = Math.max(duration - 0.4, 0.5);
  const step = usable / words.length;

  return words.map((word, i) => {
    const start = Math.round((0.2 + i * step) * 1000) / 1000;
    const end = Math.round((start + step * 0.75) * 1000) / 1000;
    return { word, start, end };
  });
}

function transcriptFor(body) {
  const filename = /name="file"; filename="([^"]+)"/.exec(body)?.[1];
  const sample = filename && SAMPLES.get(filename);
  return sample
    ? {
        words: spread(sample.text, sample.duration),
        duration: sample.duration,
        language: sample.language,
        sample: true,
      }
    : { words: WORDS, duration: 6.825, language: 'auto', sample: false };
}

createServer((req, res) => {
  if (req.method !== 'POST') {
    res.writeHead(405).end();
    return;
  }

  const chunks = [];
  req.on('data', (c) => chunks.push(c));
  req.on('end', () => {
    const body = Buffer.concat(chunks).toString('latin1');
    const wantsWords = body.includes('verbose_json');
    const mode = body.includes('clean') ? 'clean' : 'verbatim';
    const { words, duration, language, sample } = transcriptFor(body);
    const text = words.map((w) => w.word).join(' ');

    const payload = wantsWords
      ? { text, duration, language, segments: [], words }
      : { text, duration, language };

    setTimeout(() => {
      res.writeHead(200, { 'Content-Type': 'application/json' });
      res.end(JSON.stringify({ ...payload, _mock: { mode, bytes: body.length, sample } }));
    }, 450);
  });
}).listen(PORT, '127.0.0.1', () => {
  console.log(`mock Cohere transcriptions → http://127.0.0.1:${PORT}/v2/audio/transcriptions`);
  console.log(SAMPLES.size ? `known samples: ${[...SAMPLES.keys()].join(', ')}` : 'known samples: none');
});
