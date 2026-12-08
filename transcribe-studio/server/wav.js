/**
 * Minimal WAV (RIFF/PCM) reader, writer and splitter.
 *
 * Cohere's transcription endpoint caps uploads at 25 MB. Recordings made by
 * the extension are 16 kHz mono PCM WAV, so a long meeting can cross that
 * limit; splitting a PCM WAV is exact and lossless, which is a much better
 * option than asking people to compress their audio first.
 */

const RIFF = 'RIFF';
const WAVE = 'WAVE';

/** @returns {null | {audioFormat:number, channels:number, sampleRate:number, bitsPerSample:number, dataOff:number, dataLen:number, bytesPerSample:number, duration:number}} */
export function parseWav(buf) {
  if (buf.length < 12) return null;
  if (buf.toString('ascii', 0, 4) !== RIFF) return null;
  if (buf.toString('ascii', 8, 12) !== WAVE) return null;

  let off = 12;
  let fmt = null;
  let dataOff = -1;
  let dataLen = 0;

  while (off + 8 <= buf.length) {
    const id = buf.toString('ascii', off, off + 4);
    const size = buf.readUInt32LE(off + 4);
    const body = off + 8;

    if (id === 'fmt ' && body + 16 <= buf.length) {
      fmt = {
        audioFormat: buf.readUInt16LE(body),
        channels: buf.readUInt16LE(body + 2),
        sampleRate: buf.readUInt32LE(body + 4),
        bitsPerSample: buf.readUInt16LE(body + 14),
      };
    }
    if (id === 'data') {
      dataOff = body;
      dataLen = Math.min(size, buf.length - body);
      break;
    }
    off = body + size + (size % 2);
  }

  if (!fmt || dataOff < 0 || dataLen <= 0) return null;
  if (fmt.audioFormat !== 1) return null; // PCM only; compressed WAVs are rare here
  if (![8, 16, 24, 32].includes(fmt.bitsPerSample)) return null;

  const bytesPerSample = (fmt.bitsPerSample / 8) * fmt.channels;
  const frames = dataLen / bytesPerSample;

  return {
    ...fmt,
    dataOff,
    dataLen,
    bytesPerSample,
    duration: frames / fmt.sampleRate,
  };
}

export function isWav(buf) {
  return parseWav(buf) !== null;
}

/** Build a canonical 44-byte-header PCM WAV around raw PCM bytes. */
export function buildWav(pcm, { sampleRate, channels, bitsPerSample }) {
  const header = Buffer.alloc(44);
  const byteRate = sampleRate * channels * (bitsPerSample / 8);
  const blockAlign = channels * (bitsPerSample / 8);

  header.write(RIFF, 0, 'ascii');
  header.writeUInt32LE(36 + pcm.length, 4);
  header.write(WAVE, 8, 'ascii');
  header.write('fmt ', 12, 'ascii');
  header.writeUInt32LE(16, 16);
  header.writeUInt16LE(1, 20); // PCM
  header.writeUInt16LE(channels, 22);
  header.writeUInt32LE(sampleRate, 24);
  header.writeUInt32LE(byteRate, 28);
  header.writeUInt16LE(blockAlign, 32);
  header.writeUInt16LE(bitsPerSample, 34);
  header.write('data', 36, 'ascii');
  header.writeUInt32LE(pcm.length, 40);

  return Buffer.concat([header, pcm]);
}

/**
 * Split a PCM WAV into <= maxSeconds slices, aligned to whole frames.
 * @returns {Array<{buffer: Buffer, offset: number, duration: number}>}
 */
export function splitWav(buf, maxSeconds = 600) {
  const info = parseWav(buf);
  if (!info) throw new Error('splitWav: not a PCM WAV');

  const pcm = buf.subarray(info.dataOff, info.dataOff + info.dataLen);
  const bytesPerSecond = info.sampleRate * info.bytesPerSample;
  const rawChunkBytes = Math.floor(maxSeconds * bytesPerSecond);
  const frameBytes = info.bytesPerSample;
  const chunkBytes = Math.max(frameBytes, rawChunkBytes - (rawChunkBytes % frameBytes));

  const chunks = [];
  for (let start = 0; start < pcm.length; start += chunkBytes) {
    const slice = pcm.subarray(start, Math.min(start + chunkBytes, pcm.length));
    chunks.push({
      buffer: buildWav(slice, info),
      offset: start / bytesPerSecond,
      duration: slice.length / bytesPerSecond,
    });
  }
  return chunks;
}
