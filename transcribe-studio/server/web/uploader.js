import { diffWords, mmss, toSrt, toVtt, wordAccuracy } from '/assets/subtitles.js';
import { describeError } from '/assets/errors.js';

const $ = (id) => document.getElementById(id);
const MAX_BYTES = 25 * 1024 * 1024;
const REQUEST_LIMIT_MS = 20 * 60 * 1000;
const DOCS_URL = '/docs#troubleshooting';

const state = {
  file: null, result: null, audioUrl: null, startedAt: 0, timer: null,
  activeWord: -1, reference: null, controller: null, cancelReason: '',
};

/* ---------- credentials from the URL ---------- */

const rawParams = location.hash.length > 1 ? location.hash.slice(1) : location.search.slice(1);
const params = new URLSearchParams(rawParams);

// `?key=…` also travels in the request line and the browser history; `#key=…`
// never leaves the page. Remember which one we got so we can say so.
const keyFromQuery = !location.hash && params.has('key');

const prefill = {
  key: params.get('key') || '',
  token: params.get('token') || '',
  model: params.get('model') || 'cohere-transcribe-2.0',
  language: params.get('language') || 'auto',
  mode: params.get('mode') === 'clean' ? 'clean' : 'verbatim',
  sample: params.get('sample') || '',
};

// Get the secret out of the address bar and out of history straight away.
if (location.hash || location.search) {
  history.replaceState(null, '', location.pathname);
}

$('key').value = prefill.key;
$('token').value = prefill.token;
if ($('model').querySelector(`option[value="${prefill.model}"]`)) $('model').value = prefill.model;
if ($('language').querySelector(`option[value="${prefill.language}"]`)) $('language').value = prefill.language;
document.querySelectorAll('input[name="mode"]').forEach((el) => {
  el.checked = el.value === prefill.mode;
});
if (prefill.key || prefill.token) $('creds').open = true;

if (keyFromQuery && prefill.key) {
  const hint = document.querySelector('.creds .hint');
  hint.innerHTML += ' <strong>This key arrived in <code>?key=</code>, so it is in your browser history and may be in server logs — share <code>#key=…</code> links instead.</strong>';
}

/* ---------- health ---------- */

let health = { keyConfigured: false, authRequired: false, authOk: true };

async function checkHealth() {
  try {
    const res = await fetch('/health', {
      headers: $('token').value.trim() ? { Authorization: `Bearer ${$('token').value.trim()}` } : {},
    });
    health = await res.json();
  } catch {
    health = { keyConfigured: false, authRequired: false, authOk: true, offline: true };
  }
  renderPills();
}

function renderPills() {
  const pills = [];
  pills.push(`<span class="pill ${health.offline ? 'warn' : 'ok'}">${health.offline ? 'offline' : 'online'}</span>`);
  pills.push(`<span class="pill">${health.keyConfigured ? 'key on server' : 'key from you'}</span>`);

  if (health.authRequired) {
    const hasToken = Boolean($('token').value.trim());
    const label = !hasToken ? 'token required' : health.authOk ? 'token ok' : 'token rejected';
    pills.push(`<span class="pill ${hasToken && health.authOk ? 'ok' : 'warn'}">${label}</span>`);
  } else {
    pills.push('<span class="pill">no token needed</span>');
  }

  $('pills').innerHTML = pills.join('');
}

$('token').addEventListener('change', checkHealth);
checkHealth();

/* ---------- file selection ---------- */

const drop = $('drop');
$('file').addEventListener('change', (e) => { pick(e.target.files?.[0]); e.target.value = ''; });

['dragenter', 'dragover'].forEach((type) => drop.addEventListener(type, (e) => {
  e.preventDefault();
  drop.classList.add('over');
}));
['dragleave', 'drop'].forEach((type) => drop.addEventListener(type, (e) => {
  e.preventDefault();
  drop.classList.remove('over');
}));
drop.addEventListener('drop', (e) => pick(e.dataTransfer?.files?.[0]));

function pick(file, { reference = null, sample = null } = {}) {
  if (!file) return;

  const isWav = /\.wav$/i.test(file.name) || file.type === 'audio/wav';
  if (file.size > MAX_BYTES && !isWav) {
    state.file = null;
    $('submit').disabled = true;
    return setStatus('Over 25 MB — use a WAV (split automatically) or compress to FLAC/MP3.', 'error');
  }

  state.file = file;
  state.reference = reference;
  drop.classList.add('has-file');
  $('dropTitle').textContent = sample ? `${sample.label} · ${file.name}` : file.name;
  $('dropSub').textContent = `${mb(file.size)} · ${file.type || 'audio'}${sample ? ` · ${sample.note}` : ''} · click to replace`;
  $('submit').disabled = false;
  $('reference').hidden = true;
  $('retry').hidden = true;
  clearNotice();
  setStatus('Ready to transcribe.', '');
}

