# Gemma 4 E2B · Local Studio

A fully local, multimodal chat application for **Google's Gemma 4 E2B QAT Q4\_0** model — running on your device via [llama.cpp](https://github.com/ggml-org/llama.cpp) or [Ollama](https://ollama.ai), with no data leaving your machine.

```
┌─ Browser ─────────────────────────────────┐
│  http://127.0.0.1:8000                    │
│  Chat · Vision · Audio · Thinking · Tools │
└────────────────┬──────────────────────────┘
                 │ SSE / REST
┌────────────────▼──────────────────────────┐
│  server.py  (FastAPI, :8000)              │
│  Audit log · Metrics · Upload proxy       │
└────────────────┬──────────────────────────┘
                 │ OpenAI-compatible API
┌────────────────▼──────────────────────────┐
│  llama-server  (:8081)  OR  Ollama        │
│  Gemma 4 E2B QAT Q4_0 GGUF · mmproj      │
└───────────────────────────────────────────┘
```

> **Tested on:** OnePlus 13 · Snapdragon 8 Elite · 16 GB RAM · Termux native + UserLAnd Ubuntu
> **Also works on:** macOS · Linux · Windows (WSL) · any aarch64/x86\_64 device with 4+ GB RAM

---

## Table of Contents

- [Features](#features)
- [Model Overview](#model-overview)
- [Quick Start](#quick-start)
- [Platform Guides](#platform-guides)
- [Configuration](#configuration)
- [API Reference](#api-reference)
- [UI Feature Guide](#ui-feature-guide)
- [Multimodal Setup](#multimodal-setup)
- [Performance Tuning](#performance-tuning)
- [Development](#development)
- [Troubleshooting](#troubleshooting)
- [Security](#security)
- [Contributing](#contributing)
- [License](#license)

---

## Features

| Category | Feature |
|---|---|
| **Text** | Streaming chat, system prompts, multi-turn memory, structured JSON output |
| **Reasoning** | Thinking mode (chain-of-thought), per-request on/off, `reasoning_content` separation |
| **Vision** | Image upload & analysis, OCR, multi-image prompts |
| **Audio** | Speech transcription (ASR), speech translation (AST), ≤30 s clips |
| **Agentic** | Native function calling / tool use |
| **Context** | 128K token context window (configurable) |
| **Backends** | llama.cpp `llama-server` + Ollama, auto-detected |
| **Observability** | Per-request audit log (JSONL), usage metrics, real-time tok/s display |
| **UI** | Mobile-first, sidebar drawer, ↻ regenerate, 📄 copy, offline banner, progress indicator |

---

## Model Overview

**[google/gemma-4-E2B-it-qat-q4\_0-gguf](https://huggingface.co/google/gemma-4-E2B-it-qat-q4_0-gguf)**

| Property | Value |
|---|---|
| Effective parameters | 2.3B |
| Total parameters | 5.1B (includes Per-Layer Embeddings) |
| Quantization | Q4\_0 via QAT (Quantization-Aware Training) |
| Context length | 128K tokens |
| Modalities | Text · Image · Audio |
| License | Apache 2.0 / Google Gemma Terms |

> **Why QAT over PTQ?** The model is trained knowing it will be quantized — quality loss vs bfloat16 is minimal while memory halves. Gemma 4 E2B outperforms Gemma 3 27B on AIME 2026 math, LiveCodeBench coding, and MATH-Vision despite 12× fewer effective parameters.

---

## Quick Start

### Prerequisites

- Python 3.9+
- 4 GB RAM minimum (8 GB recommended)
- llama.cpp or Ollama installed
- [HuggingFace Gemma 4 license accepted](https://huggingface.co/google/gemma-4-E2B-it-qat-q4_0-gguf)

### Step 1 — Start the model backend

**llama-server** (recommended):
```bash
# macOS
brew install llama.cpp

# Start (downloads model on first run)
llama-server \
  -hf google/gemma-4-E2B-it-qat-q4_0-gguf \
  --port 8081 --ctx-size 16384 --threads 6 -fa on
```

**Ollama**:
```bash
ollama run hf.co/google/gemma-4-E2B-it-qat-q4_0-gguf:Q4_0
```

**With vision + audio** (requires projector file):
```bash
curl -L -o ~/models/mmproj-gemma4-e2b.gguf \
  "https://huggingface.co/ggml-org/gemma-4-E2B-it-GGUF/resolve/main/mmproj-gemma-4-E2B-it-Q8_0.gguf"

llama-server \
  -m ~/models/gemma-4-e2b-q4_0.gguf \
  --mmproj ~/models/mmproj-gemma4-e2b.gguf \
  --port 8081 --parallel 1 -fa on \
  --batch-size 2048 --ubatch-size 2048
```

> ⚠️ `--ubatch-size` must be ≥ 2048 for vision. Lower values cause a GGML assertion crash when processing image chunks.

### Step 2 — Start the UI server

```bash
git clone https://github.com/YOUR_USERNAME/gemma4-e2b-app
cd gemma4-e2b-app
pip install -r requirements.txt
python server.py
```

With explicit config:
```bash
LLAMA_SERVER_URL=http://127.0.0.1:8081 BACKEND=llama python server.py
```

### Step 3 — Open the browser

```
http://127.0.0.1:8000
```

The status dot (top-right) turns **green** with latency when the backend is live.

---

## Platform Guides

### Termux (Android)

Native performance — no proot overhead.

```bash
pkg update -y
pkg install -y git cmake ninja clang libcurl binutils python

# Build llama-server from source (~15 min on Snapdragon 8 Elite)
git clone --depth 1 https://github.com/ggml-org/llama.cpp ~/llama.cpp
cmake -S ~/llama.cpp -B ~/llama.cpp/build -G Ninja \
  -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_C_COMPILER=clang -DCMAKE_CXX_COMPILER=clang++ \
  -DCMAKE_C_FLAGS="-mcpu=native -O3" \
  -DCMAKE_CXX_FLAGS="-mcpu=native -O3" \
  -DBUILD_SHARED_LIBS=OFF -DGGML_OPENMP=OFF -DLLAMA_CURL=ON
cmake --build ~/llama.cpp/build -j$(nproc) --target llama-server
cp ~/llama.cpp/build/bin/llama-server $PREFIX/bin/

pip install -r requirements.txt --break-system-packages

# Snapdragon-optimised launch
termux-wake-lock
llama-server -m ~/models/gemma-4-e2b-q4_0.gguf \
  --port 8081 --ctx-size 16384 --parallel 1 \
  --threads 6 --threads-batch 8 -fa on \
  --cache-type-k q8_0 --cache-type-v q8_0 --mlock \
  --batch-size 2048 --ubatch-size 2048
```

> 💡 `--threads 6` (big cores only) often beats `--threads 12` on big.LITTLE SoCs. Run `bench-sweep.sh` to find your device's optimum.

### UserLAnd (Android)

Run the lightweight UI proxy in UserLAnd; keep `llama-server` in Termux.

```bash
# In UserLAnd
sudo apt-get install -y python3 python3-pip
pip3 install -r requirements.txt --break-system-packages
LLAMA_SERVER_URL=http://127.0.0.1:8081 BACKEND=llama python3 server.py
```

Verify cross-app connectivity:
```bash
curl -s http://127.0.0.1:8081/health   # {"status":"ok"}
```

If unreachable, restart `llama-server` in Termux with `--host 0.0.0.0`.

### macOS

```bash
brew install llama.cpp python
pip install -r requirements.txt
llama-server -hf google/gemma-4-E2B-it-qat-q4_0-gguf --port 8081 -fa on
python server.py
```

### Linux (Ubuntu/Debian)

```bash
sudo apt-get install -y cmake ninja-build g++ libcurl4-openssl-dev
git clone --depth 1 https://github.com/ggml-org/llama.cpp
cmake -B llama.cpp/build -DCMAKE_BUILD_TYPE=Release \
  -DBUILD_SHARED_LIBS=OFF -DGGML_OPENMP=OFF -DLLAMA_CURL=ON
cmake --build llama.cpp/build -j$(nproc) --target llama-server
sudo cp llama.cpp/build/bin/llama-server /usr/local/bin/

pip install -r requirements.txt
llama-server -hf google/gemma-4-E2B-it-qat-q4_0-gguf --port 8081 -fa on
python server.py
```

**CUDA:**
```bash
cmake -B llama.cpp/build -DGGML_CUDA=ON -DCMAKE_BUILD_TYPE=Release
```

### Windows (WSL2)

```bash
# In WSL2 Ubuntu terminal
sudo apt-get install -y cmake g++ libcurl4-openssl-dev
# Build llama.cpp (same as Linux above) OR:
pip install -r requirements.txt
python server.py
```

---

## Configuration

| Variable | Default | Description |
|---|---|---|
| `LLAMA_SERVER_URL` | `http://localhost:8081` | llama-server base URL |
| `OLLAMA_URL` | `http://localhost:11434` | Ollama base URL |
| `MODEL_NAME` | `hf.co/google/gemma-4-E2B-it-qat-q4_0-gguf:Q4_0` | Model identifier |
| `BACKEND` | `auto` | `llama`, `ollama`, or `auto` |
| `HOST` | `127.0.0.1` | UI server bind address |
| `PORT` | `8000` | UI server port |
| `API_TOKEN` | unset | Optional bearer token for `/api/*` endpoints |
| `CORS_ORIGINS` | `http://localhost:8000,http://127.0.0.1:8000` | Allowed browser origins |
| `MAX_IMAGE_MB` | `20` | Upload limit for images |
| `MAX_AUDIO_MB` | `25` | Upload limit for audio |
| `MAX_AUDIO_SECONDS` | `30` | WAV duration limit |

To expose the UI beyond localhost, set both `HOST` and `API_TOKEN`:

```bash
HOST=0.0.0.0 API_TOKEN="$(openssl rand -hex 16)" python server.py
```

---

## API Reference

### `GET /api/status`

```bash
curl http://127.0.0.1:8000/api/status
```
```json
{"backend":"llama","url":"http://127.0.0.1:8081","model":"...","status":"online","latency_ms":49.2}
```

### `POST /api/chat`

Streaming SSE. Supports text, multimodal (image + audio), thinking mode, function calling.

```bash
curl -N http://127.0.0.1:8000/api/chat \
  -H "Content-Type: application/json" \
  -d '{
    "messages": [{"role":"user","content":"Explain QAT in one sentence."}],
    "max_tokens": 256,
    "temperature": 1.0,
    "top_p": 0.95,
    "top_k": 64,
    "stream": true,
    "thinking": false,
    "system": "You are a concise ML engineer."
  }'
```

**SSE stream format:**
```
data: {"content": "Quantization "}
data: {"content": "preserves quality"}
data: {"timings": {"predicted_n":5,"predicted_per_second":11.2,"prompt_per_second":36.8,...}}
data: [DONE]
```

**Multimodal — image** (image must appear before text):
```bash
IMG_B64=$(base64 -w0 photo.png)
curl -N http://127.0.0.1:8000/api/chat -H "Content-Type: application/json" -d "{
  \"messages\":[{\"role\":\"user\",\"content\":[
    {\"type\":\"image_url\",\"image_url\":{\"url\":\"data:image/png;base64,$IMG_B64\"}},
    {\"type\":\"text\",\"text\":\"Describe this image.\"}
  ]}],
  \"max_tokens\":512,\"stream\":true}"
```

**Multimodal — audio** (text must appear before audio):
```bash
AUD_B64=$(base64 -w0 speech.wav)
curl -N http://127.0.0.1:8000/api/chat -H "Content-Type: application/json" -d "{
  \"messages\":[{\"role\":\"user\",\"content\":[
    {\"type\":\"text\",\"text\":\"Transcribe this audio.\"},
    {\"type\":\"input_audio\",\"input_audio\":{\"data\":\"$AUD_B64\",\"format\":\"wav\"}}
  ]}],
  \"max_tokens\":256,\"stream\":true}"
```

### `POST /api/upload/image`

Images are validated with Pillow when available, capped by `MAX_IMAGE_MB`, and resized to 1024 px on the longest side before embedding.

```bash
curl http://127.0.0.1:8000/api/upload/image -F "file=@photo.png"
# → {"data_url":"data:image/png;base64,...","mime":"image/png","size_kb":142.3}
```

### `POST /api/upload/audio`

Uploads are capped by `MAX_AUDIO_MB`. WAV duration is validated and capped by `MAX_AUDIO_SECONDS`.

```bash
curl http://127.0.0.1:8000/api/upload/audio -F "file=@speech.wav"
# → {"data_url":"...","mime":"audio/wav","size_kb":480.0,"duration_s":15.0}
```

### `GET /api/logs?limit=100`

Audit events, newest first. Persisted to `~/gemma4-audit.jsonl`.

Event types: `chat.request` · `chat.complete` · `chat.error` · `upload.image` · `upload.audio` · `logs.cleared`

### `DELETE /api/logs`

Clears in-memory buffer. JSONL file is never deleted.

### `GET /api/metrics`

```json
{"requests":42,"completions":40,"errors":2,"total_tokens":8841,"avg_tps":11.2,"uptime_s":3600}
```

---

## UI Feature Guide

### Topbar

| Element | Action |
|---|---|
| ☰ | Open/close sidebar (mobile only) |
| 🧠 toggle | Enable chain-of-thought thinking mode |
| 📋 | Open audit log & metrics panel |
| Status dot | Backend health; tap for details + setup hints |

### Sidebar

- **+ New Chat** — fresh session
- **Conversation list** — auto-titled from first message; tap to switch
- **Parameters** — temperature / max tokens / top-p sliders
- **System prompt** — editable per session

### Input bar

- **🖼️** attach image · **🎤** attach audio
- **Enter** send · **Shift+Enter** newline
- Attachment thumbnails shown before sending; removable

### Message actions (after each reply)

- **⏱ Xs · ⚡ N tok/s gen · 📥 N tok/s prompt · 🔢 N tok** — real llama-server timings
- **↻ Regenerate** — replay last user message with current parameters
- **📄 Copy** — copies answer text (thinking tokens stripped)

### Audit log panel (📋)

- Metrics strip: requests · tokens · avg tok/s · uptime
- Color-coded events: 🔵 request · 🟢 complete · 🔴 error · 🟡 upload
- **Export** — download as JSON · **Clear** — clears buffer, not the file

---

## Multimodal Setup

### Download the projector (~557 MB)

```bash
mkdir -p ~/models
curl -L -o ~/models/mmproj-gemma4-e2b.gguf \
  "https://huggingface.co/ggml-org/gemma-4-E2B-it-GGUF/resolve/main/mmproj-gemma-4-E2B-it-Q8_0.gguf"
head -c 4 ~/models/mmproj-gemma4-e2b.gguf  # must print: GGUF
```

### Launch with projector

```bash
llama-server \
  -m ~/models/gemma-4-e2b-q4_0.gguf \
  --mmproj ~/models/mmproj-gemma4-e2b.gguf \
  --port 8081 --parallel 1 -fa on \
  --batch-size 2048 --ubatch-size 2048
```

### Expected startup output

```
I srv  load_model: loaded multimodal model, '.../mmproj-gemma4-e2b.gguf'
W init_audio: audio input is in experimental stage
```

Both lines confirm vision **and** audio are active.

---

## Performance Tuning

### Optimized launch (CPU inference)

```bash
llama-server -m ~/models/gemma-4-e2b-q4_0.gguf \
  --port 8081 \
  --ctx-size 16384 \       # half of 32K → half KV memory
  --parallel 1 \           # full context to one session
  --threads 6 \            # big cores only (tune with bench-sweep.sh)
  --threads-batch 8 \      # all cores for prefill
  -fa on \                 # flash attention
  --cache-type-k q8_0 \   # halves KV bandwidth (requires -fa on)
  --cache-type-v q8_0 \
  --mlock \                # pin model in RAM
  --batch-size 2048 \
  --ubatch-size 2048
```

> Note: `--cache-type q8_0` may disable KV prefix caching. Use `f16` + `--cache-reuse 256` if multi-turn cache reuse matters more than raw tok/s.

### Thread sweep

```bash
for t in 4 6 8; do
  echo "── t=$t"; sleep 20  # thermal cooldown between runs
  llama-bench -m ~/models/gemma-4-e2b-q4_0.gguf -p 256 -n 64 -r 2 -t $t 2>/dev/null | grep tg
done
```

### Expected performance

| Device | Config | tok/s gen |
|---|---|---|
| OnePlus 13 (Snapdragon 8 Elite) | Termux, 6t, q8 KV | 11–14 |
| MacBook Pro M2 | Metal GPU | 40–60 |
| RTX 4090 | CUDA full offload | 200+ |
| Raspberry Pi 5 | CPU only | 2–4 |

---

## Development

### Project Structure

```
gemma4-e2b-app/
├── server.py           FastAPI backend
│   ├── /               Serves ui.html
│   ├── /api/status     Health check
│   ├── /api/chat       Streaming proxy (SSE)
│   ├── /api/upload/*   Image + audio upload
│   ├── /api/logs       Audit log
│   └── /api/metrics    Usage aggregates
├── ui.html             Single-file frontend, no build step
├── test_server.py      pytest suite (148 tests)
├── cli-tester/         Manual showcase and benchmark scripts
└── requirements.txt
```

### Running Tests

```bash
pip install -r requirements.txt

pytest test_server.py -v              # all 148 tests
pytest test_server.py -k "Showcase"  # showcase feature tests only
pytest test_server.py -q --tb=short  # compact output
pytest test_server.py -x             # stop on first failure
```

All tests run in a few seconds with **zero real network calls** — backends mocked at `httpx.AsyncClient`.

### Repository Hygiene

Do not commit model weights, generated audit logs, uploaded media, virtual environments, `__pycache__/`, or `.pytest_cache/`. Runtime audit events are written to `~/gemma4-audit.jsonl`, outside this repository.

### Test Groups

| Group | Count | Covers |
|---|---|---|
| `TestConfiguration` | 4 | Env vars |
| `TestPayloadBuilders` | 18 | llama + Ollama payload format |
| `TestBackendDetection` | 6 | Auto-detect and fallback |
| `TestStatusEndpoint` | 8 | Health states and schema |
| `TestChatEndpoint` | 10 | SSE, content-type, validation |
| `TestImageUpload` | 9 | PNG/JPEG, resize, base64 |
| `TestAudioUpload` | 11 | WAV duration, 30 s limit |
| `TestFrontendServe` | 3 | `ui.html` serving |
| `TestRequestValidation` | 8 | Pydantic validation |
| `TestSSEParsing` | 6 | OpenAI delta wire format |
| `TestIntegration` | 4 | Full request paths |
| `TestEdgeCases` | 10 | Unicode, zero-byte files, wrong methods |
| `TestAuditAndMetrics` | 10 | Audit trail, counters |
| `TestShowcase01–15` | 41 | Feature showcase parity |

### Adding a Feature

1. Add endpoint to `server.py`
2. Write tests in `test_server.py` (mock `server.get_backend` + `server.httpx.AsyncClient`)
3. Add UI in `ui.html` (no build step)
4. `pytest test_server.py` — all tests must pass

---

## Troubleshooting

**`Argument list too long` on launch**
Recursive shell wrapper from the android-arm64 pre-built archive. Build from source instead.

**`GGML_ASSERT ... n_ubatch >= n_tokens` crash on image**
`--ubatch-size` is too small. Set `--batch-size 2048 --ubatch-size 2048`.

**Thinking mode returns empty `content`**
`max_tokens` exhausted by reasoning chain. Use 1024+ tokens when thinking is enabled.

**`reasoning_content` always empty**
Start llama-server with `--jinja --reasoning-format auto`.

**Vision produces no output**
Check that `--mmproj` is set and the projector is from `ggml-org/gemma-4-E2B-it-GGUF` (tensor-matched pair).

**Ollama `400` error on pull**
Try `:latest` if your Ollama build does not accept `:Q4_0`, or update Ollama: `curl -fsSL https://ollama.com/install.sh | sh`.

**Slow first token after idle**
Android evicted model pages. Add `--mlock` to pin the model in RAM.

**KV cache reuse not working**
`--cache-type q8_0` can disable prefix caching. Switch to `f16` + `--cache-reuse 256`.

---

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md) for the contributor workflow. In short: keep `ui.html` self-contained, add pytest coverage for backend behavior, and include the test command output in pull requests.

**Contribution ideas:**
- Live mic recording → ASR pipeline (MediaRecorder API)
- Camera capture button (`<input capture="environment">`)
- Performance chart (tok/s over time, thermal visualisation)
- Voice-to-voice loop (ASR → generation → speechSynthesis)
- Document Q&A with 128K context token meter
- Side-by-side prompt comparison

---

## Security

See [SECURITY.md](SECURITY.md) for local exposure guidance. The server binds to `127.0.0.1` by default; use `API_TOKEN` whenever binding to `0.0.0.0` or exposing the app on a LAN.

---

## License

[Apache 2.0](LICENSE)

Gemma 4 model weights are subject to [Google's Gemma Terms of Use](https://ai.google.dev/gemma/terms). Accept the license on HuggingFace before downloading.

---

<p align="center">
Built for local-first AI · Gemma 4 E2B · llama.cpp · FastAPI · no cloud required
</p>
