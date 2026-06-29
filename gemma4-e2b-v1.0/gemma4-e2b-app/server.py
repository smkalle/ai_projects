#!/usr/bin/env python3
"""
Gemma 4 E2B QAT GGUF — Local API Server
Bridges the frontend to llama-server or Ollama running the GGUF model.

Usage:
  1. Start llama-server:
       llama-server -hf google/gemma-4-E2B-it-qat-q4_0-gguf:Q4_0 \
         --port 8081 --ctx-size 32768 --n-gpu-layers 35

     OR start Ollama:
       ollama run hf.co/google/gemma-4-E2B-it-qat-q4_0-gguf:Q4_0

  2. Start this server:
       pip install fastapi uvicorn httpx python-multipart Pillow
       python server.py

  3. Open http://localhost:8000 in your browser.
"""

import os
import json
import base64
import asyncio
from pathlib import Path
from io import BytesIO
from typing import Any, Optional

import httpx
from fastapi import FastAPI, File, UploadFile, HTTPException, Request
from fastapi.responses import HTMLResponse, StreamingResponse, JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

# ── Configuration ───────────────────────────────────────────────────────────
LLAMA_SERVER_URL = os.getenv("LLAMA_SERVER_URL", "http://localhost:8081")
OLLAMA_URL       = os.getenv("OLLAMA_URL",       "http://localhost:11434")
MODEL_NAME       = os.getenv("MODEL_NAME",        "hf.co/google/gemma-4-E2B-it-qat-q4_0-gguf:Q4_0")
BACKEND          = os.getenv("BACKEND",           "auto")   # "llama" | "ollama" | "auto"
HOST             = os.getenv("HOST",              "127.0.0.1")
PORT             = int(os.getenv("PORT",          "8000"))
API_TOKEN        = os.getenv("API_TOKEN",         "")
CORS_ORIGINS     = [o.strip() for o in os.getenv("CORS_ORIGINS", "http://localhost:8000,http://127.0.0.1:8000").split(",") if o.strip()]
MAX_IMAGE_BYTES  = int(os.getenv("MAX_IMAGE_MB",  "20")) * 1024 * 1024
MAX_AUDIO_BYTES  = int(os.getenv("MAX_AUDIO_MB",  "25")) * 1024 * 1024
MAX_AUDIO_SECONDS = float(os.getenv("MAX_AUDIO_SECONDS", "30"))

# ── Audit Log ─────────────────────────────────────────────────────────────────
import time
from collections import deque
from datetime import datetime, timezone

AUDIT_BUFFER: deque = deque(maxlen=500)          # in-memory ring buffer
AUDIT_FILE = Path.home() / "gemma4-audit.jsonl"  # persistent JSONL trail
SERVER_START = time.time()
METRICS = {"requests": 0, "completions": 0, "errors": 0,
           "total_tokens": 0, "total_gen_ms": 0.0}

def audit(event: str, **fields):
    """Record a structured audit event (memory + JSONL file)."""
    entry = {"ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
             "event": event, **fields}
    AUDIT_BUFFER.append(entry)
    try:
        with AUDIT_FILE.open("a") as f:
            f.write(json.dumps(entry, default=str) + "\n")
    except Exception:
        pass  # file logging is best-effort
    return entry

# ── App ──────────────────────────────────────────────────────────────────────
app = FastAPI(title="Gemma 4 E2B Local UI", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_methods=["GET", "POST", "DELETE"],
    allow_headers=["Authorization", "Content-Type"],
)

@app.middleware("http")
async def optional_token_auth(request: Request, call_next):
    """Require a bearer token only when API_TOKEN is configured."""
    if API_TOKEN and request.url.path.startswith("/api/"):
        auth = request.headers.get("authorization", "")
        if auth != f"Bearer {API_TOKEN}":
            return JSONResponse({"detail": "Unauthorized"}, status_code=401)
    return await call_next(request)

# ── Models ───────────────────────────────────────────────────────────────────
class Message(BaseModel):
    role: str
    content: str | list

class ChatRequest(BaseModel):
    messages: list[Message]
    max_tokens: int = 1024
    temperature: float = 1.0
    top_p: float = 0.95
    top_k: int = 64
    stream: bool = True
    thinking: bool = False
    system: Optional[str] = None
    tools: Optional[list[dict[str, Any]]] = None
    tool_choice: Optional[str | dict[str, Any]] = None

class BackendStatus(BaseModel):
    backend: str
    url: str
    model: str
    status: str
    latency_ms: Optional[float] = None