/* ---------- bundled samples (CC0, from Kaggle) ---------- */

let sampleIndex = null;

async function loadSamples() {
  try {
    const res = await fetch('/assets/samples/index.json');
    if (!res.ok) return;
    sampleIndex = await res.json();
  } catch {
    return;
  }

  const list = $('sampleList');
  list.replaceChildren();

  for (const sample of sampleIndex.samples ?? []) {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'sample';
    btn.dataset.sample = sample.id;
    btn.innerHTML = `<strong>${escapeHtml(sample.label)}</strong><span>${escapeHtml(sample.note)}</span>`;
    btn.addEventListener('click', () => useSample(sample));
    list.append(btn);
  }

  if (sampleIndex.samples?.length) $('samples').hidden = false;

  const sources = sampleIndex.sources ?? [];
  $('sampleSource').innerHTML = sources.length
    ? `Test clips: ${sources.map((s) => `<a href="${escapeHtml(s.source)}" target="_blank" rel="noreferrer">${escapeHtml(s.dataset)}</a> · ${escapeHtml(s.license)}`).join(' · ')} · 16 kHz mono MP3`
    : '';

  const wanted = prefill.sample || params.get('sample');
  if (wanted) {
    const sample = sampleIndex.samples.find((s) => s.id === wanted);
    if (sample) useSample(sample, { autostart: true });
  }
}

async function useSample(sample, { autostart = false } = {}) {
  const buttons = $('sampleList').querySelectorAll('button');
  buttons.forEach((b) => { b.disabled = true; });

  try {
    setStatus(`Loading ${sample.label.toLowerCase()}…`, 'busy');
    const res = await fetch(`/assets/samples/${sample.file}`);
    if (!res.ok) throw new Error(`Could not load the sample (HTTP ${res.status})`);

    const blob = await res.blob();
    const file = new File([blob], sample.file, { type: 'audio/mpeg' });

    // Japanese samples should be transcribed as Japanese, not auto-detected.
    if (sample.language && $('language').querySelector(`option[value="${sample.language}"]`)) {
      $('language').value = sample.language;
    }

    pick(file, { reference: sample.reference, sample });

    if (autostart || $('key').value.trim() || health.keyConfigured) {
      await start();
    } else {
      setStatus('Sample loaded — add a Cohere API key, then press Transcribe.', '');
      $('creds').open = true;
    }
  } catch (err) {
    setStatus(err.message, 'error');
  } finally {
    buttons.forEach((b) => { b.disabled = false; });
  }
}

loadSamples();

/* ---------- submit ---------- */

$('form').addEventListener('submit', (e) => {
  e.preventDefault();
  start();
});

$('cancel').addEventListener('click', () => {
  if (!state.controller) return;
  state.cancelReason = 'user';
  state.controller.abort();
  setStatus('Cancelling…', 'busy');
});

$('retry').addEventListener('click', () => start());

