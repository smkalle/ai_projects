import { diffWords, mmss, toSrt, toVtt, wordAccuracy } from './lib/subtitles.js';
import { describeError } from './lib/errors.js';

const DEFAULTS = {
  proxyUrl: 'http://127.0.0.1:8787',
  apiKey: '',
  proxyToken: '',
  model: 'cohere-transcribe-2.0',
  language: 'auto',
  transcriptMode: 'verbatim',
};

const $ = (id) => document.getElementById(id);

let settings = { ...DEFAULTS };
let state = null;
let tabId = null;
let current = null;        // last transcription result
let exportBase = 'transcript';
let activeWordIndex = -1;
let uploadController = null;   // for cancelling file uploads

init();

async function init() {
  settings = await chrome.storage.local.get(DEFAULTS);
  fillForm(settings);
  bind();

  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true }).catch(() => []);
  tabId = tab?.id ?? null;

  const stored = await chrome.storage.session.get('state');
  renderState(stored.state ?? null);

  chrome.storage.onChanged.addListener((changes, area) => {
    if (area === 'session' && changes.state) renderState(changes.state.newValue ?? null);
  });

  setInterval(tick, 250);
  checkHealth();
}

/* ---------------- wiring ---------------- */

function bind() {
  $('settingsBtn').addEventListener('click', () => {
    const panel = $('settings');
    panel.hidden = !panel.hidden;
    if (!panel.hidden) checkHealth();
  });

  $('saveSettings').addEventListener('click', saveSettings);

  // The docs live on the proxy, so the link follows the configured proxy URL.
  $('docsLink').addEventListener('click', (e) => {
    e.preventDefault();
    const url = `${settings.proxyUrl.replace(/\/+$/, '')}/docs`;
    chrome.tabs.create({ url });
    window.close();
  });

  $('model').addEventListener('change', (e) => persist({ model: e.target.value }));
  $('language').addEventListener('change', (e) => persist({ language: e.target.value }));

  $('mode').addEventListener('click', (e) => {
    const btn = e.target.closest('button[data-mode]');
    if (!btn) return;
    setActive($('mode'), 'mode', btn.dataset.mode);
    persist({ transcriptMode: btn.dataset.mode });
  });

  $('source').addEventListener('click', (e) => {
    const btn = e.target.closest('button[data-source]');
    if (!btn) return;
    setActive($('source'), 'source', btn.dataset.source);
    $('recHint').textContent = btn.dataset.source === 'tab'
      ? 'Tab audio keeps playing while it records. Stop with the button above.'
      : 'Microphone audio is captured in the background — the popup can close.';
  });

  document.querySelectorAll('.tabs button').forEach((btn) => {
    btn.addEventListener('click', () => {
      document.querySelectorAll('.tabs button').forEach((b) => b.classList.toggle('active', b === btn));
      $('panel-record').hidden = btn.dataset.tab !== 'record';
      $('panel-upload').hidden = btn.dataset.tab !== 'upload';
    });
  });

  $('recBtn').addEventListener('click', onRecordClick);

  $('file').addEventListener('change', (e) => {
    handleFile(e.target.files?.[0]);
    e.target.value = '';
  });

  const drop = $('drop');
  ['dragenter', 'dragover'].forEach((type) =>
    drop.addEventListener(type, (e) => { e.preventDefault(); drop.classList.add('over'); }));
  ['dragleave', 'drop'].forEach((type) =>
    drop.addEventListener(type, (e) => { e.preventDefault(); drop.classList.remove('over'); }));
  drop.addEventListener('drop', (e) => handleFile(e.dataTransfer?.files?.[0]));

  $('showWords').addEventListener('change', renderTranscript);
  $('copyBtn').addEventListener('click', copyTranscript);

  document.querySelectorAll('[data-dl]').forEach((btn) => {
    btn.addEventListener('click', () => download(btn.dataset.dl));
  });

  // Cancel button for in-flight uploads
  const cancelBtn = document.createElement('button');
  cancelBtn.id = 'cancelUpload';
  cancelBtn.textContent = 'Cancel';
  cancelBtn.hidden = true;
  cancelBtn.className = 'secondary';
  cancelBtn.addEventListener('click', () => {
    if (uploadController) uploadController.abort();
  });
  $('actions').appendChild(cancelBtn);

  $('player').addEventListener('timeupdate', highlightWord);
  $('player').addEventListener('seeking', highlightWord);
  $('player').addEventListener('play', highlightWord);

  window.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') window.close();
  });
}