# ── Backend Detection ─────────────────────────────────────────────────────────
async def detect_backend() -> tuple[str, str]:
    """Auto-detect which backend is running."""
    async with httpx.AsyncClient(timeout=2.0) as client:
        # Try llama-server first
        try:
            r = await client.get(f"{LLAMA_SERVER_URL}/health")
            if r.status_code == 200:
                return "llama", LLAMA_SERVER_URL
        except Exception:
            pass

        # Try Ollama
        try:
            r = await client.get(f"{OLLAMA_URL}/api/tags")
            if r.status_code == 200:
                return "ollama", OLLAMA_URL
        except Exception:
            pass

    return "none", ""


async def get_backend() -> tuple[str, str]:
    if BACKEND == "llama":
        return "llama", LLAMA_SERVER_URL
    if BACKEND == "ollama":
        return "ollama", OLLAMA_URL
    return await detect_backend()

# ── Health / Status ──────────────────────────────────────────────────────────
@app.get("/api/status")
async def status():
    import time
    backend, url = await get_backend()
    if backend == "none":
        return JSONResponse({"backend": "none", "url": "", "model": MODEL_NAME,
                             "status": "offline", "latency_ms": None})
    t0 = time.monotonic()
    async with httpx.AsyncClient(timeout=3.0) as client:
        try:
            ep = f"{url}/health" if backend == "llama" else f"{url}/api/tags"
            resp = await client.get(ep)
            latency = round((time.monotonic() - t0) * 1000, 1) if resp.status_code == 200 else None
        except Exception:
            latency = None

    return {"backend": backend, "url": url, "model": MODEL_NAME,
            "status": "online" if latency else "error", "latency_ms": latency}

# ── Chat (streaming) ──────────────────────────────────────────────────────────
def _build_llama_payload(req: ChatRequest) -> dict:
    """Build OpenAI-compatible payload for llama-server."""
    messages = []

    # System prompt with optional thinking trigger
    sys_content = req.system or "You are a helpful, precise AI assistant powered by Gemma 4 E2B."
    if req.thinking:
        sys_content = "<|think|>\n" + sys_content
    messages.append({"role": "system", "content": sys_content})

    # User messages
    for m in req.messages:
        messages.append({"role": m.role, "content": m.content})

    payload = {
        "model": MODEL_NAME,
        "messages": messages,
        "max_tokens": req.max_tokens,
        "temperature": req.temperature,
        "top_p": req.top_p,
        "top_k": req.top_k,
        "stream": req.stream,
    }
    if req.tools:
        payload["tools"] = req.tools
    if req.tool_choice is not None:
        payload["tool_choice"] = req.tool_choice
    return payload

def _build_ollama_payload(req: ChatRequest) -> dict:
    """Build Ollama chat payload."""
    messages = []
    sys_content = req.system or "You are a helpful AI assistant powered by Gemma 4 E2B."
    messages.append({"role": "system", "content": sys_content})
    for m in req.messages:
        messages.append({"role": m.role, "content": m.content})
    payload = {
        "model": MODEL_NAME,
        "messages": messages,
        "stream": req.stream,
        "options": {
            "num_predict": req.max_tokens,
            "temperature": req.temperature,
            "top_p": req.top_p,
            "top_k": req.top_k,
        }
    }
    if req.tools:
        payload["tools"] = req.tools
    if req.tool_choice is not None:
        payload["tool_choice"] = req.tool_choice
    return payload

async def _stream_llama(url: str, payload: dict):
    """Stream from llama-server OpenAI endpoint."""
    async with httpx.AsyncClient(timeout=120.0) as client:
        async with client.stream("POST", f"{url}/v1/chat/completions",
                                  json=payload) as resp:
            status = getattr(resp, "status_code", 200)
            if isinstance(status, int) and status >= 400:
                body = (await resp.aread()).decode(errors="replace")[:500]
                raise RuntimeError(f"llama-server returned HTTP {status}: {body}")
            async for line in resp.aiter_lines():
                if line.startswith("data: "):
                    data = line[6:]
                    if data == "[DONE]":
                        yield f"data: [DONE]\n\n"
                        break
                    try:
                        obj = json.loads(data)
                        delta = obj["choices"][0]["delta"].get("content", "")
                        if delta:
                            yield f"data: {json.dumps({'content': delta})}\n\n"
                        # Forward timings from llama-server's final chunk
                        if obj.get("timings"):
                            yield f"data: {json.dumps({'timings': obj['timings']})}\n\n"
                    except (KeyError, IndexError, json.JSONDecodeError) as e:
                        audit("chat.parse_error", backend="llama", error=str(e)[:120],
                              raw=data[:200])

