# Transcribe Studio

A Chrome extension + tiny local proxy that turns **Cohere Transcribe 2** into a usable desktop transcription tool: record a browser tab or your microphone, or drop an audio file, and get a transcript with **word-level timestamps**, **automatic language detection**, and **verbatim/clean** output — exportable as TXT, SRT, VTT or JSON.

> Not affiliated with Cohere. Built on the public [Audio Transcriptions API](https://docs.cohere.com/docs/transcribe) and the Apache 2.0 `cohere-transcribe-2.0` weights.

```
┌────────────────────────┐        raw audio        ┌──────────────────┐       multipart        ┌─────────────────┐
│  Chrome extension      │ ──────────────────────► │  Local proxy     │ ─────────────────────► │  Cohere         │
│  popup + offscreen     │   POST /api/transcribe  │  Node, 0 deps    │  25 MB / chunk         │  Transcribe 2   │
│  mic · tab · file      │ ◄────────────────────── │  key stays here  │ ◄───────────────────── │  API            │
└────────────────────────┘  words + timestamps     └──────────────────┘   text + word times    └─────────────────┘
```

<p align="center">
  <img src="docs/popup-transcript.png" width="350" alt="Transcript view: model/language controls, word-timestamped transcript, audio player and TXT/SRT/VTT/JSON exports">
  <img src="docs/popup-recording.png" width="350" alt="Recording the current tab, with the red recording indicator and live timer">
</p>

## Why a proxy?

A browser extension has no safe place to keep an API key — anything shipped in the package is readable. The proxy holds the key in an environment variable, adds CORS, validates parameters, and splits oversized recordings. It is ~200 lines of Node with **zero npm dependencies**.

## Features

| | |
| --- | --- |
| **Record a tab** | Captures the audio of the current tab (meetings, videos, calls) and keeps playing it to your speakers while recording. |
| **Record the mic** | Background capture in an offscreen document, so the popup can close and the recording continues. |
| **Drop a file** | WAV, MP3, MPEG/MPGA, FLAC, OGG. |
| **Word-level timestamps** | Rendered as clickable words that seek the audio player; exported as SRT/VTT cues. |
| **Automatic language detection** | `language=auto`, or pin any of the 14 supported languages. |
| **Verbatim vs clean** | Keep disfluencies for legal/research work, or strip them for notes and captions. |
| **Both models** | `cohere-transcribe-2.0` (2B, best accuracy) and `cohere-transcribe-2.0-nano` (450M, edge speed). |
| **Long recordings** | PCM WAVs above 25 MB are split at 10-minute boundaries, transcribed sequentially, and stitched with corrected timestamps. |
| **Exports** | TXT, SRT, VTT, JSON — plus one-click copy. |
| **Honest errors** | Cohere's 401/413/429 messages come back with a concrete next step. |

## Quickstart

Requirements: Node 20+ (uses built-in `fetch`, `FormData`), Chrome/Brave/Edge 116+, and a [Cohere API key](https://dashboard.cohere.com/api-keys).

```bash
cd transcribe-studio

# 1. Start the proxy (keep it running)
COHERE_API_KEY=your-key npm start
#   → Transcribe Studio proxy → http://127.0.0.1:8787

# 2. Load the extension
#   chrome://extensions → Developer mode → Load unpacked → select transcribe-studio/extension
```

Click the toolbar icon, paste your key into **⚙ Settings** if the proxy does not already have one, and press **Record**.

### Usage

- **Current tab** — captures tab audio; the tab keeps playing. Best for meetings, webinars, videos.
- **Microphone** — background recording; close the popup and it keeps going (badge shows `REC`).
- **Audio file** — drag and drop, or click to browse. Uploads are sent straight from the popup.
- **Transcript** — click any word to jump the player to that moment. Toggle *Word timestamps* for plain prose.
- **Export** — SRT/VTT cues break on sentence ends, pauses over 0.9 s, 7 s duration, or 84 characters.

Recordings are converted in-browser to **16 kHz mono 16-bit WAV** before upload, because `MediaRecorder` produces WebM and Cohere's endpoint accepts only FLAC, MP3, MPEG, MPGA, OGG and WAV. Conversion also yields exact duration and keeps uploads small (~1.9 MB/minute).

## CLI

The same pipeline, for scripts and testing:

```bash
COHERE_API_KEY=... node server/cli.js meeting.mp3 --language auto --timestamps
COHERE_API_KEY=... node server/cli.js call.wav   --mode clean --srt call.srt --json call.json
```

Options: `--model`, `--language`, `--mode verbatim|clean`, `--timestamps`, `--srt`, `--vtt`, `--json`, `--api-key`.

## HTTP API

```http
GET /            → small status page (what this service is, key/token state)
GET /health
→ {"ok":true,"service":"transcribe-studio-proxy","keyConfigured":true,"authRequired":false,"models":[...],"maxUploadMB":25}

POST /api/transcribe?model=cohere-transcribe-2.0&language=auto&transcript_mode=clean&timestamps=1
Content-Type: audio/wav
Authorization: Bearer <PROXY_TOKEN>   (only when the proxy sets one)
X-Cohere-Key: <key>                   (optional, when the proxy has no key)

<raw audio bytes>
→ {"text":"…","words":[{"word":"I","start":0.32,"end":0.4}],"duration":6.825,
   "language":"auto","model":"cohere-transcribe-2.0","chunks":1,"elapsedMs":1840}
```

`/health` is always open and reports `keyConfigured` and `authRequired` so clients can show the right hint before uploading.

`language` accepts `auto` or an ISO-639-1 code (`en, ar, fr, de, it, es, pt, el, nl, pl, zh, ja, ko, vi`). Unknown parameters are rejected rather than silently ignored.

Point the proxy at a different upstream with `COHERE_TRANSCRIPTIONS_URL` — useful for a self-hosted deployment or the bundled mock (below).

### Sharing the proxy over Tailscale

Keep the proxy bound to loopback and let Tailscale terminate TLS — no open LAN port, no certificate to manage:

```bash
tailscale serve --bg --https=443 http://127.0.0.1:8787
# → https://<machine>.<tailnet>.ts.net
```

Set the extension's **Proxy URL** to that `https://…ts.net` address on each device. This is **tailnet-only** (not Funnel), so devices outside your tailnet cannot reach it, and it is still subject to your tailnet ACLs.

Because the URL is reachable by every device in the tailnet, set a shared secret as well:

```bash
PROXY_TOKEN=$(openssl rand -hex 24)   # in ~/.config/transcribe-studio.env
```

With `PROXY_TOKEN` set, `/api/transcribe` requires `Authorization: Bearer <token>` (or `X-Proxy-Token`) and returns 401 otherwise; paste the same token into the extension's **⚙ Settings → Proxy token**. Keep the Cohere key in each extension install (sent per request as `X-Cohere-Key`) rather than in the server's `COHERE_API_KEY`, so a leaked token costs you access rather than your key. `/health` stays open but reports `authRequired` so the popup can tell you what is missing. If the host sleeps or logs out, the user service goes down with it.

## Model notes

Cohere Transcribe 2 is a conformer encoder-decoder released under Apache 2.0, with word-level timestamps from the model itself (no separate alignment pass), language ID, and no hallucinated text on silence.

| Benchmark (WER %, lower is better) | Transcribe 2 | Transcribe 2 Nano | Transcribe v1 |
| --- | --- | --- | --- |
| HF Open ASR Leaderboard, English | 4.39 | 5.22 | 6.26 |
| FLEURS, 14-language average | 2.99 | 4.51 | 5.31 |
| Open Universal Arabic ASR | 20.00 | 22.32 | — |
| Long-form English | 7.77 | 8.20 | 15.32 |

Figures from Cohere's launch materials (1 Dec 2026). Nano has ~450M parameters and is the better default for high-volume or low-power use; the 2B model wins whenever accuracy matters more than cost.

## Limits

- **25 MB per request**, 14 languages, no speaker diarization, no custom vocabulary/keyword prompting, and no translation — it transcribes what was actually spoken.
- WAV chunking is server-side and lossless; compressed formats over 25 MB are rejected with a hint to re-encode.
- Tab capture needs the popup to be open for the initial click (Chrome gesture requirement). Recording continues after it closes.
- The proxy binds to `127.0.0.1` by default. Binding to a LAN address exposes your key to that network — set `HOST` deliberately.
- Blob audio previews live in the extension's memory; transcripts survive a popup reopen, audio preview may not.

## Tests

No test framework, no dependencies — Node's built-in runner:

```bash
npm test        # 25 tests: subtitle cueing, WAV parsing/splitting, API request shape, chunk merge, token auth, errors
npm run icons   # regenerate extension/icons/*.png from code
```

The server is exercised against a mocked `fetch`, so the suite runs offline; the multipart request shape, the 600-second split offsets and Cohere's error mapping are all asserted.

## Working on the UI offline

Two helpers make the extension developable without a key or a microphone:

```bash
npm run preview   # popup UI with seeded data → http://127.0.0.1:8788/preview.html
                  # ?view=record|recording|transcript  &source=mic|tab  &full=1

npm run mock      # fake Cohere endpoint on :8899, returns the quickstart sample
# then, in another shell:
COHERE_TRANSCRIPTIONS_URL=http://127.0.0.1:8899/v2/audio/transcriptions \
  COHERE_API_KEY=mock npm start
```

`preview` serves the real `popup.html`/`popup.js` with a stubbed `chrome.*` API, so layout, word seeking and export buttons behave exactly as they do in Chrome. The screenshots above were captured from it; the transcript in them came through the proxy and mock, not from hand-written fixture JSON in the UI.

## Layout

```
transcribe-studio/
├── extension/
│   ├── manifest.json          # MV3, permissions: storage, offscreen, tabCapture, activeTab
│   ├── background.js          # service worker: offscreen lifecycle + REC badge
│   ├── offscreen.js           # MediaRecorder, tab-audio passthrough, WAV conversion, upload
│   ├── popup.html/css/js      # UI: record, upload, transcript, seek, export
│   ├── lib/subtitles.js       # pure cue building, SRT/VTT (shared with tests + CLI)
│   ├── lib/wav-encode.js      # Float32 → 16-bit PCM WAV
│   └── icons/                 # generated by scripts/make_icons.js
├── server/
│   ├── server.js              # HTTP + CORS + validation
│   ├── cohere.js              # Cohere client, chunking, merge, error mapping
│   ├── wav.js                 # RIFF parse/build/split
│   └── cli.js                 # command-line transcription
├── scripts/
│   ├── make_icons.js          # dependency-free PNG renderer
│   └── preview.js             # popup preview with a stubbed chrome.* API
├── tests/
│   ├── cohere.test.js         # request shape, chunk merge offsets, errors
│   ├── subtitles.test.js      # cue building, SRT/VTT/time formats
│   ├── wav.test.js            # RIFF parse, split round-trip
│   └── mock-cohere.js         # offline stand-in for the Cohere endpoint
└── docs/                      # popup screenshots
```

## License

MIT for this project (see `LICENSE`). The Cohere Transcribe 2 model weights are Apache 2.0; the hosted API is governed by Cohere's terms and rate limits.
