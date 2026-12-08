#!/usr/bin/env node
/**
 * Generate the extension icons (16/32/48/128) with no image dependencies.
 * Renders at 4x and box-downsamples for clean edges.
 *
 *   node scripts/make_icons.js
 */
import { deflateSync } from 'node:zlib';
import { mkdirSync, writeFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const OUT_DIR = join(dirname(fileURLToPath(import.meta.url)), '..', 'extension', 'icons');
const SS = 4; // supersample factor

function render(size) {
  const S = size * SS;
  const px = Buffer.alloc(S * S * 4);

  const radius = S * 0.23;
  const bars = 5;
  const barW = S * 0.085;
  const gap = S * 0.052;
  const totalW = bars * barW + (bars - 1) * gap;
  const left = (S - totalW) / 2;
  const heights = [0.34, 0.6, 0.9, 0.52, 0.3];
  const barRadius = barW * 0.3;

  for (let y = 0; y < S; y += 1) {
    for (let x = 0; x < S; x += 1) {
      const i = (y * S + x) * 4;

      if (!insideRoundedRect(x, y, 0, 0, S, S, radius)) continue;

      // background gradient, top-left #1b2836 -> bottom-right #0a0f16
      const t = (x / S + y / S) / 2;
      px[i] = Math.round(27 + (10 - 27) * t);
      px[i + 1] = Math.round(40 + (15 - 40) * t);
      px[i + 2] = Math.round(54 + (22 - 54) * t);
      px[i + 3] = 255;

      for (let b = 0; b < bars; b += 1) {
        const bx = left + b * (barW + gap);
        const bh = heights[b] * S * 0.62;
        const by = (S - bh) / 2;
        if (insideRoundedRect(x, y, bx, by, barW, bh, barRadius)) {
          const glow = 1 - Math.abs(y - S / 2) / (S / 2);
          px[i] = Math.round(64 + 15 * glow);
          px[i + 1] = Math.round(232 + 12 * glow);
          px[i + 2] = Math.round(188 + 20 * glow);
          px[i + 3] = 255;
        }
      }
    }
  }

  return downsample(px, S, size);
}

function insideRoundedRect(x, y, rx, ry, w, h, r) {
  if (x < rx || y < ry || x >= rx + w || y >= ry + h) return false;
  const cx = Math.min(Math.max(x, rx + r), rx + w - r);
  const cy = Math.min(Math.max(y, ry + r), ry + h - r);
  return (x - cx) ** 2 + (y - cy) ** 2 <= r * r || (x >= rx + r && x <= rx + w - r) || (y >= ry + r && y <= ry + h - r);
}

function downsample(src, from, to) {
  const out = Buffer.alloc(to * to * 4);
  for (let y = 0; y < to; y += 1) {
    for (let x = 0; x < to; x += 1) {
      const acc = [0, 0, 0, 0];
      for (let sy = 0; sy < SS; sy += 1) {
        for (let sx = 0; sx < SS; sx += 1) {
          const i = (((y * SS + sy) * from) + (x * SS + sx)) * 4;
          acc[0] += src[i]; acc[1] += src[i + 1]; acc[2] += src[i + 2]; acc[3] += src[i + 3];
        }
      }
      const o = (y * to + x) * 4;
      for (let c = 0; c < 4; c += 1) out[o + c] = Math.round(acc[c] / (SS * SS));
    }
  }
  return out;
}

/* ---------- minimal PNG encoder ---------- */

const CRC_TABLE = (() => {
  const table = new Int32Array(256);
  for (let n = 0; n < 256; n += 1) {
    let c = n;
    for (let k = 0; k < 8; k += 1) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
    table[n] = c;
  }
  return table;
})();

function crc32(buf) {
  let c = 0xffffffff;
  for (const byte of buf) c = CRC_TABLE[(c ^ byte) & 0xff] ^ (c >>> 8);
  return (c ^ 0xffffffff) >>> 0;
}

function chunk(type, data) {
  const len = Buffer.alloc(4);
  len.writeUInt32BE(data.length);
  const body = Buffer.concat([Buffer.from(type, 'ascii'), data]);
  const crc = Buffer.alloc(4);
  crc.writeUInt32BE(crc32(body));
  return Buffer.concat([len, body, crc]);
}

function toPng(rgba, size) {
  const ihdr = Buffer.alloc(13);
  ihdr.writeUInt32BE(size, 0);
  ihdr.writeUInt32BE(size, 4);
  ihdr[8] = 8;   // bit depth
  ihdr[9] = 6;   // RGBA
  ihdr[10] = 0;  // deflate
  ihdr[11] = 0;  // adaptive filtering
  ihdr[12] = 0;  // no interlace

  const stride = size * 4;
  const raw = Buffer.alloc((stride + 1) * size);
  for (let y = 0; y < size; y += 1) {
    raw[y * (stride + 1)] = 0; // filter: none
    rgba.copy(raw, y * (stride + 1) + 1, y * stride, (y + 1) * stride);
  }

  return Buffer.concat([
    Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]),
    chunk('IHDR', ihdr),
    chunk('IDAT', deflateSync(raw, { level: 9 })),
    chunk('IEND', Buffer.alloc(0)),
  ]);
}

mkdirSync(OUT_DIR, { recursive: true });
for (const size of [16, 32, 48, 128]) {
  const file = join(OUT_DIR, `icon-${size}.png`);
  writeFileSync(file, toPng(render(size), size));
  console.log(`wrote ${file}`);
}