async def _stream_ollama(url: str, payload: dict):
    """Stream from Ollama endpoint."""
    async with httpx.AsyncClient(timeout=120.0) as client:
        async with client.stream("POST", f"{url}/api/chat", json=payload) as resp:
            status = getattr(resp, "status_code", 200)
            if isinstance(status, int) and status >= 400:
                body = (await resp.aread()).decode(errors="replace")[:500]
                raise RuntimeError(f"Ollama returned HTTP {status}: {body}")
            async for line in resp.aiter_lines():
                if not line.strip():
                    continue
                try:
                    obj = json.loads(line)
                    content = obj.get("message", {}).get("content", "")
                    if content:
                        yield f"data: {json.dumps({'content': content})}\n\n"
                    if obj.get("done"):
                        yield f"data: [DONE]\n\n"
                        break
                except json.JSONDecodeError as e:
                    audit("chat.parse_error", backend="ollama", error=str(e)[:120],
                          raw=line[:200])

@app.post("/api/chat")
async def chat(req: ChatRequest):
    backend, url = await get_backend()
    if backend == "none":
        METRICS["errors"] += 1
        audit("chat.error", error="no_backend")
        raise HTTPException(503, "No backend running. Start llama-server or Ollama.")

    METRICS["requests"] += 1
    has_image = any(isinstance(m.content, list) and
                    any(p.get("type") in ("image_url", "image") for p in m.content if isinstance(p, dict))
                    for m in req.messages)
    has_audio = any(isinstance(m.content, list) and
                    any(p.get("type") in ("audio_url", "input_audio", "audio") for p in m.content if isinstance(p, dict))
                    for m in req.messages)
    audit("chat.request", backend=backend, messages=len(req.messages),
          max_tokens=req.max_tokens, temperature=req.temperature,
          thinking=req.thinking, image=has_image, audio=has_audio)

    if backend == "llama":
        payload = _build_llama_payload(req)
        inner = _stream_llama(url, payload)
    else:
        payload = _build_ollama_payload(req)
        inner = _stream_ollama(url, payload)

    async def instrumented():
        t0 = time.monotonic()
        chunks = 0
        timings = None
        try:
            async for sse in inner:
                # Inspect for timings without disturbing the stream
                if '"timings"' in sse:
                    try:
                        timings = json.loads(sse[6:].strip()).get("timings")
                    except Exception:
                        pass
                elif '"content"' in sse:
                    chunks += 1
                yield sse
        except Exception as e:
            METRICS["errors"] += 1
            audit("chat.error", error=str(e)[:200], backend=backend)
            yield f"data: {json.dumps({'error': str(e)[:200]})}\n\n"
            return
        dur = round(time.monotonic() - t0, 2)
        METRICS["completions"] += 1
        entry = {"backend": backend, "duration_s": dur, "chunks": chunks}
        if timings:
            tok = timings.get("predicted_n", 0)
            entry.update(tokens=tok,
                         tps=round(timings.get("predicted_per_second", 0), 1),
                         prompt_tps=round(timings.get("prompt_per_second", 0), 1))
            METRICS["total_tokens"] += tok
            METRICS["total_gen_ms"] += timings.get("predicted_ms", 0)
        audit("chat.complete", **entry)

    return StreamingResponse(instrumented(), media_type="text/event-stream",
                              headers={"X-Accel-Buffering": "no",
                                       "Cache-Control": "no-cache"})

# ── Audit endpoints ───────────────────────────────────────────────────────────
@app.get("/api/logs")
async def get_logs(limit: int = 100):
    """Return most recent audit events, newest first."""
    items = list(AUDIT_BUFFER)[-limit:]
    items.reverse()
    return {"logs": items, "total_buffered": len(AUDIT_BUFFER),
            "file": str(AUDIT_FILE)}

@app.delete("/api/logs")
async def clear_logs():
    """Clear in-memory buffer (JSONL file is preserved)."""
    n = len(AUDIT_BUFFER)
    AUDIT_BUFFER.clear()
    audit("logs.cleared", cleared=n)
    return {"cleared": n}

@app.get("/api/metrics")
async def get_metrics():
    """Aggregate usage metrics since server start."""
    gen_s = METRICS["total_gen_ms"] / 1000
    avg_tps = round(METRICS["total_tokens"] / gen_s, 1) if gen_s > 0 else None
    return {**METRICS,
            "avg_tps": avg_tps,
            "uptime_s": round(time.time() - SERVER_START)}

