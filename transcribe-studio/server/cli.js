#!/usr/bin/env node
/**
 * CLI transcription, for testing the same pipeline the extension uses.
 *
 *   COHERE_API_KEY=... node server/cli.js talk.wav --language auto --timestamps
 *   node server/cli.js talk.mp3 --mode clean --srt talk.srt
 */
import { readFile, writeFile } from 'node:fs/promises';
import { basename, extname } from 'node:path';
import { parseArgs } from 'node:util';
import { transcribe } from './cohere.js';
import { toSrt, toVtt } from '../extension/lib/subtitles.js';

const { values, positionals } = parseArgs({
  allowPositionals: true,
  options: {
    model: { type: 'string', default: 'cohere-transcribe-2.0' },
    language: { type: 'string', default: 'auto' },
    mode: { type: 'string', default: 'verbatim' },
    timestamps: { type: 'boolean', default: false },
    srt: { type: 'string' },
    vtt: { type: 'string' },
    json: { type: 'string' },
    'api-key': { type: 'string' },
  },
});

const file = positionals[0];
if (!file) {
  console.error('usage: node server/cli.js <audio file> [--language auto] [--mode clean] [--timestamps]');
  process.exit(1);
}

const apiKey = values['api-key'] || process.env.COHERE_API_KEY || process.env.TRIAL_KEY;
if (!apiKey) {
  console.error('Set COHERE_API_KEY (or pass --api-key).');
  process.exit(1);
}

const buffer = await readFile(file);
const result = await transcribe({
  buffer,
  filename: basename(file),
  mime: mimeFor(file),
  model: values.model,
  language: values.language,
  transcriptMode: values.mode,
  timestamps: values.timestamps,
  apiKey,
});

console.log(result.text);
console.error(
  `\n[${result.model ?? values.model}] lang=${result.language} chunks=${result.chunks} ` +
  `duration=${(result.duration ?? 0).toFixed(1)}s words=${result.words?.length ?? 0}`,
);

if (values.srt) {
  if (!result.words?.length) console.error('No word timestamps — pass --timestamps to write SRT/VTT.');
  else await writeFile(values.srt, toSrt(result.words));
}
if (values.vtt) {
  if (result.words?.length) await writeFile(values.vtt, toVtt(result.words));
}
if (values.json) {
  await writeFile(values.json, JSON.stringify(result, null, 2));
}

function mimeFor(path) {
  return {
    '.wav': 'audio/wav',
    '.mp3': 'audio/mpeg',
    '.mpeg': 'audio/mpeg',
    '.mpga': 'audio/mpeg',
    '.flac': 'audio/flac',
    '.ogg': 'audio/ogg',
  }[extname(path).toLowerCase()] || 'application/octet-stream';
}
