import { mmss, toSrt, toVtt } from '/assets/subtitles.js';

const $ = (id) => document.getElementById(id);
const MAX_BYTES = 25 * 1024 * 1024;

const state = { file: null, result: null, audioUrl: null, startedAt: 0, timer: null, activeWord: -1 };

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

function pick(file) {
  if (!file) return;

  const isWav = /\.wav$/i.test(file.name) || file.type === 'audio/wav';
  if (file.size > MAX_BYTES && !isWav) {
    state.file = null;
    $('submit').disabled = true;
    return setStatus('Over 25 MB — use a WAV (split automatically) or compress to FLAC/MP3.', 'error');
  }

  state.file = file;
  drop.classList.add('has-file');
  $('dropTitle').textContent = file.name;
  $('dropSub').textContent = `${mb(file.size)} · ${file.type || 'audio'} · click to replace`;
  $('submit').disabled = false;
  setStatus('Ready to transcribe.', '');
}

/* ---------- submit ---------- */

$('form').addEventListener('submit', async (e) => {
  e.preventDefault();
  if (!state.file) return;

  const key = $('key').value.trim();
  if (!key && !health.keyConfigured) {
    $('creds').open = true;
    $('key').focus();
    return setStatus('Add a Cohere API key (or configure one on the proxy).', 'error');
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

  $('submit').disabled = true;
  $('reset').hidden = true;
  state.startedAt = Date.now();
  setStatus('Uploading…', 'busy');
  state.timer = setInterval(() => {
    setStatus(`Transcribing · ${mmss((Date.now() - state.startedAt) / 1000)}`, 'busy');
  }, 500);

  try {
    const res = await fetch(`/api/transcribe?${query}`, {
      method: 'POST',
      headers,
      body: state.file,
    });
    const body = await res.json().catch(() => ({}));

    if (!res.ok) {
      throw new Error([body.error || `Proxy returned HTTP ${res.status}`, body.hint].filter(Boolean).join(' — '));
    }

    render(body);
    setStatus(`Done · ${(body.text ?? '').split(/\s+/).filter(Boolean).length} words · ${secs(body.elapsedMs)}`, 'ok');
    $('reset').hidden = false;
    $('result').scrollIntoView({ block: 'nearest', behavior: 'smooth' });
  } catch (err) {
    setStatus(err.message, 'error');
    if (/token/i.test(err.message)) { $('creds').open = true; $('token').focus(); }
  } finally {
    clearInterval(state.timer);
    $('submit').disabled = false;
  }
});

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
    result.model?.includes('nano') ? 'Nano · 450M' : 'Transcribe 2 · 2B',
    result.language === 'auto' ? 'auto-detected' : langName(result.language),
    document.querySelector('input[name="mode"]:checked').value,
  ];
  if (result.duration) chips.push(`${mmss(result.duration)} audio`);
  if (result.words?.length) chips.push(`${result.words.length.toLocaleString()} words`);
  if (result.chunks > 1) chips.push(`${result.chunks} chunks`);
  if (result.elapsedMs) chips.push(secs(result.elapsedMs));

  $('meta').innerHTML = chips
    .map((text, i) => `<span class="chip${i === 0 ? ' accent' : ''}">${escapeHtml(text)}</span>`)
    .join('');

  renderWords();
  $('count').textContent = `${(result.text ?? '').length.toLocaleString()} chars`;
}

function renderWords() {
  const result = state.result;
  const container = $('words');

  if (!result?.words?.length) {
    container.className = 'plain';
    container.textContent = result?.text ?? '';
    return;
  }

  container.className = 'words';
  container.replaceChildren();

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
    container.append(btn, ' ');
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
    content = JSON.stringify(result, null, 2);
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
  $('result').hidden = true;
  $('player').removeAttribute('src');
  $('submit').disabled = true;
  $('reset').hidden = true;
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

function mb(bytes) {
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

function secs(ms) {
  return !ms ? '—' : ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(1)} s`;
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