async function start() {
  if (!state.file || state.controller) return;

  const key = $('key').value.trim();
  if (!key && !health.keyConfigured) {
    $('creds').open = true;
    $('key').focus();
    return showError({
      message: 'Add a Cohere API key.',
      hint: 'Paste a key in Credentials, or configure one on the proxy.',
      retryable: false,
    });
  }

  const token = $('token').value.trim();
  const query = new URLSearchParams({
    model: $('model').value,
    language: $('language').value,
    transcript_mode: document.querySelector('input[name="mode"]:checked').value,
    timestamps: $('timestamps').checked ? '1' : '0',
    filename: state.file.name,
  });

  const headers = { 'Content-Type': state.file.type || 'application/octet-stream' };
  if (key) headers['X-Cohere-Key'] = key;
  if (token) headers.Authorization = `Bearer ${token}`;

  const controller = new AbortController();
  state.controller = controller;
  state.cancelReason = '';

  $('form').setAttribute('aria-busy', 'true');
  $('submit').disabled = true;
  $('reset').hidden = true;
  $('retry').hidden = true;
  $('cancel').hidden = false;
  clearNotice();
  state.startedAt = Date.now();
  setStatus('Uploading…', 'busy');
  state.timer = setInterval(() => {
    setStatus(`Transcribing · ${mmss((Date.now() - state.startedAt) / 1000)}`, 'busy');
  }, 500);

  // A wedged connection should not spin forever; 20 minutes covers several
  // server-side chunks. Cancel is available for everything shorter.
  const limit = setTimeout(() => {
    state.cancelReason = 'timeout';
    controller.abort();
  }, REQUEST_LIMIT_MS);

  try {
    const res = await fetch(`/api/transcribe?${query}`, {
      method: 'POST',
      headers,
      body: state.file,
      signal: controller.signal,
    });
    const body = await res.json().catch(() => ({}));

    if (!res.ok) {
      const err = new Error([body.error || `Proxy returned HTTP ${res.status}`, body.hint].filter(Boolean).join(' — '));
      err.status = res.status;
      err.hint = body.hint || '';
      throw err;
    }

    render(body);
    const units = countUnits(body.text);
    setStatus(`Done · ${units.n.toLocaleString()} ${units.unit} · ${secs(body.elapsedMs)}`, 'ok');
    clearNotice();
    $('reset').hidden = false;
    $('result').focus({ preventScroll: true });
    $('result').scrollIntoView({ block: 'nearest', behavior: 'smooth' });
  } catch (err) {
    if (state.cancelReason === 'user') {
      setStatus('Cancelled. The file is still loaded.', '');
      clearNotice();
    } else if (state.cancelReason === 'timeout') {
      showError({
        message: `Gave up after ${REQUEST_LIMIT_MS / 60000} minutes.`,
        hint: 'Split very long audio, or try again when the connection is stable.',
        retryable: true,
      });
    } else {
      showError(describeError(err));
    }
  } finally {
    clearTimeout(limit);
    clearInterval(state.timer);
    state.controller = null;
    $('form').removeAttribute('aria-busy');
    $('submit').disabled = false;
    if (document.activeElement === $('cancel')) $('submit').focus();
    $('cancel').hidden = true;
  }
}

/* ---------- result ---------- */

function render(result) {
  state.result = result;
  $('result').hidden = false;

  const player = $('player');
  if (state.audioUrl) URL.revokeObjectURL(state.audioUrl);
  state.audioUrl = URL.createObjectURL(state.file);
  player.src = state.audioUrl;
  player.hidden = false;

  const chips = [
    { text: result.model?.includes('nano') ? 'Nano · 450M' : 'Transcribe 2 · 2B', cls: 'accent' },
    { text: result.language === 'auto' ? 'auto-detected' : langName(result.language) },
    { text: document.querySelector('input[name="mode"]:checked').value },
  ];
  if (result.duration) chips.push({ text: `${mmss(result.duration)} audio` });
  const units = countUnits(result.text);
  if (units.n) chips.push({ text: `${units.n.toLocaleString()} ${units.unit}` });
  if (result.chunks > 1) chips.push({ text: `${result.chunks} chunks` });
  if (result.elapsedMs) chips.push({ text: secs(result.elapsedMs) });

  if (state.reference) {
    const pct = wordAccuracy(state.reference, result.text);
    chips.push({
      text: `${pct}% of reference`,
      cls: pct >= 90 ? 'good' : pct >= 70 ? 'warn' : 'bad',
    });
  }

  $('meta').innerHTML = chips
    .map(({ text, cls }) => `<span class="chip${cls ? ` ${cls}` : ''}">${escapeHtml(text)}</span>`)
    .join('');

  renderWords();
  renderReference();
  $('count').textContent = `${units.n.toLocaleString()} ${units.unit}`;
}