/* ---------------- settings ---------------- */

function fillForm(s) {
  $('proxyUrl').value = s.proxyUrl;
  $('apiKey').value = s.apiKey;
  $('proxyToken').value = s.proxyToken;
  $('model').value = s.model;
  $('language').value = s.language;
  setActive($('mode'), 'mode', s.transcriptMode);
}

async function saveSettings() {
  const proxyUrl = $('proxyUrl').value.trim().replace(/\/+$/, '') || DEFAULTS.proxyUrl;
  if (!/^https?:\/\/\S+$/i.test(proxyUrl)) return setHealth('Invalid proxy URL', 'bad');

  settings = {
    ...settings,
    proxyUrl,
    apiKey: $('apiKey').value.trim(),
    proxyToken: $('proxyToken').value.trim(),
    model: $('model').value,
    language: $('language').value,
    transcriptMode: document.querySelector('#mode button.active')?.dataset.mode || 'verbatim',
  };

  await chrome.storage.local.set(settings);
  $('settings').hidden = true;
  checkHealth();
}

function persist(patch) {
  settings = { ...settings, ...patch };
  chrome.storage.local.set(patch).catch(() => {});
}

async function checkHealth() {
  const base = settings.proxyUrl.replace(/\/+$/, '');
  setHealth('checking…', '');
  $('footNote').textContent = 'Proxy: checking…';

  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 2500);
  try {
    const res = await fetch(`${base}/health`, {
      signal: controller.signal,
      headers: settings.proxyToken ? { Authorization: `Bearer ${settings.proxyToken}` } : {},
    });
    const body = await res.json();
    if (!res.ok || !body.ok) throw new Error('unhealthy');

    if (body.authRequired && !settings.proxyToken) {
      setHealth('proxy online · token required', 'bad');
      $('footNote').textContent = 'Proxy online — add the proxy token in settings';
    } else if (body.authRequired && body.authOk === false) {
      setHealth('proxy online · token rejected', 'bad');
      $('footNote').textContent = 'Proxy online — the proxy token does not match';
    } else {
      setHealth(body.keyConfigured ? 'proxy online · server key loaded' : 'proxy online · paste a key', 'ok');
      $('footNote').textContent = body.keyConfigured
        ? 'Proxy online · Cohere key on server'
        : 'Proxy online · add your Cohere key';
    }
  } catch {
    setHealth('proxy offline', 'bad');
    $('footNote').textContent = `Proxy offline — run npm start (${base})`;
  } finally {
    clearTimeout(timeout);
  }
}

/* ---------------- recording ---------------- */

async function onRecordClick() {
  if (state?.status === 'processing') return;

  if (state?.status === 'recording') {
    const reply = await chrome.runtime.sendMessage({ type: 'rec', action: 'stop' });
    if (!reply?.ok) setStatus(reply?.error || 'Could not stop recording', 'error');
    return;
  }

  const source = document.querySelector('#source button.active')?.dataset.source || 'mic';
  let streamId;

  // getMediaStreamId needs a live user gesture, so it must be the first await.
  if (source === 'tab') {
    if (tabId == null) return setStatus('No active tab available to capture.', 'error');
    try {
      streamId = await chrome.tabCapture.getMediaStreamId({ targetTabId: tabId });
    } catch (err) {
      return setStatus(`Tab capture failed: ${err.message}`, 'error');
    }
  }

  setStatus('Starting recorder…', 'busy');
  const reply = await chrome.runtime.sendMessage({ type: 'rec', action: 'start', source, streamId });
  if (!reply?.ok) setStatus(reply?.error || 'Could not start recording', 'error');
}