# ── Image upload → base64 ─────────────────────────────────────────────────────
async def _read_limited_upload(file: UploadFile, max_bytes: int, label: str) -> bytes:
    data = await file.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise HTTPException(413, f"{label} too large. Max is {max_bytes // (1024 * 1024)} MB.")
    if not data:
        raise HTTPException(400, f"{label} upload is empty.")
    return data

@app.post("/api/upload/image")
async def upload_image(file: UploadFile = File(...)):
    """Accept image upload, return base64 data URL for embedding in messages."""
    data = await _read_limited_upload(file, MAX_IMAGE_BYTES, "Image")
    mime = file.content_type or "image/png"

    try:
        from PIL import Image
        img = Image.open(BytesIO(data))
        img.verify()
        img = Image.open(BytesIO(data))
        mime = Image.MIME.get(img.format, mime if mime.startswith("image/") else "image/png")

        # Resize large images to save tokens
        max_dim = 1024
        if max(img.size) > max_dim:
            img.thumbnail((max_dim, max_dim), Image.LANCZOS)
            buf = BytesIO()
            img.save(buf, format="PNG", optimize=True)
            data = buf.getvalue()
            mime = "image/png"
    except ImportError:
        if not (mime or "").startswith("image/"):
            raise HTTPException(400, "Unsupported image type.")
    except Exception as e:
        raise HTTPException(400, f"Invalid image upload: {str(e)[:120]}")

    b64 = base64.b64encode(data).decode()
    audit("upload.image", size_kb=round(len(data) / 1024, 1), mime=mime)
    return {"data_url": f"data:{mime};base64,{b64}", "mime": mime,
            "size_kb": round(len(data) / 1024, 1)}

# ── Audio upload → base64 ─────────────────────────────────────────────────────
@app.post("/api/upload/audio")
async def upload_audio(file: UploadFile = File(...)):
    """Accept audio upload ≤30s. Return base64 data URL."""
    data = await _read_limited_upload(file, MAX_AUDIO_BYTES, "Audio")
    mime = file.content_type or "audio/wav"
    if not mime.startswith("audio/"):
        raise HTTPException(400, "Unsupported audio type.")

    duration_s = None
    try:
        import wave, io
        looks_like_wav = data[:4] == b"RIFF" and data[8:12] == b"WAVE"
        if looks_like_wav or "wav" in (file.filename or "").lower() or "wav" in mime:
            with wave.open(io.BytesIO(data)) as wf:
                duration_s = wf.getnframes() / wf.getframerate()
                if duration_s > MAX_AUDIO_SECONDS:
                    raise HTTPException(400, f"Audio too long ({duration_s:.1f}s). Max is {MAX_AUDIO_SECONDS:g}s.")
    except wave.Error:
        if "wav" in (file.filename or "").lower() or "wav" in mime:
            raise HTTPException(400, "Invalid WAV audio upload.")

    b64 = base64.b64encode(data).decode()
    audit("upload.audio", size_kb=round(len(data) / 1024, 1), mime=mime,
          duration_s=duration_s)
    return {"data_url": f"data:{mime};base64,{b64}", "mime": mime,
            "size_kb": round(len(data) / 1024, 1),
            "duration_s": duration_s}

# ── Serve frontend ────────────────────────────────────────────────────────────
@app.get("/", response_class=HTMLResponse)
async def serve_ui():
    ui_path = Path(__file__).parent / "ui.html"
    if ui_path.exists():
        return HTMLResponse(ui_path.read_text())
    return HTMLResponse("<h1>ui.html not found. Place ui.html next to server.py</h1>", 404)

# ── Main ──────────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    import uvicorn
    print(f"""
╔══════════════════════════════════════════════════════╗
║        Gemma 4 E2B QAT GGUF — Local UI Server        ║
╠══════════════════════════════════════════════════════╣
║  UI  →  http://localhost:{PORT}                        ║
║  API →  http://localhost:{PORT}/api/chat               ║
╠══════════════════════════════════════════════════════╣
║  BEFORE STARTING: run llama-server or Ollama:         ║
║                                                        ║
║  llama-server -hf \\                                  ║
║    google/gemma-4-E2B-it-qat-q4_0-gguf:Q4_0 \\       ║
║    --port 8081 --ctx-size 32768                        ║
║                                                        ║
║  OR:  ollama run \\                                    ║
║    hf.co/google/gemma-4-E2B-it-qat-q4_0-gguf:Q4_0   ║
╚══════════════════════════════════════════════════════╝
""")
    uvicorn.run("server:app", host=HOST, port=PORT, reload=False)
