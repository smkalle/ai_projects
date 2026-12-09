/**
 * Offscreen recorder.
 *
 * Lives outside the popup so a recording survives the popup closing. Captures
 * mic or tab audio, converts it to 16 kHz mono WAV (Cohere does not accept
 * WebM), then posts it to the local proxy.
 */
import { encodeWavPcm16 } from './lib/wav-encode.js';

const STATE_KEY = 'state';
const MAX_RECORD_MS = 30 * 60 * 1000;
const TARGET_RATE = 16000;

let recorder = null;
let stream = null;
let audioCtx = null;
let timer = null;
let chunks = [];
let startedAt = 0;
let source = 'mic';
let stopping = false;

chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
  if (msg?.target !== 'offscreen' || msg.type !== 'rec') return undefined;

  if (msg.action === 'start') {
    start(msg).then(sendResponse).catch(async (err) => {
      await setState({ status: 'error', error: friendly(err), at: Date.now() });
      sendResponse({ ok: false, error: friendly(err) });
    });
    return true;
  }

  if (msg.action === 'stop') {
    stop().then(sendResponse).catch((err) => sendResponse({ ok: false, error: friendly(err) }));
    return true;
  }
  return undefined;
});

async function start({ source: kind, streamId }) {
  if (recorder) throw new Error('Already recording');

  source = kind === 'tab' ? 'tab' : 'mic';
  stream = source === 'tab' ? await tabStream(streamId) : await micStream();

  // Capturing a tab mutes it for the user; route the audio back to the speakers.
  if (source === 'tab') {
    audioCtx = new AudioContext();
    await audioCtx.resume().catch(() => {});
    audioCtx.createMediaStreamSource(stream).connect(audioCtx.destination);
  }

  chunks = [];
  recorder = new MediaRecorder(stream, pickMime());
  recorder.ondataavailable = (e) => {
    if (e.data && e.data.size > 0) chunks.push(e.data);
  };
  recorder.onstop = () => { void finish(); };
  recorder.start(1000);

  startedAt = Date.now();
  stopping = false;
  await setState({ status: 'recording', startedAt, source, at: Date.now() });

  clearTimeout(timer);
  timer = setTimeout(() => { void stop(); }, MAX_RECORD_MS);

  return { ok: true, startedAt };
}

async function stop() {
  if (!recorder || stopping) return { ok: false, error: 'Not recording' };
  stopping = true;
  clearTimeout(timer);
  await setState({ status: 'processing', startedAt, source, step: 'finalizing', at: Date.now() });
  recorder.stop(); // finish() is called from onstop
  return { ok: true };
}

async function finish() {
  const mime = recorder?.mimeType || 'audio/webm';
  const blob = new Blob(chunks, { type: mime });
  stopTracks();

  try {
    await setState({ status: 'processing', startedAt, source, step: 'converting', at: Date.now() });
    const wav = await toWav(blob);
    const settings = await getSettings();

    await setState({ status: 'processing', startedAt, source, step: 'transcribing', bytes: wav.size, at: Date.now() });
    const result = await upload(wav, settings, 'recording.wav');

    await setState({
      status: 'done',
      startedAt: null,
      source,
      result,
      audioUrl: URL.createObjectURL(wav),
      at: Date.now(),
    });
  } catch (err) {
    await setState({ status: 'error', error: friendly(err), at: Date.now() });
  } finally {
    recorder = null;
    chunks = [];
  }
}

async function upload(wav, settings, filename) {
  const params = new URLSearchParams({
    model: settings.model,
    language: settings.language,
    transcript_mode: settings.transcriptMode,
    timestamps: '1',
    filename,
  });

  const base = String(settings.proxyUrl || '').replace(/\/+$/, '');
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 15 * 60 * 1000);

  let res;
  try {
    res = await fetch(`${base}/api/transcribe?${params}`, {
      method: 'POST',
      headers: {
        'Content-Type': 'audio/wav',
        ...(settings.apiKey ? { 'X-Cohere-Key': settings.apiKey } : {}),
        ...(settings.proxyToken ? { Authorization: `Bearer ${settings.proxyToken}` } : {}),
      },
      body: wav,
      signal: controller.signal,
    });
  } catch (err) {
    throw new Error(
      err.name === 'AbortError'
        ? 'Transcription timed out after 15 minutes'
        : `Cannot reach the proxy at ${base}. Is \`npm start\` running?`,
    );
  } finally {
    clearTimeout(timeout);
  }

  const body = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error([body.error || `Proxy returned HTTP ${res.status}`, body.hint].filter(Boolean).join(' — '));
  }
  return body;
}

/** Decode whatever MediaRecorder produced, downmix to mono, resample to 16 kHz. */
async function toWav(blob) {
  const bytes = await blob.arrayBuffer();
  const decodeCtx = new AudioContext();
  let decoded;
  try {
    decoded = await decodeCtx.decodeAudioData(bytes);
  } finally {
    await decodeCtx.close().catch(() => {});
  }

  const length = Math.max(1, Math.ceil(decoded.duration * TARGET_RATE));
  const offline = new OfflineAudioContext(1, length, TARGET_RATE);
  const node = offline.createBufferSource();
  node.buffer = decoded;
  node.connect(offline.destination);
  node.start();

  const rendered = await offline.startRendering();
  return encodeWavPcm16(rendered.getChannelData(0), TARGET_RATE);
}

function pickMime() {
  const candidates = ['audio/webm;codecs=opus', 'audio/ogg;codecs=opus', 'audio/webm'];
  return candidates.find((type) => MediaRecorder.isTypeSupported(type)) || '';
}

async function micStream() {
  try {
    return await navigator.mediaDevices.getUserMedia({
      audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
    });
  } catch (err) {
    throw new Error(`Microphone unavailable: ${err.message}`);
  }
}

async function tabStream(streamId) {
  if (!streamId) throw new Error('No tab stream id — click Record from the popup again');
  return navigator.mediaDevices.getUserMedia({
    audio: {
      mandatory: { chromeMediaSource: 'tab', chromeMediaSourceId: streamId },
    },
    video: false,
  });
}

function stopTracks() {
  for (const track of stream?.getTracks() ?? []) track.stop();
  stream = null;
  audioCtx?.close().catch(() => {});
  audioCtx = null;
}

async function getSettings() {
  const stored = await chrome.storage.local.get({
    proxyUrl: 'http://127.0.0.1:8787',
    apiKey: '',
    proxyToken: '',
    model: 'cohere-transcribe-2.0',
    language: 'auto',
    transcriptMode: 'verbatim',
  });
  return stored;
}

function setState(state) {
  return chrome.storage.session.set({ [STATE_KEY]: state });
}

function friendly(err) {
  if (err?.name === 'NotAllowedError') return 'Permission denied. Allow microphone or tab audio access and try again.';
  if (err?.name === 'NotFoundError') return 'No microphone found.';
  return err?.message || String(err);
}