/* ---------------- uploads ---------------- */

async function handleFile(file, { reference = null } = {}) {
  if (!file) return;
  if (uploadController) return;

  const isWav = /\.wav$/i.test(file.name) || file.type === 'audio/wav';
  if (file.size > 25 * 1024 * 1024 && !isWav) {
    return setStatus('Over 25 MB. Use a WAV (split automatically) or compress to FLAC/MP3.', 'error');
  }

  const controller = new AbortController();
  uploadController = controller;

  const cancelBtn = $('cancelUpload');
  cancelBtn.hidden = false;

  setStatus(`Transcribing ${file.name} · ${megabytes(file.size)}…`, 'busy');
  try {
    const res = await postAudio(file, file.name, controller.signal);
    exportBase = file.name.replace(/\.[^.]+$/, '') || 'transcript';
    applyResult(res, null, reference);
    setStatus(`Done · ${res.text.split(/\s+/).filter(Boolean).length} words · ${seconds(res.elapsedMs)}`, 'ok');
  } catch (err) {
    if (err.name === 'AbortError') {
      setStatus('Cancelled. The file is still loaded.', '');
    } else {
      showError(describeError(err));
    }
  } finally {
    uploadController = null;
    const cancelBtn = $('cancelUpload');
    if (cancelBtn) cancelBtn.hidden = true;
  }
}

async function postAudio(blob, filename, signal) {
  const params = new URLSearchParams({
    model: settings.model,
    language: settings.language,
    transcript_mode: settings.transcriptMode,
    timestamps: '1',
    filename,
  });
  const base = settings.proxyUrl.replace(/\/+$/, '');

  let res;
  try {
    res = await fetch(`${base}/api/transcribe?${params}`, {
      method: 'POST',
      headers: {
        'Content-Type': blob.type || 'application/octet-stream',
        ...(settings.apiKey ? { 'X-Cohere-Key': settings.apiKey } : {}),
        ...(settings.proxyToken ? { Authorization: `Bearer ${settings.proxyToken}` } : {}),
      },
      body: blob,
      signal,
    });
  } catch (err) {
    if (err.name === 'AbortError') throw err;
    throw new Error(`Cannot reach the proxy at ${base}. Start it with: npm start`);
  }

  const body = await res.json().catch(() => ({}));
  if (!res.ok) {
    const err = new Error([body.error || `Proxy returned HTTP ${res.status}`, body.hint].filter(Boolean).join(' — '));
    err.status = res.status;
    err.hint = body.hint || '';
    throw err;
  }
  return body;
}

/* ---------------- render ---------------- */

function renderState(next) {
  state = next;
  const idle = !next || next.status === 'idle';

  $('recBtn').classList.toggle('recording', next?.status === 'recording');
  $('recBtn').disabled = next?.status === 'processing';
  $('recLabel').textContent = next?.status === 'recording' ? 'Stop recording' : 'Start recording';

  if (idle) {
    $('timer').textContent = '0:00';
    setStatus('Ready.', '');
    return;
  }

  if (next.status === 'recording') {
    tick();
    setStatus(next.source === 'tab' ? 'Recording tab audio…' : 'Recording microphone…', 'busy');
    return;
  }

  if (next.status === 'processing') {
    const step = { finalizing: 'Finishing audio…', converting: 'Converting to WAV…', transcribing: 'Transcribing with Cohere…' }[next.step] || 'Working…';
    $('timer').textContent = next.startedAt ? mmss((Date.now() - next.startedAt) / 1000) : '';
    setStatus(step, 'busy');
    return;
  }

  if (next.status === 'error') {
    $('timer').textContent = '';
    setStatus(next.error || 'Something went wrong.', 'error');
    return;
  }

  if (next.status === 'done' && next.result) {
    $('timer').textContent = '';
    applyResult(next.result, next.audioUrl || null);
    const words = next.result.text?.split(/\s+/).filter(Boolean).length ?? 0;
    setStatus(`Done · ${words} words · ${seconds(next.result.elapsedMs)}`, 'ok');
  }
}

