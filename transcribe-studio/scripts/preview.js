#!/usr/bin/env node
/**
 * Preview the popup UI in a normal browser, with a seeded transcript and a
 * stubbed chrome.* API. No extension install, no API key, no recording.
 *
 *   npm run preview        → http://127.0.0.1:8788/preview.html
 *
 *   ?view=record | recording | transcript     (default: record)
 *   &source=mic | tab                         (default: tab)
 */
import { createServer } from 'node:http';
import { readFile } from 'node:fs/promises';
import { dirname, extname, join, normalize } from 'node:path';
import { fileURLToPath } from 'node:url';
import { buildWav } from '../server/wav.js';

const ROOT = join(dirname(fileURLToPath(import.meta.url)), '..', 'extension');
const PORT = Number(process.env.PREVIEW_PORT || 8788);

const WORDS = [
  ['I', 0.32, 0.4], ['speak', 0.4, 0.72], ['only', 0.72, 1.04], ['one', 1.04, 1.2],
  ["language,", 1.2, 1.84], ['and', 1.84, 2.0], ["it's", 2.0, 2.16], ['not', 2.16, 2.4],
  ['my', 2.4, 2.56], ['own,', 2.56, 2.96], ['but', 3.2, 3.44], ['the', 3.44, 3.52],
  ['poet', 3.52, 3.92], ['is', 3.92, 4.08], ['the', 4.08, 4.16], ['man', 4.16, 4.4],
  ['of', 4.4, 4.64], ['metaphor.', 4.64, 5.12],
].map(([word, start, end]) => ({ word, start, end }));

const TEXT = WORDS.map((w) => w.word).join(' ');

const server = createServer(async (req, res) => {
  const url = new URL(req.url, `http://${req.headers.host}`);
  const view = url.searchParams.get('view') || 'record';
  const source = url.searchParams.get('source') || 'tab';

  if (url.pathname === '/preview.html') {
    return send(res, 200, 'text/html; charset=utf-8', await previewHtml(view, source, url.searchParams.get('full') === '1'));
  }

  if (url.pathname === '/sample.wav') {
    return send(res, 200, 'audio/wav', sampleWav());
  }

  const file = url.pathname === '/' ? '/popup.html' : url.pathname;
  const safe = normalize(file).replace(/^(\.\.[/\\])+/, '');
  if (!safe.startsWith('/') || safe.includes('..') || safe.endsWith('preview.html')) {
    return send(res, 404, 'text/plain', 'not found');
  }

  try {
    const body = await readFile(join(ROOT, safe));
    return send(res, 200, typeFor(safe), body);
  } catch {
    return send(res, 404, 'text/plain', 'not found');
  }
});

server.listen(PORT, '127.0.0.1', () => {
  console.log(`Popup preview → http://127.0.0.1:${PORT}/preview.html`);
  console.log('  ?view=record|recording|transcript   &source=mic|tab');
});

function previewHtml(view, source, full) {
  const status = view === 'recording'
    ? { status: 'recording', startedAt: Date.now() - 96_000, source, at: Date.now() }
    : view === 'transcript'
      ? {
          status: 'done',
          startedAt: null,
          source,
          audioUrl: '/sample.wav',
          at: Date.now(),
          result: {
            text: TEXT,
            words: WORDS,
            duration: 6.825,
            language: 'auto',
            model: 'cohere-transcribe-2.0',
            chunks: 1,
            elapsedMs: 1840,
          },
        }
      : { status: 'idle', at: Date.now() };

  const shim = `<script>
  (() => {
    const state = ${JSON.stringify(status)};
    const settings = {
      proxyUrl: 'http://127.0.0.1:8787', apiKey: '', proxyToken: '',
      model: 'cohere-transcribe-2.0', language: 'auto', transcriptMode: 'verbatim',
    };
    window.chrome = {
      storage: {
        local: { get: async (d = {}) => ({ ...d, ...settings }), set: async () => {} },
        session: { get: async () => ({ state }), set: async () => {} },
        onChanged: { addListener() {} },
      },

      tabs: {
        query: async () => [{ id: 1 }],
        create: async ({ url }) => { console.log('[preview] would open', url); },
      },
      runtime: { sendMessage: async (msg) => {
        if (msg?.type === 'rec' && msg?.action === 'start') return { ok: true };
        if (msg?.type === 'rec' && msg?.action === 'stop') return { ok: true };
        return { ok: true };
      } },
      tabCapture: { getMediaStreamId: async () => 'preview' },
    };
    window.__PREVIEW__ = true;
  })();
  </script>`;

  return readFile(join(ROOT, 'popup.html'), 'utf8').then((html) =>
    html
      .replace('<script type="module" src="popup.js"></script>', `${shim}\n    <script type="module" src="popup.js"></script>`)
      .replace('</head>', `${full ? '    <style>body{max-height:none !important;overflow:visible !important}</style>\n  </head>' : '</head>'}`)
      .replace('</body>', `    <script>
      addEventListener('load', () => {
        if ('${view}' === 'record' || '${view}' === 'recording') {
          document.querySelector('#source button[data-source="${source}"]')?.click();
          document.querySelector('.tabs button[data-tab="record"]')?.click();
        } else {
          document.querySelector('.tabs button[data-tab="upload"]')?.click();
        }
      });
    </script>
  </body>`),
  );
}

function sampleWav() {
  const rate = 16000;
  const seconds = 6.8;
  const n = Math.round(rate * seconds);
  const pcm = Buffer.alloc(n * 2);
  for (let i = 0; i < n; i += 1) {
    const t = i / rate;
    const env = Math.min(1, t / 0.2) * Math.min(1, (seconds - t) / 0.3);
    const v = 0.22 * env * Math.sin(2 * Math.PI * 180 * t) * (0.6 + 0.4 * Math.sin(2 * Math.PI * 1.3 * t));
    pcm.writeInt16LE(Math.round(v * 32767), i * 2);
  }
  return buildWav(pcm, { sampleRate: rate, channels: 1, bitsPerSample: 16 });
}

function typeFor(path) {
  return {
    '.html': 'text/html; charset=utf-8',
    '.css': 'text/css; charset=utf-8',
    '.js': 'text/javascript; charset=utf-8',
    '.json': 'application/json',
    '.png': 'image/png',
  }[extname(path)] || 'application/octet-stream';
}

function send(res, status, type, body) {
  res.writeHead(status, { 'Content-Type': type, 'Cache-Control': 'no-store' });
  res.end(body);
}
