import test from 'node:test';
import assert from 'node:assert/strict';
import { buildWav, parseWav, splitWav } from '../server/wav.js';

function pcm(samples, value = 0) {
  const buf = Buffer.alloc(samples * 2);
  for (let i = 0; i < samples; i += 1) buf.writeInt16LE(value, i * 2);
  return buf;
}

const FORMAT = { sampleRate: 16000, channels: 1, bitsPerSample: 16 };

test('parseWav reads a canonical PCM header', () => {
  const wav = buildWav(pcm(32000), FORMAT);
  const info = parseWav(wav);

  assert.ok(info);
  assert.equal(info.sampleRate, 16000);
  assert.equal(info.channels, 1);
  assert.equal(info.bitsPerSample, 16);
  assert.equal(info.audioFormat, 1);
  assert.equal(info.dataLen, 64000);
  assert.equal(info.duration, 2);
});

test('parseWav rejects non-WAV input', () => {
  assert.equal(parseWav(Buffer.from('not a wav at all')), null);
  assert.equal(parseWav(Buffer.alloc(4)), null);
});

test('splitWav cuts on exact second boundaries', () => {
  const wav = buildWav(pcm(32000), FORMAT); // 2s
  const chunks = splitWav(wav, 1);

  assert.equal(chunks.length, 2);
  assert.equal(chunks[0].offset, 0);
  assert.equal(chunks[0].duration, 1);
  assert.equal(chunks[1].offset, 1);
  assert.equal(chunks[1].duration, 1);

  for (const chunk of chunks) {
    const info = parseWav(chunk.buffer);
    assert.ok(info, 'chunk must be a valid WAV');
    assert.equal(info.sampleRate, 16000);
    assert.equal(info.duration, 1);
  }
});

test('splitWav keeps the tail and all samples round-trip', () => {
  const source = Buffer.alloc(32000 * 2);
  for (let i = 0; i < 32000; i += 1) source.writeInt16LE(i % 1000, i * 2);
  const wav = buildWav(source, FORMAT);

  const chunks = splitWav(wav, 1.5); // 3 chunks: 1.5s, 0.5s... actually 1.5 + 0.5
  const rejoined = Buffer.concat(chunks.map((c) => {
    const info = parseWav(c.buffer);
    return c.buffer.subarray(info.dataOff, info.dataOff + info.dataLen);
  }));

  assert.deepEqual(rejoined, source);
  assert.ok(chunks.at(-1).duration <= 1.5);
});

test('splitWav throws on compressed or unknown audio', () => {
  assert.throws(() => splitWav(Buffer.from('RIFF____WAVEfmt '), 600), /not a PCM WAV/);
});