function renderReference() {
  const block = $('reference');
  if (!state.reference) {
    block.hidden = true;
    return;
  }

  const diff = diffWords(state.reference, state.result?.text ?? '');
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

function renderWords() {
  const result = state.result;
  const container = $('words');

  if (!result?.words?.length) {
    container.className = 'plain';
    container.textContent = result?.text ?? '';
    return;
  }

  container.className = `words${['ja', 'zh'].includes(result.language) ? ' unspaced' : ''}`;
  container.replaceChildren();
  const spacedWords = !['ja', 'zh'].includes(result.language);

  result.words.forEach((word, i) => {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'word';
    btn.dataset.index = String(i);
    btn.title = `${word.start.toFixed(2)}s → ${word.end.toFixed(2)}s`;
    btn.textContent = word.word;
    btn.addEventListener('click', () => {
      const player = $('player');
      markWord(i);
      if (player.src) {
        player.currentTime = word.start;
        player.play().catch(() => {});
      }
    });
    container.append(btn, spacedWords ? ' ' : '');
  });
}

function markWord(index) {
  $('words').querySelector('.word.active')?.classList.remove('active');
  state.activeWord = index;
  $('words').querySelector(`.word[data-index="${index}"]`)?.classList.add('active');
}

$('player').addEventListener('timeupdate', () => {
  const words = state.result?.words;
  if (!words?.length) return;
  const t = $('player').currentTime;
  let lo = 0;
  let hi = words.length - 1;
  let found = -1;
  while (lo <= hi) {
    const mid = (lo + hi) >> 1;
    if (words[mid].start <= t) { found = mid; lo = mid + 1; } else { hi = mid - 1; }
  }
  if (words[found] && t > words[found].end + 0.4) found = -1;
  if (found !== state.activeWord) markWord(found);
});

/* ---------- exports ---------- */

$('copy').addEventListener('click', async () => {
  if (!state.result) return;
  try {
    await navigator.clipboard.writeText(state.result.text ?? '');
    setStatus('Copied transcript.', 'ok');
  } catch {
    setStatus('Clipboard blocked by the browser.', 'error');
  }
});

document.querySelectorAll('[data-dl]').forEach((btn) => {
  btn.addEventListener('click', () => download(btn.dataset.dl));
});

function download(kind) {
  const result = state.result;
  if (!result) return;

  let content = `${result.text ?? ''}\n`;
  let mime = 'text/plain;charset=utf-8';

  if (kind === 'json') {
    content = JSON.stringify(state.reference ? { ...result, reference: state.reference } : result, null, 2);
    mime = 'application/json';
  } else if (kind === 'srt' || kind === 'vtt') {
    if (!result.words?.length) return setStatus('This result has no word timestamps.', 'error');
    content = kind === 'srt' ? toSrt(result.words) : toVtt(result.words);
    mime = 'text/vtt;charset=utf-8';
  }

  const base = (state.file?.name || 'transcript').replace(/\.[^.]+$/, '');
  const url = URL.createObjectURL(new Blob([content], { type: mime }));
  const link = document.createElement('a');
  link.href = url;
  link.download = `${base}.${kind}`;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 5000);
}

$('reset').addEventListener('click', () => {
  if (state.audioUrl) URL.revokeObjectURL(state.audioUrl);
  state.file = null;
  state.result = null;
  state.audioUrl = null;
  state.reference = null;
  $('result').hidden = true;
  $('reference').hidden = true;
  $('player').removeAttribute('src');
  $('submit').disabled = true;
  $('reset').hidden = true;
  $('retry').hidden = true;
  clearNotice();
  drop.classList.remove('has-file');
  $('dropTitle').textContent = 'Drop an audio file, or click to browse';
  $('dropSub').textContent = 'WAV · MP3 · FLAC · OGG · up to 25 MB (longer WAVs are split automatically)';
  setStatus('Ready.', '');
});

/* ---------- helpers ---------- */

function setStatus(message, tone) {
  const el = $('status');
  el.textContent = message;
  el.className = `status${tone ? ` ${tone}` : ''}`;
}

function clearNotice() {
  const hint = $('statusHint');
  hint.replaceChildren();
  hint.hidden = true;
}

/** Show an actionable failure: what happened, what to do, where to read. */
function showError({ message, hint, retryable }) {
  setStatus(message, 'error');

  const el = $('statusHint');
  const link = document.createElement('a');
  link.href = DOCS_URL;
  link.textContent = 'troubleshooting';
  el.replaceChildren(document.createTextNode(`${hint} `), link, document.createTextNode(' →'));
  el.hidden = false;

  $('retry').hidden = !retryable;
  if (/token/i.test(`${message} ${hint}`)) {
    $('creds').open = true;
    ($('token').value ? $('submit') : $('token')).focus();
  }
}

function mb(bytes) {
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

function secs(ms) {
  return !ms ? '—' : ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(1)} s`;
}

/**
 * Count what a reader would call a unit: words for spaced scripts, characters
 * for Japanese/Chinese, which have no spaces to count.
 */
function countUnits(text) {
  const value = String(text ?? '').trim();
  if (!value) return { n: 0, unit: 'words' };

  const compact = value.replace(/\s+/g, '');
  const cjk = compact.match(/[\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}]/gu)?.length ?? 0;
  if (cjk && cjk / compact.length >= 0.2) {
    return { n: [...compact].length, unit: 'characters' };
  }

  return { n: value.split(/\s+/).filter(Boolean).length, unit: 'words' };
}

function langName(code) {
  const names = {
    en: 'English', ar: 'Arabic', fr: 'French', de: 'German', it: 'Italian', es: 'Spanish',
    pt: 'Portuguese', el: 'Greek', nl: 'Dutch', pl: 'Polish', zh: 'Mandarin', ja: 'Japanese',
    ko: 'Korean', vi: 'Vietnamese',
  };
  return names[code] ? `${names[code]} (${code})` : code;
}

function escapeHtml(text) {
  return String(text).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}