function showError({ message, hint, retryable }) {
  setStatus(message, 'error');

  const docsUrl = `${settings.proxyUrl.replace(/\/+$/, '')}/docs#troubleshooting`;
  const existing = document.getElementById('errorHint');
  if (existing) existing.remove();

  const hintEl = document.createElement('p');
  hintEl.id = 'errorHint';
  hintEl.className = 'hint';
  hintEl.style.marginTop = '6px';
  hintEl.innerHTML = `${hint} <a href="#" id="errorDocsLink">troubleshooting</a>`;
  $('result').insertAdjacentElement('afterend', hintEl);

  document.getElementById('errorDocsLink').addEventListener('click', (e) => {
    e.preventDefault();
    chrome.tabs.create({ url: docsUrl });
    window.close();
  });

  if (/token/i.test(`${message} ${hint}`)) {
    $('settingsBtn').click();
  }
}

function applyResult(result, audioUrl, reference = null) {
  current = result;
  if (reference) current.reference = reference;

  const existing = document.getElementById('errorHint');
  if (existing) existing.remove();

  $('result').hidden = false;

  const player = $('player');
  if (audioUrl) {
    player.src = audioUrl;
    player.hidden = false;
  } else {
    player.removeAttribute('src');
    player.hidden = true;
  }

  const chips = [
    result.model?.includes('nano') ? 'Nano 450M' : 'Transcribe 2 · 2B',
    result.language === 'auto' ? 'auto-detected' : languageName(result.language),
    settings.transcriptMode === 'clean' ? 'clean' : 'verbatim',
  ];
  if (result.duration) chips.push(`${mmss(result.duration)} audio`);
  if (result.words?.length) chips.push(`${result.words.length.toLocaleString()} words`);
  if (result.chunks > 1) chips.push(`${result.chunks} chunks`);
  if (result.elapsedMs) chips.push(seconds(result.elapsedMs));

  $('meta').replaceChildren(...chips.map((text, i) => {
    const el = document.createElement('span');
    el.className = i === 0 ? 'chip accent' : 'chip';
    el.textContent = text;
    return el;
  }));

  $('wordToggleWrap').hidden = !result.words?.length;
  $('showWords').checked = Boolean(result.words?.length);
  renderTranscript();
  result?.text && ($('result').scrollIntoView({ block: 'nearest' }));
}

function renderTranscript() {
  if (!current) return;
  const useWords = Boolean(current.words?.length) && $('showWords').checked;

  $('words').hidden = !useWords;
  $('text').hidden = useWords;

  if (useWords) {
    const frag = document.createDocumentFragment();
    current.words.forEach((w, i) => {
      const btn = document.createElement('button');
      btn.className = 'word';
      btn.type = 'button';
      btn.dataset.index = String(i);
      btn.title = `${w.start.toFixed(2)}s → ${w.end.toFixed(2)}s`;
      btn.textContent = w.word;
      btn.addEventListener('click', () => seekToWord(i));
      frag.append(btn, ' ');
    });
    $('words').replaceChildren(frag);
    activeWordIndex = -1;
  } else {
    $('text').textContent = current.text ?? '';
  }

  const chars = (current.text ?? '').length;
  $('charCount').textContent = `${chars.toLocaleString()} chars`;

  renderReferenceDiff();
}

function renderReferenceDiff() {
  const block = $('reference');
  const refText = current?.reference;  // attached by handleFile when a sample is used
  if (!refText || !current) {
    block.hidden = true;
    return;
  }

  const diff = diffWords(refText, current.text ?? '');
  const container = $('referenceDiff');
  container.replaceChildren();

  diff.reference.forEach((word, i) => {
    if (i && diff.spaced) container.append(' ');
    const span = document.createElement('span');
    span.className = word.matched ? 'hit' : 'miss';
    span.textContent = word.text;
    span.title = word.matched ? 'matched' : 'missing from the transcript';
    container.append(span);
  });

  $('referenceScore').textContent = `${diff.accuracy}% matched`;

  const extra = $('referenceExtra');
  if (diff.extra.length) {
    const shown = diff.extra.slice(0, 12).join(diff.spaced ? ', ' : '');
    extra.textContent = `Heard but not in the reference: ${shown}${diff.extra.length > 12 ? ` +${diff.extra.length - 12} more` : ''}`;
    extra.hidden = false;
  } else {
    extra.hidden = true;
    extra.textContent = '';
  }

  block.hidden = false;
}

