#!/usr/bin/env node
/**
 * Viewport audit: horizontal overflow and small touch targets at phone, tablet
 * and desktop widths. Drives headless Chromium over CDP, no npm dependencies.
 *
 *   node scripts/audit-viewport.js [url]
 *
 * Needs `chromium` on PATH (or set CHROME=/path/to/chrome). Exits non-zero if a
 * viewport scrolls sideways or a primary control is under 40 px tall.
 */
import { spawn } from 'node:child_process';
import { createServer } from 'node:net';
import { mkdtemp, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

const URL_TO_AUDIT = process.argv[2] || 'http://127.0.0.1:8787/';
const WIDTHS = [390, 768, 1280];
const MIN_TARGET = 40;

const port = await freePort();
const profile = await mkdtemp(join(tmpdir(), 'ts-audit-'));
const chrome = spawn(process.env.CHROME || 'chromium', [
  '--headless=new',
  '--no-sandbox',
  '--disable-gpu',
  '--hide-scrollbars',
  `--remote-debugging-port=${port}`,
  `--user-data-dir=${profile}`,
  'about:blank',
], { stdio: ['ignore', 'ignore', 'pipe'] });
let chromeErr = '';
chrome.stderr.on('data', (d) => { chromeErr += d; });

let ws;
try {
  await waitForDevtools(port, 8000);

  const target = await fetch(`http://127.0.0.1:${port}/json/new?about:blank`, { method: 'PUT' }).then((r) => r.json());
  ws = new WebSocket(target.webSocketDebuggerUrl);
  await new Promise((resolve, reject) => {
    ws.addEventListener('open', resolve, { once: true });
    ws.addEventListener('error', reject, { once: true });
  });

  const pending = new Map();
  let id = 0;
  ws.addEventListener('message', (event) => {
    const msg = JSON.parse(event.data);
    if (!msg.id || !pending.has(msg.id)) return;
    const { resolve, reject } = pending.get(msg.id);
    pending.delete(msg.id);
    msg.error ? reject(new Error(msg.error.message)) : resolve(msg.result);
  });
  const send = (method, params = {}) => new Promise((resolve, reject) => {
    id += 1;
    pending.set(id, { resolve, reject });
    ws.send(JSON.stringify({ id, method, params }));
  });

  await send('Page.enable');
  await send('Runtime.enable');

  let failures = 0;
  for (const width of WIDTHS) {
    await send('Emulation.setDeviceMetricsOverride', {
      width, height: 900, deviceScaleFactor: 1, mobile: width < 600,
    });
    await send('Page.navigate', { url: URL_TO_AUDIT });
    await waitForReady(send);
    await sleep(700);

    const { result } = await send('Runtime.evaluate', { expression: `(${audit.toString()})()`, returnByValue: true });
    const report = result.value;
    const problems = [];
    if (report.scrollWidth > report.viewport + 1) problems.push(`scrolls horizontally (${report.scrollWidth} > ${report.viewport})`);
    if (report.overflow.length) problems.push(`overflow: ${report.overflow.join(', ')}`);
    if (report.small.length) problems.push(`small targets: ${report.small.join(', ')}`);

    if (problems.length) failures += 1;
    console.log(`${problems.length ? 'FAIL' : 'PASS'}  ${width}px — ${problems.join('; ') || 'no overflow, targets >= 40px'}`);
  }

  process.exitCode = failures ? 1 : 0;
} catch (err) {
  console.error(`FAIL  ${err.message}`);
  if (chromeErr) console.error(chromeErr.trim().split('\n').slice(-3).join('\n'));
  process.exitCode = 1;
} finally {
  ws?.close();
  chrome.kill('SIGKILL');
  await rm(profile, { recursive: true, force: true }).catch(() => {});
}

/**
 * Runs in the page. Returns overflow and undersized controls, excluding
 * inline text links and non-interactive chrome (pills, hints, footer).
 */
function audit() {
  const viewport = window.innerWidth;
  const visible = (el) => {
    const r = el.getBoundingClientRect();
    const style = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && style.visibility !== 'hidden' && style.display !== 'none';
  };

  const overflow = [...document.querySelectorAll('body *')]
    .filter(visible)
    .filter((el) => {
      if (el.closest('audio')) return false;
      const r = el.getBoundingClientRect();
      return r.right > viewport + 1 || r.left < -1;
    })
    .slice(0, 6)
    .map((el) => `${el.tagName.toLowerCase()}.${String(el.className).split(' ')[0] || '?'}`);

  const small = [...document.querySelectorAll('button, select, summary')]
    .filter(visible)
    .filter((el) => !el.closest('.pills, .status, .hint, .foot'))
    .filter((el) => {
      const r = el.getBoundingClientRect();
      return r.height < 40 || r.width < 24;
    })
    .slice(0, 8)
    .map((el) => {
      const r = el.getBoundingClientRect();
      return `${el.tagName.toLowerCase()}#${el.id || el.className} ${Math.round(r.width)}x${Math.round(r.height)}`;
    });

  return { viewport, scrollWidth: document.documentElement.scrollWidth, overflow, small };
}

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function freePort() {
  return new Promise((resolve, reject) => {
    const srv = createServer();
    srv.on('error', reject);
    srv.listen(0, '127.0.0.1', () => {
      const { port } = srv.address();
      srv.close(() => resolve(port));
    });
  });
}

async function waitForDevtools(port, ms) {
  const deadline = Date.now() + ms;
  while (Date.now() < deadline) {
    try {
      const res = await fetch(`http://127.0.0.1:${port}/json/version`, { signal: AbortSignal.timeout(400) });
      if (res.ok) return;
    } catch {
      // not up yet
    }
    await sleep(120);
  }
  throw new Error('Chromium did not open a debugging port');
}

async function waitForReady(send) {
  for (let i = 0; i < 40; i++) {
    try {
      const { result } = await send('Runtime.evaluate', { expression: 'document.readyState', returnByValue: true });
      if (result.value === 'complete') return;
    } catch {
      // navigation in progress
    }
    await sleep(100);
  }
}
