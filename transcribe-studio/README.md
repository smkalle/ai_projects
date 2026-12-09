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

<p align="center">
  <img src="docs/upload-form.png" width="470" alt="The web upload form served by the proxy: drop zone, sample clips, model/language, verbatim vs clean, credentials taken from the URL, transcript with seekable words and TXT/SRT/VTT/JSON downloads">
  <img src="docs/upload-form-ja.png" width="470" alt="The same form with the Japanese sample selected: language pinned to Japanese, character count, and 100% match against the reference transcript">
</p>

No extension needed: the proxy also serves an **upload form** at its own address.

## Why a proxy?

A browser extension has no safe place to keep an API key — anything shipped in the package is readable. The proxy holds the key in an environment variable (or accepts one per request), adds CORS, validates parameters, serves the upload form, and splits oversized recordings. It is ~250 lines of Node with **zero npm dependencies**.

## Features

| | |
| --- | --- |
| **Record a tab** | Captures the audio of the current tab (meetings, videos, calls) and keeps playing it to your speakers while recording. |
| **Record the mic** | Background capture in an offscreen document, so the popup can close and the recording continues. |
| **Drop a file** | WAV, MP3, MPEG/MPGA, FLAC, OGG. |
| **Bundled samples** | Five CC0 clips — three English (LJ Speech) and two Japanese (CSS10) — load with one click, so you can test the whole pipeline without hunting for audio. |
| **Web upload form** | The proxy serves its own page, so you can transcribe from any device on the tailnet — no extension install. |
| **Docs for learners** | `/docs` explains the output, WER, chunking and privacy, with a troubleshooting table, a glossary, a six-step learning path and a reference list. |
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

## The web upload form

Open the proxy's own address in any browser and you get a drop zone, the same controls as the popup, and the same transcript view (clickable words, TXT/SRT/VTT/JSON):

```
http://127.0.0.1:8787/
```

Credentials can ride along in the link, which makes a one-click bookmark:

```
https://<machine>.<tailnet>.ts.net/#key=<COHERE_KEY>&token=<PROXY_TOKEN>
```

| Parameter | Effect |
| --- | --- |
| `key` | Cohere API key, pre-filled and sent per request as `X-Cohere-Key` |
| `token` | `PROXY_TOKEN`, sent as `Authorization: Bearer …` |
| `model` | `cohere-transcribe-2.0` (default) or `cohere-transcribe-2.0-nano` |
| `language` | `auto` (default) or any supported code |
| `mode` | `verbatim` (default) or `clean` |
| `sample` | `tiny`, `short` or `long` — load that bundled clip on open |

**Use `#` (fragment), not `?`.** The fragment is read by the page and then deleted from the address bar with `history.replaceState`; it never reaches the server and never lands in a proxy or Tailscale access log. `?key=…` also works, and the page warns you when it sees one, because that form does end up in server logs and browser history. Either way, a link with a key in it is a secret: treat it like the key itself, don't paste it into chat, and don't put it behind a public tunnel.

Nothing is stored: the page keeps the key in a password field for the session, the proxy forwards it to Cohere and drops it.

### Testing it without an audio file

The form ships five clips under **No audio handy? Try a bundled sample** — one click loads the MP3 and starts transcribing (or just loads it, if no key is set yet):

| Sample | Length | Language | Content |
| --- | --- | --- | --- |
| One line | 1.9 s | English | a single sentence |
| A paragraph | 8.1 s | English | one long sentence |
| A minute | 60.5 s | English | seven sentences joined with pauses |
| Japanese · one sentence | 9.1 s | 日本語 | 夏目漱石『明暗』 |
| Japanese · a paragraph | 49.2 s | 日本語 | six sentences joined with pauses |