function seekToWord(index) {
  const word = current?.words?.[index];
  if (!word) return;
  markWord(index);

  const player = $('player');
  if (player.src) {
    player.currentTime = word.start;
    player.play().catch(() => {});
  }
}

function highlightWord() {
  const words = current?.words;
  if (!words?.length || $('words').hidden) return;
  const t = $('player').currentTime || 0;

  let lo = 0;
  let hi = words.length - 1;
  let found = -1;
  while (lo <= hi) {
    const mid = (lo + hi) >> 1;
    if (words[mid].start <= t) { found = mid; lo = mid + 1; } else { hi = mid - 1; }
  }
  if (words[found] && t > words[found].end + 0.4) found = -1;
  if (found !== activeWordIndex) markWord(found);
}

function markWord(index) {
  const container = $('words');
  container.querySelector('.word.active')?.classList.remove('active');
  activeWordIndex = index;
  if (index < 0) return;
  const el = container.querySelector(`.word[data-index="${index}"]`);
  el?.classList.add('active');
  el?.scrollIntoView({ block: 'nearest', inline: 'nearest' });
}

/* ---------------- exports ---------------- */

async function copyTranscript() {
  if (!current) return;
  try {
    await navigator.clipboard.writeText(current.text ?? '');
    flashStatus('Copied transcript to clipboard.', 'ok');
  } catch {
    setStatus('Clipboard blocked by the browser.', 'error');
  }
}

function download(kind) {
  if (!current) return;

  let content;
  let mime = 'text/plain;charset=utf-8';

  if (kind === 'json') {
    content = JSON.stringify(current, null, 2);
    mime = 'application/json';
  } else if (kind === 'srt' || kind === 'vtt') {
    if (!current.words?.length) return setStatus('No word timestamps in this result.', 'error');
    content = kind === 'srt' ? toSrt(current.words) : toVtt(current.words);
    mime = 'text/vtt;charset=utf-8';
  } else {
    content = `${current.text ?? ''}\n`;
  }

  const blob = new Blob([content], { type: mime });
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = `${exportBase}.${kind}`;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 5000);
}

/* ---------------- small helpers ---------------- */

function tick() {
  if (state?.status !== 'recording' || !state.startedAt) return;
  $('timer').textContent = mmss((Date.now() - state.startedAt) / 1000);
}

function setActive(container, attr, value) {
  container.querySelectorAll(`button[data-${attr}]`).forEach((btn) => {
    btn.classList.toggle('active', btn.dataset[attr] === value);
  });
}

function setStatus(message, tone) {
  const el = $('status');
  el.textContent = message;
  el.className = `status${tone ? ` ${tone}` : ''}`;
}

function flashStatus(message, tone) {
  const previous = $('status').textContent;
  setStatus(message, tone);
  setTimeout(() => {
    if ($('status').textContent === message) setStatus(previous, '');
  }, 1800);
}

function setHealth(message, tone) {
  const el = $('health');
  el.textContent = message;
  el.className = `health${tone ? ` ${tone}` : ''}`;
}

function languageName(code) {
  const names = {
    en: 'English', ar: 'Arabic', fr: 'French', de: 'German', it: 'Italian', es: 'Spanish',
    pt: 'Portuguese', el: 'Greek', nl: 'Dutch', pl: 'Polish', zh: 'Mandarin', ja: 'Japanese',
    ko: 'Korean', vi: 'Vietnamese',
  };
  return names[code] ? `${names[code]} (${code})` : code;
}

function seconds(ms) {
  if (!ms) return '—';
  return ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(1)} s`;
}

function megabytes(bytes) {
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}
