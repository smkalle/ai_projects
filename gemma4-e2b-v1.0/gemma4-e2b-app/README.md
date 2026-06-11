# Gemma 4 E2B QAT GGUF — Local Studio

A fully functional multimodal chat UI for the `google/gemma-4-E2B-it-qat-q4_0-gguf` model.

```
gemma4-e2b-app/
├── server.py          FastAPI backend (proxies to llama-server or Ollama)
├── ui.html            Single-file chat frontend
├── requirements.txt   Python deps
└── README.md
```

---

## Step 1 — Get the GGUF model running

### Option A: llama.cpp (recommended, fastest)

**macOS**
```bash
brew install llama.cpp
llama-server \
  -hf google/gemma-4-E2B-it-qat-q4_0-gguf:Q4_0 \
  --port 8081 \
  --ctx-size 32768 \
  --n-gpu-layers 35        # set 0 for CPU-only
```

**Linux (build from source with CUDA)**
```bash
git clone https://github.com/ggerganov/llama.cpp
cd llama.cpp
cmake -B build -DGGML_CUDA=ON
cmake --build build -j --target llama-server
./build/bin/llama-server \
  -hf google/gemma-4-E2B-it-qat-q4_0-gguf:Q4_0 \
  --port 8081 --ctx-size 32768 --n-gpu-layers 35
```

**Windows**
```powershell
winget install llama.cpp
llama-server -hf google/gemma-4-E2B-it-qat-q4_0-gguf:Q4_0 --port 8081
```

### Option B: Ollama (easiest)

```bash
# Install: https://ollama.ai
ollama run hf.co/google/gemma-4-E2B-it-qat-q4_0-gguf:Q4_0
# Ollama runs on port 11434 by default
```

### Option C: Android / OnePlus 13 (Termux + Ollama)

```bash
# In Termux (native, not proot)
pkg install ollama
ollama run hf.co/google/gemma-4-E2B-it-qat-q4_0-gguf:Q4_0
```

---

## Step 2 — Start the UI server

```bash
cd gemma4-e2b-app
pip install -r requirements.txt

# llama-server backend (default)
python server.py

# Ollama backend
BACKEND=ollama python server.py

# Custom ports
LLAMA_SERVER_URL=http://localhost:8081 \
MODEL_NAME=google/gemma-4-E2B-it-qat-q4_0-gguf:Q4_0 \
python server.py
```

Open **http://localhost:8000** in your browser.

---

## Features

| Feature | Status |
|---|---|
| Text chat with streaming | ✅ |
| Native system prompt | ✅ |
| Thinking mode (CoT) | ✅ |
| Image upload + analysis | ✅ |
| Audio upload + transcription | ✅ |
| Multi-turn conversation memory | ✅ |
| Temperature / Top-p / Max tokens | ✅ |
| Conversation history (localStorage) | ✅ |
| Auto-detect llama.cpp vs Ollama | ✅ |
| Stop generation mid-stream | ✅ |
| Markdown rendering | ✅ |

---

## Environment Variables

| Variable | Default | Description |
|---|---|---|
| `LLAMA_SERVER_URL` | `http://localhost:8081` | llama-server base URL |
| `OLLAMA_URL` | `http://localhost:11434` | Ollama base URL |
| `MODEL_NAME` | `hf.co/google/gemma-4-E2B-it-qat-q4_0-gguf:Q4_0` | Model name |
| `BACKEND` | `auto` | `llama`, `ollama`, or `auto` |
| `HOST` | `127.0.0.1` | Bind host |
| `PORT` | `8000` | Bind port |
| `API_TOKEN` | unset | Optional bearer token for `/api/*` |
| `CORS_ORIGINS` | `http://localhost:8000,http://127.0.0.1:8000` | Allowed origins |
| `MAX_IMAGE_MB` | `20` | Image upload limit |
| `MAX_AUDIO_MB` | `25` | Audio upload limit |
| `MAX_AUDIO_SECONDS` | `30` | WAV duration limit |

For LAN access, set `HOST=0.0.0.0` and `API_TOKEN` together.

---

## Hardware Requirements

| Setup | RAM | Notes |
|---|---|---|
| CPU only | 4 GB RAM min | Slow (~1-3 tok/s) |
| CPU + 4 GB VRAM | 8 GB RAM | Moderate (~5-15 tok/s) |
| GPU (full offload) | 4 GB VRAM | Fast (30+ tok/s) |
| OnePlus 13 / Snapdragon 8 Elite | 16 GB RAM | ~8-12 tok/s |

---

## API Endpoints

```
GET  /               → serves ui.html
GET  /api/status     → backend health check
POST /api/chat       → streaming chat (SSE)
POST /api/upload/image → image → base64 data URL
POST /api/upload/audio → audio → base64 data URL (30s limit enforced)
```

### Chat request format
```json
{
  "messages": [{"role": "user", "content": "Hello!"}],
  "max_tokens": 1024,
  "temperature": 1.0,
  "top_p": 0.95,
  "top_k": 64,
  "stream": true,
  "thinking": false,
  "system": "You are a helpful assistant."
}
```
