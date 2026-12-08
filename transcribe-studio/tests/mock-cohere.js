#!/usr/bin/env node
/**
 * A tiny stand-in for Cohere's Audio Transcriptions endpoint, for offline UI
 * work and demos. It ignores the audio and returns the example transcript from
 * Cohere's quickstart.
 *
 *   node tests/mock-cohere.js                          # http://127.0.0.1:8899
 *   COHERE_TRANSCRIPTIONS_URL=http://127.0.0.1:8899/v2/audio/transcriptions \
 *     COHERE_API_KEY=mock npm start
 */
import { createServer } from 'node:http';

const PORT = Number(process.env.MOCK_PORT || 8899);

const WORDS = `I speak only one language, and it's not my own, but the poet is the man of metaphor.`
  .split(' ')
  .reduce((acc, word, i) => {
    const start = Math.round((0.32 + i * 0.27) * 100) / 100;
    acc.push({ word, start, end: Math.round((start + 0.22) * 100) / 100 });
    return acc;
  }, []);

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

    const payload = wantsWords
      ? { text: WORDS.map((w) => w.word).join(' '), duration: 6.825, language: 'auto', segments: [], words: WORDS }
      : { text: WORDS.map((w) => w.word).join(' ') };

    setTimeout(() => {
      res.writeHead(200, { 'Content-Type': 'application/json' });
      res.end(JSON.stringify({ ...payload, _mock: { mode, bytes: body.length } }));
    }, 450);
  });
}).listen(PORT, '127.0.0.1', () => {
  console.log(`mock Cohere transcriptions → http://127.0.0.1:${PORT}/v2/audio/transcriptions`);
});