English clips come from [The LJ Speech Dataset](https://www.kaggle.com/datasets/mathurinache/the-lj-speech-dataset) (CC0, read by Linda Johnson, text from *A History of the Art of Printing*); Japanese clips come from [CSS10](https://www.kaggle.com/datasets/bryanpark/japanese-single-speaker-speech-dataset) (CC0, a LibriVox volunteer reading Natsume Sōseki's *Meian*). Both are re-encoded to 16 kHz mono MP3 so the whole directory stays under 1 MB; provenance and the exact clips are in `server/web/samples/ATTRIBUTION.md`.

Picking a Japanese sample also sets **Language** to `ja`, so it is not auto-detected as something else.

Because each sample has a reference transcript, the result shows an accuracy chip — the share of reference words that appear in order in the transcript (longest common subsequence, ignoring case and punctuation; for Japanese and Chinese, where there are no spaces, it compares characters) — plus a collapsible **Reference transcript** to diff by eye. With `npm run mock` the mock replays those reference transcripts, so the whole loop, accuracy chip included, works with no API key.

`#sample=short` (or `ja-short`, `ja-long`, `tiny`, `long`) in the URL loads one on page open, which is handy for screenshots and for checking a deployment.

### Docs for learners

`/docs` is a written guide shipped with the app, linked from the form footer and from the sample row. It is aimed at someone who has never used an ASR model and covers:

- **what this is** — and the honest framing that speech recognition is a measurement, not truth
- **reading a transcript** — clickable timestamps, verbatim vs clean, what the accuracy chip does and does not mean
- **choosing a model** — 2B vs Nano, with a rule of thumb rather than a benchmark chart
- **how the audio gets there** — WebM/Opus → 16 kHz mono WAV, 25 MB multipart limit, 10-minute chunking and offset correction
- **keys and privacy** — per-request keys, `#key=` vs `?key=`, `PROXY_TOKEN`, what the proxy does and does not store
- **glossary** — ASR, WER (with the formula), word timestamps, language ID, diarization, VAD, chunking, WAV vs WebM/Opus vs FLAC
- **a six-step learning path** — transcribe a sample, diff verbatim vs clean, open the SRT, compare models, capture a tab, compute WER by hand
- **references** — Cohere's transcribe docs and API-key page, WER, jiwer, Conformer, Whisper, LJ Speech, CSS10, Common Voice, Chrome `tabCapture`, MDN `MediaRecorder`

<p align="center">
  <img src="docs/learn.png" width="620" alt="The /docs page: table of contents, what this is, reading a transcript, choosing a model">
</p>

## CLI

The same pipeline, for scripts and testing:

```bash
COHERE_API_KEY=... node server/cli.js meeting.mp3 --language auto --timestamps
COHERE_API_KEY=... node server/cli.js call.wav   --mode clean --srt call.srt --json call.json
```

Options: `--model`, `--language`, `--mode verbatim|clean`, `--timestamps`, `--srt`, `--vtt`, `--json`, `--api-key`.

## HTTP API

```http
GET /            → upload form (static HTML/CSS/JS, key via ?key= or #key=)
GET /assets/*    → the form's CSS/JS
GET /assets/samples/index.json → bundled CC0 test clips + reference transcripts
GET /assets/samples/<id>.mp3   → the clip itself
GET /docs        → guide for learners (concepts, glossary, references)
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

That same URL in a phone or laptop browser is the upload form — handy when you can't install the extension:

Because the URL is reachable by every device in the tailnet, set a shared secret as well:

```bash
PROXY_TOKEN=$(openssl rand -hex 24)   # in ~/.config/transcribe-studio.env
```

Operational limits are environment variables too: `RATE_LIMIT` (default 60 requests per minute per token/IP), `MAX_BODY_MB` (96), `REQUEST_TIMEOUT_MS` (120 s), and `ALLOWED_ORIGINS` for extra browser origins. CORS only answers the extension and same-origin pages, so an unrelated website cannot spend the proxy's key from a visitor's browser.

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
npm test        # 37 tests: subtitle cueing, word accuracy, WAV parsing/splitting, API shape, chunk merge, token auth, served pages, samples
npm run icons   # regenerate extension/icons/*.png from code
```

The server is exercised against a mocked `fetch`, so the suite runs offline; the multipart request shape, the 600-second split offsets and Cohere's error mapping are all asserted. `tests/server.test.js` additionally boots the real proxy next to `tests/mock-cohere.js` and checks the form, its assets, the CSP header and a full upload round-trip (including that the key is never echoed back or logged).

## Working on the UI offline

Two helpers make the extension developable without a key or a microphone:

```bash
npm run preview   # popup UI with seeded data → http://127.0.0.1:8788/preview.html
                  # ?view=record|recording|transcript  &source=mic|tab  &full=1

npm run mock      # fake Cohere endpoint on :8899, returns the quickstart sample,
                  # or the reference transcript when the upload is a bundled sample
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
│   ├── server.js              # HTTP + CORS + validation + static upload form
│   ├── cohere.js              # Cohere client, chunking, merge, error mapping
│   ├── wav.js                 # RIFF parse/build/split
│   ├── cli.js                 # command-line transcription
│   └── web/                   # the upload form (index.html, uploader.css/js)
│       ├── docs.html/docs.css # the learner guide served at /docs
│       └── samples/           # CC0 test clips (LJ Speech, CSS10 ja) + index.json
├── scripts/
│   ├── make_icons.js          # dependency-free PNG renderer
│   └── preview.js             # popup preview with a stubbed chrome.* API
├── tests/
│   ├── cohere.test.js         # request shape, chunk merge offsets, errors
│   ├── server.test.js         # form, assets, CSP, auth, upload round-trip
│   ├── subtitles.test.js      # cue building, SRT/VTT/time formats
│   ├── wav.test.js            # RIFF parse, split round-trip
│   └── mock-cohere.js         # offline stand-in for the Cohere endpoint
└── docs/                      # popup + upload-form screenshots
```

## License

MIT for this project (see `LICENSE`). The Cohere Transcribe 2 model weights are Apache 2.0; the hosted API is governed by Cohere's terms and rate limits.
