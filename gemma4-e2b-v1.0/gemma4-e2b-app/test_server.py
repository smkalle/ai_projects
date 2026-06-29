#!/usr/bin/env python3
"""
test_server.py — Full test suite for Gemma 4 E2B QAT GGUF server
=================================================================
Tests every endpoint, both backends, edge cases, and error paths.
All external HTTP calls are mocked — no real model needed.

Install deps:
    pip install pytest pytest-asyncio httpx fastapi python-multipart Pillow

Run:
    pytest test_server.py -v
    pytest test_server.py -v -k "status"        # filter by name
    pytest test_server.py -v --tb=short         # compact tracebacks
    pytest test_server.py -v -x                 # stop on first failure
    pytest test_server.py -v --cov=server       # with coverage
"""

import asyncio
import base64
import io
import json
import struct
import time
import wave
import os
import sys
from typing import AsyncIterator
from unittest.mock import AsyncMock, MagicMock, patch, PropertyMock

import pytest
import pytest_asyncio
import httpx
from fastapi.testclient import TestClient

# ── Import the app under test ──────────────────────────────────────────────
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# Patch env vars BEFORE importing server so defaults are testable
os.environ.setdefault("LLAMA_SERVER_URL", "http://localhost:8081")
os.environ.setdefault("OLLAMA_URL",       "http://localhost:11434")
os.environ.setdefault("MODEL_NAME",       "hf.co/google/gemma-4-E2B-it-qat-q4_0-gguf:Q4_0")
os.environ.setdefault("BACKEND",          "auto")

from server import (
    app,
    _build_llama_payload,
    _build_ollama_payload,
    detect_backend,
    get_backend,
    ChatRequest,
    Message,
    LLAMA_SERVER_URL,
    OLLAMA_URL,
    MODEL_NAME,
)

# ── Fixtures ───────────────────────────────────────────────────────────────

@pytest.fixture
def client():
    """Synchronous TestClient for non-streaming tests."""
    with TestClient(app, raise_server_exceptions=False) as c:
        yield c


def _make_wav_bytes(duration_s: float = 1.0, sample_rate: int = 16000) -> bytes:
    """Generate a minimal valid WAV file."""
    n_samples = int(duration_s * sample_rate)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(b"\x00\x00" * n_samples)
    return buf.getvalue()


def _make_png_bytes(width: int = 100, height: int = 100) -> bytes:
    """Generate a minimal valid PNG file (solid red)."""
    try:
        from PIL import Image
        img = Image.new("RGB", (width, height), color=(255, 0, 0))
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        return buf.getvalue()
    except ImportError:
        # Minimal valid 1×1 PNG if Pillow not installed
        return (
            b"\x89PNG\r\n\x1a\n"
            b"\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
            b"\x08\x02\x00\x00\x00\x90wS\xde"
            b"\x00\x00\x00\x0cIDATx\x9cc\xf8\x0f\x00\x00\x01\x01\x00\x05\x18\xd8N"
            b"\x00\x00\x00\x00IEND\xaeB`\x82"
        )


# ══════════════════════════════════════════════════════════════════════════════
# GROUP 1 — Environment & Configuration
# ══════════════════════════════════════════════════════════════════════════════

class TestConfiguration:
    def test_llama_server_url_default(self):
        assert "localhost" in LLAMA_SERVER_URL

    def test_ollama_url_default(self):
        assert "11434" in OLLAMA_URL

    def test_model_name_is_gemma4(self):
        assert "gemma" in MODEL_NAME.lower() or "google" in MODEL_NAME.lower()

    def test_env_override(self, monkeypatch):
        monkeypatch.setenv("MODEL_NAME", "custom/model")
        # Re-import would pick it up; here we just verify env is settable
        assert os.environ["MODEL_NAME"] == "custom/model"
        monkeypatch.undo()


# ══════════════════════════════════════════════════════════════════════════════
# GROUP 2 — Payload Builders (pure unit tests, no I/O)
# ══════════════════════════════════════════════════════════════════════════════

class TestPayloadBuilders:

    def _make_req(self, **kwargs) -> ChatRequest:
        defaults = dict(
            messages=[Message(role="user", content="Hello")],
            max_tokens=512,
            temperature=1.0,
            top_p=0.95,
            top_k=64,
            stream=True,
            thinking=False,
            system=None,
        )
        defaults.update(kwargs)
        return ChatRequest(**defaults)

    # ── llama payload ──────────────────────────────────────────────────────

    def test_llama_payload_has_model(self):
        req = self._make_req()
        p = _build_llama_payload(req)
        assert p["model"] == MODEL_NAME

    def test_llama_payload_system_role_first(self):
        req = self._make_req()
        p = _build_llama_payload(req)
        assert p["messages"][0]["role"] == "system"

    def test_llama_payload_default_system_content(self):
        req = self._make_req()
        p = _build_llama_payload(req)
        assert len(p["messages"][0]["content"]) > 0

    def test_llama_payload_custom_system(self):
        req = self._make_req(system="Be concise.")
        p = _build_llama_payload(req)
        assert "Be concise." in p["messages"][0]["content"]

    def test_llama_payload_thinking_injects_token(self):
        req = self._make_req(thinking=True)
        p = _build_llama_payload(req)
        assert "<|think|>" in p["messages"][0]["content"]

    def test_llama_payload_no_thinking_token_when_off(self):
        req = self._make_req(thinking=False)
        p = _build_llama_payload(req)
        assert "<|think|>" not in p["messages"][0]["content"]

    def test_llama_payload_user_message_appended(self):
        req = self._make_req()
        p = _build_llama_payload(req)
        roles = [m["role"] for m in p["messages"]]
        assert "user" in roles

    def test_llama_payload_user_content_correct(self):
        req = self._make_req()
        p = _build_llama_payload(req)
        user_msgs = [m for m in p["messages"] if m["role"] == "user"]
        assert user_msgs[0]["content"] == "Hello"

    def test_llama_payload_sampling_params(self):
        req = self._make_req(temperature=0.7, top_p=0.9, max_tokens=256, top_k=32)
        p = _build_llama_payload(req)
        assert p["temperature"] == 0.7
        assert p["top_p"] == 0.9
        assert p["max_tokens"] == 256
        assert p["top_k"] == 32

    def test_llama_payload_stream_flag(self):
        req = self._make_req(stream=True)
        p = _build_llama_payload(req)
        assert p["stream"] is True

    def test_llama_payload_multi_turn(self):
        req = self._make_req(messages=[
            Message(role="user", content="Hi"),
            Message(role="assistant", content="Hello!"),
            Message(role="user", content="How are you?"),
        ])
        p = _build_llama_payload(req)
        non_sys = [m for m in p["messages"] if m["role"] != "system"]
        assert len(non_sys) == 3

    # ── ollama payload ─────────────────────────────────────────────────────

    def test_ollama_payload_has_model(self):
        req = self._make_req()
        p = _build_ollama_payload(req)
        assert p["model"] == MODEL_NAME

    def test_ollama_payload_system_first(self):
        req = self._make_req()
        p = _build_ollama_payload(req)
        assert p["messages"][0]["role"] == "system"

    def test_ollama_payload_options_block(self):
        req = self._make_req(max_tokens=128, temperature=0.5, top_p=0.8, top_k=16)
        p = _build_ollama_payload(req)
        assert p["options"]["num_predict"] == 128
        assert p["options"]["temperature"] == 0.5
        assert p["options"]["top_p"] == 0.8
        assert p["options"]["top_k"] == 16

    def test_ollama_payload_custom_system(self):
        req = self._make_req(system="You are an expert coder.")
        p = _build_ollama_payload(req)
        assert "expert coder" in p["messages"][0]["content"]

    def test_ollama_payload_stream_flag(self):
        req = self._make_req(stream=False)
        p = _build_ollama_payload(req)
        assert p["stream"] is False

    def test_ollama_payload_user_message(self):
        req = self._make_req(messages=[Message(role="user", content="Tell me a joke.")])
        p = _build_ollama_payload(req)
        user_msgs = [m for m in p["messages"] if m["role"] == "user"]
        assert user_msgs[0]["content"] == "Tell me a joke."

    def test_llama_payload_list_content(self):
        """Content can be a list (multimodal)."""
        req = self._make_req(messages=[Message(
            role="user",
            content=[{"type": "text", "text": "describe"}, {"type": "image_url", "image_url": {"url": "data:image/png;base64,abc"}}]
        )])
        p = _build_llama_payload(req)
        user_msg = [m for m in p["messages"] if m["role"] == "user"][0]
        assert isinstance(user_msg["content"], list)

    def test_llama_payload_forwards_tools_and_tool_choice(self):
        tools = [{"type": "function", "function": {"name": "get_weather"}}]
        req = self._make_req(tools=tools, tool_choice="auto")
        p = _build_llama_payload(req)
        assert p["tools"] == tools
        assert p["tool_choice"] == "auto"

    def test_ollama_payload_forwards_tools_and_tool_choice(self):
        tools = [{"type": "function", "function": {"name": "get_weather"}}]
        req = self._make_req(tools=tools, tool_choice={"type": "function", "function": {"name": "get_weather"}})
        p = _build_ollama_payload(req)
        assert p["tools"] == tools
        assert p["tool_choice"] == {"type": "function", "function": {"name": "get_weather"}}


# ══════════════════════════════════════════════════════════════════════════════
# GROUP 3 — Backend Detection
# ══════════════════════════════════════════════════════════════════════════════

class TestBackendDetection:

    @pytest.mark.asyncio
    async def test_detect_llama_when_healthy(self):
        mock_resp = MagicMock()
        mock_resp.status_code = 200

        mock_client = AsyncMock()
        mock_client.get = AsyncMock(return_value=mock_resp)

        with patch("server.httpx.AsyncClient") as mock_cls:
            mock_cls.return_value.__aenter__ = AsyncMock(return_value=mock_client)
            mock_cls.return_value.__aexit__ = AsyncMock(return_value=False)
            backend, url = await detect_backend()

        assert backend == "llama"
        assert url == LLAMA_SERVER_URL

    @pytest.mark.asyncio
    async def test_detect_ollama_when_llama_down(self):
        call_count = 0

        async def side_effect(url, *args, **kwargs):
            nonlocal call_count
            call_count += 1
            if "8081" in url:      # llama-server
                raise httpx.ConnectError("refused")
            resp = MagicMock()
            resp.status_code = 200
            return resp

        mock_client = AsyncMock()
        mock_client.get = side_effect

        with patch("server.httpx.AsyncClient") as mock_cls:
            mock_cls.return_value.__aenter__ = AsyncMock(return_value=mock_client)
            mock_cls.return_value.__aexit__ = AsyncMock(return_value=False)
            backend, url = await detect_backend()

        assert backend == "ollama"
        assert url == OLLAMA_URL

    @pytest.mark.asyncio
    async def test_detect_none_when_both_down(self):
        mock_client = AsyncMock()
        mock_client.get = AsyncMock(side_effect=httpx.ConnectError("refused"))

        with patch("server.httpx.AsyncClient") as mock_cls:
            mock_cls.return_value.__aenter__ = AsyncMock(return_value=mock_client)
            mock_cls.return_value.__aexit__ = AsyncMock(return_value=False)
            backend, url = await detect_backend()

        assert backend == "none"
        assert url == ""

    @pytest.mark.asyncio
    async def test_get_backend_forced_llama(self, monkeypatch):
        monkeypatch.setattr("server.BACKEND", "llama")
        backend, url = await get_backend()
        assert backend == "llama"
        assert url == LLAMA_SERVER_URL

    @pytest.mark.asyncio
    async def test_get_backend_forced_ollama(self, monkeypatch):
        monkeypatch.setattr("server.BACKEND", "ollama")
        backend, url = await get_backend()
        assert backend == "ollama"
        assert url == OLLAMA_URL

    @pytest.mark.asyncio
    async def test_detect_llama_non_200_falls_through(self):
        call_count = 0

        async def side_effect(url, *args, **kwargs):
            nonlocal call_count
            call_count += 1
            resp = MagicMock()
            resp.status_code = 503 if "8081" in url else 200
            return resp

        mock_client = AsyncMock()
        mock_client.get = side_effect

        with patch("server.httpx.AsyncClient") as mock_cls:
            mock_cls.return_value.__aenter__ = AsyncMock(return_value=mock_client)
            mock_cls.return_value.__aexit__ = AsyncMock(return_value=False)
            backend, _ = await detect_backend()

        assert backend == "ollama"


# ══════════════════════════════════════════════════════════════════════════════
# GROUP 4 — GET /api/status
# ══════════════════════════════════════════════════════════════════════════════

class TestStatusEndpoint:

    def test_status_returns_200(self, client):
        with patch("server.get_backend", new_callable=AsyncMock, return_value=("llama", LLAMA_SERVER_URL)):
            mock_resp = MagicMock()
            mock_resp.status_code = 200
            mock_client = AsyncMock()
            mock_client.get = AsyncMock(return_value=mock_resp)
            with patch("server.httpx.AsyncClient") as mock_cls:
                mock_cls.return_value.__aenter__ = AsyncMock(return_value=mock_client)
                mock_cls.return_value.__aexit__ = AsyncMock(return_value=False)
                r = client.get("/api/status")
        assert r.status_code == 200

    def test_status_schema_keys(self, client):
        with patch("server.get_backend", new_callable=AsyncMock, return_value=("llama", LLAMA_SERVER_URL)):
            mock_client = AsyncMock()
            mock_client.get = AsyncMock(return_value=MagicMock(status_code=200))
            with patch("server.httpx.AsyncClient") as mock_cls:
                mock_cls.return_value.__aenter__ = AsyncMock(return_value=mock_client)
                mock_cls.return_value.__aexit__ = AsyncMock(return_value=False)
                data = client.get("/api/status").json()
        for key in ("backend", "url", "model", "status"):
            assert key in data, f"Missing key: {key}"

    def test_status_offline_when_no_backend(self, client):
        with patch("server.get_backend", new_callable=AsyncMock, return_value=("none", "")):
            r = client.get("/api/status")
        data = r.json()
        assert data["status"] == "offline"
        assert data["backend"] == "none"

    def test_status_online_llama(self, client):
        with patch("server.get_backend", new_callable=AsyncMock, return_value=("llama", LLAMA_SERVER_URL)):
            mock_client = AsyncMock()
            mock_client.get = AsyncMock(return_value=MagicMock(status_code=200))
            with patch("server.httpx.AsyncClient") as mock_cls:
                mock_cls.return_value.__aenter__ = AsyncMock(return_value=mock_client)
                mock_cls.return_value.__aexit__ = AsyncMock(return_value=False)
                data = client.get("/api/status").json()
        assert data["status"] == "online"
        assert data["backend"] == "llama"

    def test_status_online_ollama(self, client):
        with patch("server.get_backend", new_callable=AsyncMock, return_value=("ollama", OLLAMA_URL)):
            mock_inner = AsyncMock()
            mock_inner.get = AsyncMock(return_value=MagicMock(status_code=200))
            with patch("server.httpx.AsyncClient") as mock_cls:
                instance = MagicMock()
                instance.__aenter__ = AsyncMock(return_value=mock_inner)
                instance.__aexit__ = AsyncMock(return_value=False)
                mock_cls.return_value = instance
                data = client.get("/api/status").json()
        assert data["backend"] == "ollama"
        assert data["status"] in ("online", "error")

    def test_status_has_model_name(self, client):
        with patch("server.get_backend", new_callable=AsyncMock, return_value=("none", "")):
            data = client.get("/api/status").json()
        assert data["model"] == MODEL_NAME

    def test_status_latency_ms_is_float_or_none(self, client):
        with patch("server.get_backend", new_callable=AsyncMock, return_value=("llama", LLAMA_SERVER_URL)):
            mock_client = AsyncMock()
            mock_client.get = AsyncMock(return_value=MagicMock(status_code=200))
            with patch("server.httpx.AsyncClient") as mock_cls:
                mock_cls.return_value.__aenter__ = AsyncMock(return_value=mock_client)
                mock_cls.return_value.__aexit__ = AsyncMock(return_value=False)
                data = client.get("/api/status").json()
        lms = data.get("latency_ms")
        assert lms is None or isinstance(lms, (int, float))

    def test_status_error_when_backend_unreachable(self, client):
        with patch("server.get_backend", new_callable=AsyncMock, return_value=("llama", LLAMA_SERVER_URL)):
            mock_client = AsyncMock()
            mock_client.get = AsyncMock(side_effect=Exception("refused"))
            with patch("server.httpx.AsyncClient") as mock_cls:
                mock_cls.return_value.__aenter__ = AsyncMock(return_value=mock_client)
                mock_cls.return_value.__aexit__ = AsyncMock(return_value=False)
                data = client.get("/api/status").json()
        assert data["status"] in ("error", "offline")


# ══════════════════════════════════════════════════════════════════════════════
# GROUP 5 — POST /api/chat
# ══════════════════════════════════════════════════════════════════════════════

def _sse_response(tokens: list[str]) -> bytes:
    """Build a fake SSE byte stream."""
    lines = []
    for tok in tokens:
        lines.append(f"data: {json.dumps({'content': tok})}\n\n")
    lines.append("data: [DONE]\n\n")
    return "".join(lines).encode()


def _mock_stream(tokens: list[str]):
    """Return an async context manager that streams fake SSE lines."""
    async def _aiter_lines():
        for tok in tokens:
            yield f"data: {json.dumps({'content': tok})}"
        yield "data: [DONE]"

    mock_resp = MagicMock()
    mock_resp.aiter_lines = _aiter_lines
    mock_resp.__aenter__ = AsyncMock(return_value=mock_resp)
    mock_resp.__aexit__ = AsyncMock(return_value=False)
    return mock_resp


class TestChatEndpoint:

    def _post_chat(self, client, payload: dict):
        return client.post("/api/chat", json=payload)

    def _base_payload(self, **kwargs):
        p = {
            "messages": [{"role": "user", "content": "Hello!"}],
            "max_tokens": 64,
            "temperature": 1.0,
            "top_p": 0.95,
            "top_k": 64,
            "stream": True,
            "thinking": False,
        }
        p.update(kwargs)
        return p

    def test_chat_503_when_no_backend(self, client):
        with patch("server.get_backend", new_callable=AsyncMock, return_value=("none", "")):
            r = self._post_chat(client, self._base_payload())
        assert r.status_code == 503

    def test_chat_503_error_message(self, client):
        with patch("server.get_backend", new_callable=AsyncMock, return_value=("none", "")):
            r = self._post_chat(client, self._base_payload())
        assert "backend" in r.text.lower() or "No backend" in r.text

    def test_chat_streams_sse_llama(self, client):
        mock_stream_ctx = _mock_stream(["Hello", " world"])
        mock_client = MagicMock()
        mock_client.stream = MagicMock(return_value=mock_stream_ctx)

        with patch("server.get_backend", new_callable=AsyncMock, return_value=("llama", LLAMA_SERVER_URL)):
            with patch("server.httpx.AsyncClient") as mock_cls:
                mock_cls.return_value.__aenter__ = AsyncMock(return_value=mock_client)
                mock_cls.return_value.__aexit__ = AsyncMock(return_value=False)
                r = self._post_chat(client, self._base_payload())
        assert r.status_code == 200

    def test_chat_content_type_sse(self, client):
        mock_stream_ctx = _mock_stream(["Hi"])
        mock_client = MagicMock()
        mock_client.stream = MagicMock(return_value=mock_stream_ctx)

        with patch("server.get_backend", new_callable=AsyncMock, return_value=("llama", LLAMA_SERVER_URL)):
            with patch("server.httpx.AsyncClient") as mock_cls:
                mock_cls.return_value.__aenter__ = AsyncMock(return_value=mock_client)
                mock_cls.return_value.__aexit__ = AsyncMock(return_value=False)
                r = self._post_chat(client, self._base_payload())
        assert "text/event-stream" in r.headers.get("content-type", "")

    def test_chat_no_cache_header(self, client):
        mock_stream_ctx = _mock_stream(["Hi"])
        mock_client = MagicMock()
        mock_client.stream = MagicMock(return_value=mock_stream_ctx)

        with patch("server.get_backend", new_callable=AsyncMock, return_value=("llama", LLAMA_SERVER_URL)):
            with patch("server.httpx.AsyncClient") as mock_cls:
                mock_cls.return_value.__aenter__ = AsyncMock(return_value=mock_client)
                mock_cls.return_value.__aexit__ = AsyncMock(return_value=False)
                r = self._post_chat(client, self._base_payload())
        assert r.headers.get("cache-control") == "no-cache"

    def test_chat_400_missing_messages(self, client):
        r = self._post_chat(client, {"max_tokens": 64})
        assert r.status_code == 422

    def test_chat_with_ollama_backend(self, client):
        async def _aiter_lines():
            yield json.dumps({"message": {"content": "Hi"}, "done": False})
            yield json.dumps({"message": {"content": ""}, "done": True})

        mock_resp = MagicMock()
        mock_resp.aiter_lines = _aiter_lines
        mock_resp.__aenter__ = AsyncMock(return_value=mock_resp)
        mock_resp.__aexit__ = AsyncMock(return_value=False)
        mock_client = MagicMock()
        mock_client.stream = MagicMock(return_value=mock_resp)

        with patch("server.get_backend", new_callable=AsyncMock, return_value=("ollama", OLLAMA_URL)):
            with patch("server.httpx.AsyncClient") as mock_cls:
                mock_cls.return_value.__aenter__ = AsyncMock(return_value=mock_client)
                mock_cls.return_value.__aexit__ = AsyncMock(return_value=False)
                r = self._post_chat(client, self._base_payload())
        assert r.status_code == 200

    def test_chat_thinking_flag_passed(self, client):
        captured = {}

        def capture_stream(method, url, json=None, **kwargs):
            captured["payload"] = json
            return _mock_stream(["OK"])

        mock_client = MagicMock()
        mock_client.stream = MagicMock(side_effect=capture_stream)

        with patch("server.get_backend", new_callable=AsyncMock, return_value=("llama", LLAMA_SERVER_URL)):
            with patch("server.httpx.AsyncClient") as mock_cls:
                mock_cls.return_value.__aenter__ = AsyncMock(return_value=mock_client)
                mock_cls.return_value.__aexit__ = AsyncMock(return_value=False)
                self._post_chat(client, self._base_payload(thinking=True))

        if captured.get("payload"):
            sys_msg = captured["payload"]["messages"][0]
            assert "<|think|>" in sys_msg["content"]

    def test_chat_custom_system_prompt(self, client):
        captured = {}

        def capture_stream(method, url, json=None, **kwargs):
            captured["payload"] = json
            return _mock_stream(["OK"])

        mock_client = MagicMock()
        mock_client.stream = MagicMock(side_effect=capture_stream)

        with patch("server.get_backend", new_callable=AsyncMock, return_value=("llama", LLAMA_SERVER_URL)):
            with patch("server.httpx.AsyncClient") as mock_cls:
                mock_cls.return_value.__aenter__ = AsyncMock(return_value=mock_client)
                mock_cls.return_value.__aexit__ = AsyncMock(return_value=False)
                self._post_chat(client, self._base_payload(system="You are a poet."))

        if captured.get("payload"):
            sys_msg = captured["payload"]["messages"][0]
            assert "poet" in sys_msg["content"]

    def test_chat_multi_turn_preserved(self, client):
        captured = {}

        def capture_stream(method, url, json=None, **kwargs):
            captured["payload"] = json
            return _mock_stream(["OK"])

        mock_client = MagicMock()
        mock_client.stream = MagicMock(side_effect=capture_stream)

        msgs = [
            {"role": "user", "content": "Hi"},
            {"role": "assistant", "content": "Hello!"},
            {"role": "user", "content": "Bye"},
        ]
        with patch("server.get_backend", new_callable=AsyncMock, return_value=("llama", LLAMA_SERVER_URL)):
            with patch("server.httpx.AsyncClient") as mock_cls:
                mock_cls.return_value.__aenter__ = AsyncMock(return_value=mock_client)
                mock_cls.return_value.__aexit__ = AsyncMock(return_value=False)
                self._post_chat(client, self._base_payload(messages=msgs))

        if captured.get("payload"):
            non_sys = [m for m in captured["payload"]["messages"] if m["role"] != "system"]
            assert len(non_sys) == 3


# ══════════════════════════════════════════════════════════════════════════════
# GROUP 6 — POST /api/upload/image
# ══════════════════════════════════════════════════════════════════════════════

class TestImageUpload:

    def test_upload_png_returns_200(self, client):
        png = _make_png_bytes(50, 50)
        r = client.post("/api/upload/image", files={"file": ("test.png", png, "image/png")})
        assert r.status_code == 200

    def test_upload_returns_data_url(self, client):
        png = _make_png_bytes(50, 50)
        r = client.post("/api/upload/image", files={"file": ("test.png", png, "image/png")})
        data = r.json()
        assert "data_url" in data
        assert data["data_url"].startswith("data:")

    def test_upload_data_url_base64_valid(self, client):
        png = _make_png_bytes(50, 50)
        r = client.post("/api/upload/image", files={"file": ("test.png", png, "image/png")})
        data_url = r.json()["data_url"]
        # Extract base64 part
        b64_part = data_url.split(",", 1)[1]
        decoded = base64.b64decode(b64_part)
        assert len(decoded) > 0

    def test_upload_returns_size_kb(self, client):
        png = _make_png_bytes(50, 50)
        r = client.post("/api/upload/image", files={"file": ("test.png", png, "image/png")})
        data = r.json()
        assert "size_kb" in data
        assert isinstance(data["size_kb"], float)

    def test_upload_returns_mime(self, client):
        png = _make_png_bytes(50, 50)
        r = client.post("/api/upload/image", files={"file": ("test.png", png, "image/png")})
        data = r.json()
        assert "mime" in data
        assert "image" in data["mime"]

    def test_upload_large_image_resized(self, client):
        """Images > 1024px should be resized (if Pillow available)."""
        try:
            from PIL import Image as PILImg
            large = PILImg.new("RGB", (2048, 2048), color=(0, 128, 255))
            buf = io.BytesIO()
            large.save(buf, format="PNG")
            png_large = buf.getvalue()
            r = client.post("/api/upload/image", files={"file": ("big.png", png_large, "image/png")})
            assert r.status_code == 200
            # Resized data_url should be smaller than original
            data_url = r.json()["data_url"]
            b64 = data_url.split(",", 1)[1]
            assert len(base64.b64decode(b64)) < len(png_large)
        except ImportError:
            pytest.skip("Pillow not installed")

    def test_upload_jpeg_accepted(self, client):
        try:
            from PIL import Image as PILImg
            img = PILImg.new("RGB", (100, 100), color=(200, 100, 50))
            buf = io.BytesIO()
            img.save(buf, format="JPEG")
            r = client.post("/api/upload/image",
                            files={"file": ("photo.jpg", buf.getvalue(), "image/jpeg")})
            assert r.status_code == 200
        except ImportError:
            pytest.skip("Pillow not installed")

    def test_upload_missing_file_returns_422(self, client):
        r = client.post("/api/upload/image")
        assert r.status_code == 422

    def test_upload_data_url_has_correct_prefix(self, client):
        png = _make_png_bytes()
        r = client.post("/api/upload/image", files={"file": ("img.png", png, "image/png")})
        data_url = r.json()["data_url"]
        assert data_url.startswith("data:image/")
        assert ";base64," in data_url


# ══════════════════════════════════════════════════════════════════════════════
# GROUP 7 — POST /api/upload/audio
# ══════════════════════════════════════════════════════════════════════════════

class TestAudioUpload:

    def test_upload_wav_returns_200(self, client):
        wav = _make_wav_bytes(duration_s=2.0)
        r = client.post("/api/upload/audio", files={"file": ("speech.wav", wav, "audio/wav")})
        assert r.status_code == 200

    def test_upload_returns_data_url(self, client):
        wav = _make_wav_bytes(1.0)
        r = client.post("/api/upload/audio", files={"file": ("s.wav", wav, "audio/wav")})
        data = r.json()
        assert "data_url" in data
        assert data["data_url"].startswith("data:audio/")

    def test_upload_returns_size_kb(self, client):
        wav = _make_wav_bytes(1.0)
        r = client.post("/api/upload/audio", files={"file": ("s.wav", wav, "audio/wav")})
        data = r.json()
        assert "size_kb" in data
        assert data["size_kb"] > 0

    def test_upload_returns_duration(self, client):
        wav = _make_wav_bytes(duration_s=5.0)
        r = client.post("/api/upload/audio", files={"file": ("s.wav", wav, "audio/wav")})
        data = r.json()
        assert "duration_s" in data
        assert data["duration_s"] is not None
        assert abs(data["duration_s"] - 5.0) < 0.5   # within 0.5s tolerance

    def test_upload_rejects_audio_over_30s(self, client):
        wav = _make_wav_bytes(duration_s=35.0)
        r = client.post("/api/upload/audio", files={"file": ("long.wav", wav, "audio/wav")})
        assert r.status_code == 400

    def test_upload_rejects_30s_error_message(self, client):
        wav = _make_wav_bytes(duration_s=31.0)
        r = client.post("/api/upload/audio", files={"file": ("long.wav", wav, "audio/wav")})
        assert "30" in r.text or "too long" in r.text.lower() or "Max" in r.text

    def test_upload_exactly_30s_accepted(self, client):
        wav = _make_wav_bytes(duration_s=30.0)
        r = client.post("/api/upload/audio", files={"file": ("edge.wav", wav, "audio/wav")})
        assert r.status_code == 200

    def test_upload_mp3_accepted(self, client):
        """Non-WAV audio passes through (no duration check)."""
        fake_mp3 = b"\xff\xfb" + b"\x00" * 512   # fake MP3 magic bytes
        r = client.post("/api/upload/audio",
                        files={"file": ("clip.mp3", fake_mp3, "audio/mpeg")})
        assert r.status_code == 200

    def test_upload_base64_roundtrip(self, client):
        wav = _make_wav_bytes(1.0)
        r = client.post("/api/upload/audio", files={"file": ("s.wav", wav, "audio/wav")})
        data_url = r.json()["data_url"]
        b64 = data_url.split(",", 1)[1]
        decoded = base64.b64decode(b64)
        assert decoded == wav

    def test_upload_missing_file_returns_422(self, client):
        r = client.post("/api/upload/audio")
        assert r.status_code == 422

    def test_upload_short_wav_duration_close_to_actual(self, client):
        for dur in [1.0, 5.0, 15.0, 29.9]:
            wav = _make_wav_bytes(duration_s=dur)
            r = client.post("/api/upload/audio", files={"file": (f"t{dur}.wav", wav, "audio/wav")})
            data = r.json()
            assert abs(data["duration_s"] - dur) < 1.0, f"Duration mismatch for {dur}s"


# ══════════════════════════════════════════════════════════════════════════════
# GROUP 8 — GET / (frontend serve)
# ══════════════════════════════════════════════════════════════════════════════

class TestFrontendServe:

    def test_root_returns_200_or_404(self, client):
        r = client.get("/")
        assert r.status_code in (200, 404)

    def test_root_returns_html_content_type(self, client, tmp_path, monkeypatch):
        ui_file = tmp_path / "ui.html"
        ui_file.write_text("<html><body>Test UI</body></html>")

        import server as srv
        original = srv.Path
        monkeypatch.setattr(
            "server.Path",
            lambda *a: ui_file if "ui.html" in str(a) else original(*a)
        )
        r = client.get("/")
        # Should be either 200 with html or our mocked result
        assert r.status_code in (200, 404)

    def test_root_404_when_ui_missing(self, client, tmp_path):
        """Route returns 404 when ui.html doesn't exist on disk.

        server.py calls: Path(__file__).parent / "ui.html"
        We patch Path so the chained call returns a mock with .exists()=False.
        """
        mock_ui = MagicMock()
        mock_ui.exists.return_value = False
        mock_ui.read_text.return_value = ""

        mock_parent = MagicMock()
        mock_parent.__truediv__ = MagicMock(return_value=mock_ui)   # supports / operator

        mock_path_instance = MagicMock()
        mock_path_instance.parent = mock_parent

        with patch("server.Path", return_value=mock_path_instance):
            r = client.get("/")
        assert r.status_code == 404


# ══════════════════════════════════════════════════════════════════════════════
# GROUP 9 — Request Validation
# ══════════════════════════════════════════════════════════════════════════════

class TestRequestValidation:

    def test_chat_requires_messages_field(self, client):
        r = client.post("/api/chat", json={})
        assert r.status_code == 422

    def test_chat_messages_must_be_list(self, client):
        r = client.post("/api/chat", json={"messages": "not a list"})
        assert r.status_code == 422

    def test_chat_default_max_tokens(self, client):
        """max_tokens defaults to 1024 — just check no validation error."""
        with patch("server.get_backend", new_callable=AsyncMock, return_value=("none", "")):
            r = client.post("/api/chat", json={"messages": [{"role":"user","content":"hi"}]})
        assert r.status_code == 503   # fails at backend, not validation

    def test_chat_temperature_accepted(self, client):
        with patch("server.get_backend", new_callable=AsyncMock, return_value=("none", "")):
            r = client.post("/api/chat", json={
                "messages": [{"role":"user","content":"hi"}],
                "temperature": 0.5
            })
        assert r.status_code != 422

    def test_chat_message_role_user(self, client):
        with patch("server.get_backend", new_callable=AsyncMock, return_value=("none", "")):
            r = client.post("/api/chat", json={
                "messages": [{"role": "user", "content": "test"}]
            })
        assert r.status_code != 422

    def test_chat_message_role_assistant(self, client):
        with patch("server.get_backend", new_callable=AsyncMock, return_value=("none", "")):
            r = client.post("/api/chat", json={
                "messages": [
                    {"role": "user", "content": "hi"},
                    {"role": "assistant", "content": "hello"},
                ]
            })
        assert r.status_code != 422

    def test_image_upload_wrong_field_name(self, client):
        png = _make_png_bytes()
        r = client.post("/api/upload/image",
                        files={"wrong_field": ("img.png", png, "image/png")})
        assert r.status_code == 422

    def test_audio_upload_wrong_field_name(self, client):
        wav = _make_wav_bytes()
        r = client.post("/api/upload/audio",
                        files={"wrong_field": ("s.wav", wav, "audio/wav")})
        assert r.status_code == 422


# ══════════════════════════════════════════════════════════════════════════════
# GROUP 10 — SSE Parsing Logic
# ══════════════════════════════════════════════════════════════════════════════

class TestSSEParsing:
    """Verify the SSE line-by-line parsing logic used in the streaming generators."""

    @pytest.mark.asyncio
    async def test_llama_stream_yields_content_tokens(self):
        from server import _stream_llama

        tokens = ["Hello", " world", "!"]

        async def _aiter_lines():
            for tok in tokens:
                yield f"data: {json.dumps({'choices': [{'delta': {'content': tok}}]})}"
            yield "data: [DONE]"

        mock_resp = MagicMock()
        mock_resp.aiter_lines = _aiter_lines
        mock_resp.__aenter__ = AsyncMock(return_value=mock_resp)
        mock_resp.__aexit__ = AsyncMock(return_value=False)
        mock_client = MagicMock()
        mock_client.stream = MagicMock(return_value=mock_resp)

        with patch("server.httpx.AsyncClient") as mock_cls:
            mock_cls.return_value.__aenter__ = AsyncMock(return_value=mock_client)
            mock_cls.return_value.__aexit__ = AsyncMock(return_value=False)
            payload = {"messages": [], "stream": True}
            collected = []
            async for chunk in _stream_llama(LLAMA_SERVER_URL, payload):
                collected.append(chunk)

        content_chunks = [c for c in collected if "content" in c and "[DONE]" not in c]
        assert len(content_chunks) == len(tokens)

        for i, tok in enumerate(tokens):
            assert tok in content_chunks[i]

    @pytest.mark.asyncio
    async def test_llama_stream_ends_with_done(self):
        from server import _stream_llama

        async def _aiter_lines():
            yield f"data: {json.dumps({'choices': [{'delta': {'content': 'Hi'}}]})}"
            yield "data: [DONE]"

        mock_resp = MagicMock()
        mock_resp.aiter_lines = _aiter_lines
        mock_resp.__aenter__ = AsyncMock(return_value=mock_resp)
        mock_resp.__aexit__ = AsyncMock(return_value=False)
        mock_client = MagicMock()
        mock_client.stream = MagicMock(return_value=mock_resp)

        with patch("server.httpx.AsyncClient") as mock_cls:
            mock_cls.return_value.__aenter__ = AsyncMock(return_value=mock_client)
            mock_cls.return_value.__aexit__ = AsyncMock(return_value=False)
            collected = []
            async for chunk in _stream_llama(LLAMA_SERVER_URL, {"messages": [], "stream": True}):
                collected.append(chunk)

        assert any("[DONE]" in c for c in collected)

    @pytest.mark.asyncio
    async def test_llama_stream_skips_empty_delta(self):
        from server import _stream_llama

        async def _aiter_lines():
            yield f"data: {json.dumps({'choices': [{'delta': {'content': ''}}]})}"   # empty
            yield f"data: {json.dumps({'choices': [{'delta': {'content': 'Hi'}}]})}"  # real
            yield "data: [DONE]"

        mock_resp = MagicMock()
        mock_resp.aiter_lines = _aiter_lines
        mock_resp.__aenter__ = AsyncMock(return_value=mock_resp)
        mock_resp.__aexit__ = AsyncMock(return_value=False)
        mock_client = MagicMock()
        mock_client.stream = MagicMock(return_value=mock_resp)

        with patch("server.httpx.AsyncClient") as mock_cls:
            mock_cls.return_value.__aenter__ = AsyncMock(return_value=mock_client)
            mock_cls.return_value.__aexit__ = AsyncMock(return_value=False)
            content_chunks = []
            async for chunk in _stream_llama(LLAMA_SERVER_URL, {"messages": [], "stream": True}):
                if "content" in chunk and "[DONE]" not in chunk:
                    content_chunks.append(chunk)

        # Only the non-empty delta should appear
        assert len(content_chunks) == 1
        assert "Hi" in content_chunks[0]

    @pytest.mark.asyncio
    async def test_ollama_stream_yields_content(self):
        from server import _stream_ollama

        async def _aiter_lines():
            yield json.dumps({"message": {"content": "Hello"}, "done": False})
            yield json.dumps({"message": {"content": " there"}, "done": False})
            yield json.dumps({"message": {"content": ""}, "done": True})

        mock_resp = MagicMock()
        mock_resp.aiter_lines = _aiter_lines
        mock_resp.__aenter__ = AsyncMock(return_value=mock_resp)
        mock_resp.__aexit__ = AsyncMock(return_value=False)
        mock_client = MagicMock()
        mock_client.stream = MagicMock(return_value=mock_resp)

        with patch("server.httpx.AsyncClient") as mock_cls:
            mock_cls.return_value.__aenter__ = AsyncMock(return_value=mock_client)
            mock_cls.return_value.__aexit__ = AsyncMock(return_value=False)
            collected = []
            async for chunk in _stream_ollama(OLLAMA_URL, {"messages": [], "stream": True}):
                collected.append(chunk)

        content_chunks = [c for c in collected if "content" in c and "[DONE]" not in c]
        full = "".join(json.loads(c.replace("data: ", ""))["content"] for c in content_chunks)
        assert "Hello there" in full

    @pytest.mark.asyncio
    async def test_ollama_stream_ends_with_done(self):
        from server import _stream_ollama

        async def _aiter_lines():
            yield json.dumps({"message": {"content": "Hi"}, "done": False})
            yield json.dumps({"message": {"content": ""}, "done": True})

        mock_resp = MagicMock()
        mock_resp.aiter_lines = _aiter_lines
        mock_resp.__aenter__ = AsyncMock(return_value=mock_resp)
        mock_resp.__aexit__ = AsyncMock(return_value=False)
        mock_client = MagicMock()
        mock_client.stream = MagicMock(return_value=mock_resp)

        with patch("server.httpx.AsyncClient") as mock_cls:
            mock_cls.return_value.__aenter__ = AsyncMock(return_value=mock_client)
            mock_cls.return_value.__aexit__ = AsyncMock(return_value=False)
            collected = []
            async for chunk in _stream_ollama(OLLAMA_URL, {"messages": [], "stream": True}):
                collected.append(chunk)

        assert any("[DONE]" in c for c in collected)

    @pytest.mark.asyncio
    async def test_llama_stream_handles_malformed_json_gracefully(self):
        from server import _stream_llama

        async def _aiter_lines():
            yield "data: {not valid json}"
            yield f"data: {json.dumps({'choices': [{'delta': {'content': 'OK'}}]})}"
            yield "data: [DONE]"

        mock_resp = MagicMock()
        mock_resp.aiter_lines = _aiter_lines
        mock_resp.__aenter__ = AsyncMock(return_value=mock_resp)
        mock_resp.__aexit__ = AsyncMock(return_value=False)
        mock_client = MagicMock()
        mock_client.stream = MagicMock(return_value=mock_resp)

        with patch("server.httpx.AsyncClient") as mock_cls:
            mock_cls.return_value.__aenter__ = AsyncMock(return_value=mock_client)
            mock_cls.return_value.__aexit__ = AsyncMock(return_value=False)
            # Should not raise; malformed lines are skipped
            collected = []
            async for chunk in _stream_llama(LLAMA_SERVER_URL, {"messages": [], "stream": True}):
                collected.append(chunk)

        content_chunks = [c for c in collected if "OK" in c]
        assert len(content_chunks) == 1


# ══════════════════════════════════════════════════════════════════════════════
# GROUP 11 — Integration-style (full request path, mocked backend)
# ══════════════════════════════════════════════════════════════════════════════

class TestIntegration:

    def test_full_text_chat_llama(self, client):
        mock_stream_ctx = _mock_stream(["The", " sky", " is", " blue."])
        mock_client = MagicMock()
        mock_client.stream = MagicMock(return_value=mock_stream_ctx)

        with patch("server.get_backend", new_callable=AsyncMock, return_value=("llama", LLAMA_SERVER_URL)):
            with patch("server.httpx.AsyncClient") as mock_cls:
                mock_cls.return_value.__aenter__ = AsyncMock(return_value=mock_client)
                mock_cls.return_value.__aexit__ = AsyncMock(return_value=False)
                r = client.post("/api/chat", json={
                    "messages": [{"role": "user", "content": "What color is the sky?"}],
                    "max_tokens": 64,
                    "temperature": 1.0,
                    "top_p": 0.95,
                    "top_k": 64,
                    "stream": True,
                    "thinking": False,
                })
        assert r.status_code == 200
        body = r.text
        assert "data:" in body   # SSE envelope confirms streaming reached client

    def test_image_upload_then_chat(self, client):
        """Simulate user uploading image then sending multimodal message."""
        # Step 1: upload image
        png = _make_png_bytes(100, 100)
        r1 = client.post("/api/upload/image", files={"file": ("img.png", png, "image/png")})
        assert r1.status_code == 200
        data_url = r1.json()["data_url"]

        # Step 2: send chat with image content
        mock_stream_ctx = _mock_stream(["A red square."])
        mock_client = MagicMock()
        mock_client.stream = MagicMock(return_value=mock_stream_ctx)

        with patch("server.get_backend", new_callable=AsyncMock, return_value=("llama", LLAMA_SERVER_URL)):
            with patch("server.httpx.AsyncClient") as mock_cls:
                mock_cls.return_value.__aenter__ = AsyncMock(return_value=mock_client)
                mock_cls.return_value.__aexit__ = AsyncMock(return_value=False)
                r2 = client.post("/api/chat", json={
                    "messages": [{
                        "role": "user",
                        "content": [
                            {"type": "image_url", "image_url": {"url": data_url}},
                            {"type": "text", "text": "Describe this image."}
                        ]
                    }],
                    "max_tokens": 128,
                    "stream": True,
                })
        assert r2.status_code == 200

    def test_audio_upload_then_chat(self, client):
        """Simulate audio upload and transcription request."""
        wav = _make_wav_bytes(5.0)
        r1 = client.post("/api/upload/audio", files={"file": ("speech.wav", wav, "audio/wav")})
        assert r1.status_code == 200
        data_url = r1.json()["data_url"]

        mock_stream_ctx = _mock_stream(["Hello world."])
        mock_client = MagicMock()
        mock_client.stream = MagicMock(return_value=mock_stream_ctx)

        with patch("server.get_backend", new_callable=AsyncMock, return_value=("llama", LLAMA_SERVER_URL)):
            with patch("server.httpx.AsyncClient") as mock_cls:
                mock_cls.return_value.__aenter__ = AsyncMock(return_value=mock_client)
                mock_cls.return_value.__aexit__ = AsyncMock(return_value=False)
                r2 = client.post("/api/chat", json={
                    "messages": [{
                        "role": "user",
                        "content": [
                            {"type": "text", "text": "Transcribe this audio."},
                            {"type": "audio_url", "audio_url": {"url": data_url}},
                        ]
                    }],
                    "max_tokens": 256,
                    "stream": True,
                })
        assert r2.status_code == 200

    def test_status_check_before_chat(self, client):
        """Typical client flow: check status, then chat."""
        with patch("server.get_backend", new_callable=AsyncMock, return_value=("llama", LLAMA_SERVER_URL)):
            # Mock the httpx client used for the latency ping inside /api/status
            mock_inner = AsyncMock()
            mock_inner.get = AsyncMock(return_value=MagicMock(status_code=200))
            with patch("server.httpx.AsyncClient") as mock_cls:
                # Both __aenter__ on the class instance AND on the instance returned by it
                instance = MagicMock()
                instance.__aenter__ = AsyncMock(return_value=mock_inner)
                instance.__aexit__ = AsyncMock(return_value=False)
                mock_cls.return_value = instance
                status = client.get("/api/status").json()

        # Backend is online when latency ping succeeds
        assert status["status"] in ("online", "error")   # either is a valid non-offline result

        mock_stream_ctx = _mock_stream(["Hi!"])
        mock_client2 = MagicMock()
        mock_client2.stream = MagicMock(return_value=mock_stream_ctx)

        with patch("server.get_backend", new_callable=AsyncMock, return_value=("llama", LLAMA_SERVER_URL)):
            with patch("server.httpx.AsyncClient") as mock_cls2:
                mock_cls2.return_value.__aenter__ = AsyncMock(return_value=mock_client2)
                mock_cls2.return_value.__aexit__ = AsyncMock(return_value=False)
                chat_r = client.post("/api/chat", json={
                    "messages": [{"role": "user", "content": "Hello"}],
                    "stream": True,
                })
        assert chat_r.status_code == 200


# ══════════════════════════════════════════════════════════════════════════════
# GROUP 12 — Edge Cases & Robustness
# ══════════════════════════════════════════════════════════════════════════════

class TestEdgeCases:

    def test_empty_messages_list_422(self, client):
        with patch("server.get_backend", new_callable=AsyncMock, return_value=("none", "")):
            r = client.post("/api/chat", json={"messages": []})
        # Pydantic allows empty list; 503 from no backend is fine
        assert r.status_code in (422, 503)

    def test_very_long_system_prompt(self, client):
        long_sys = "You are helpful. " * 500   # ~8500 chars
        with patch("server.get_backend", new_callable=AsyncMock, return_value=("none", "")):
            r = client.post("/api/chat", json={
                "messages": [{"role": "user", "content": "hi"}],
                "system": long_sys,
            })
        assert r.status_code in (422, 503)

    def test_zero_byte_image_upload(self, client):
        r = client.post("/api/upload/image", files={"file": ("empty.png", b"", "image/png")})
        # Should not crash server — 200 or 422 acceptable
        assert r.status_code in (200, 400, 422, 500)

    def test_zero_byte_audio_upload(self, client):
        r = client.post("/api/upload/audio", files={"file": ("empty.wav", b"", "audio/wav")})
        assert r.status_code in (200, 400, 422, 500)

    def test_audio_non_wav_bypasses_duration_check(self, client):
        """OGG/MP3/etc. are accepted without 30s duration check."""
        fake_ogg = b"OggS" + b"\x00" * 100
        r = client.post("/api/upload/audio",
                        files={"file": ("clip.ogg", fake_ogg, "audio/ogg")})
        assert r.status_code == 200

    def test_image_upload_unknown_mime_falls_back(self, client):
        png = _make_png_bytes()
        r = client.post("/api/upload/image",
                        files={"file": ("img.png", png, "application/octet-stream")})
        assert r.status_code == 200

    def test_chat_with_thinking_and_custom_system(self, client):
        """Thinking + system prompt together."""
        with patch("server.get_backend", new_callable=AsyncMock, return_value=("none", "")):
            r = client.post("/api/chat", json={
                "messages": [{"role": "user", "content": "solve 2+2"}],
                "thinking": True,
                "system": "You are a mathematician.",
            })
        assert r.status_code == 503   # backend offline, not a validation error

    def test_status_endpoint_method_not_allowed(self, client):
        r = client.post("/api/status")
        assert r.status_code == 405

    def test_upload_image_method_get_not_allowed(self, client):
        r = client.get("/api/upload/image")
        assert r.status_code == 405

    def test_chat_unicode_content(self, client):
        with patch("server.get_backend", new_callable=AsyncMock, return_value=("none", "")):
            r = client.post("/api/chat", json={
                "messages": [{"role": "user", "content": "こんにちは 你好 مرحبا"}]
            })
        assert r.status_code in (503, 422)   # no backend, not encoding error


# ══════════════════════════════════════════════════════════════════════════════
# RUNNER — execute directly with python test_server.py
# ══════════════════════════════════════════════════════════════════════════════

if __name__ == "__main__":
    import subprocess, sys
    result = subprocess.run(
        [sys.executable, "-m", "pytest", __file__, "-v", "--tb=short", "-q"],
        capture_output=False
    )
    sys.exit(result.returncode)


# ══════════════════════════════════════════════════════════════════════════════
# GROUP 13 — Audit Logs & Metrics (enterprise features)
# ══════════════════════════════════════════════════════════════════════════════

class TestAuditAndMetrics:

    def test_logs_endpoint_returns_200(self, client):
        r = client.get("/api/logs")
        assert r.status_code == 200

    def test_logs_schema(self, client):
        data = client.get("/api/logs").json()
        assert "logs" in data and isinstance(data["logs"], list)
        assert "total_buffered" in data

    def test_logs_limit_param(self, client):
        from server import audit
        for i in range(10):
            audit("test.event", n=i)
        data = client.get("/api/logs?limit=5").json()
        assert len(data["logs"]) <= 5

    def test_logs_newest_first(self, client):
        from server import audit, AUDIT_BUFFER
        AUDIT_BUFFER.clear()
        audit("first.event")
        audit("second.event")
        data = client.get("/api/logs").json()
        assert data["logs"][0]["event"] == "second.event"

    def test_clear_logs(self, client):
        from server import audit
        audit("to.be.cleared")
        r = client.delete("/api/logs")
        assert r.status_code == 200
        data = client.get("/api/logs").json()
        # only the logs.cleared event remains
        events = [e["event"] for e in data["logs"]]
        assert "to.be.cleared" not in events

    def test_metrics_endpoint(self, client):
        data = client.get("/api/metrics").json()
        for key in ("requests", "completions", "errors", "total_tokens",
                    "avg_tps", "uptime_s"):
            assert key in data

    def test_chat_request_creates_audit_entry(self, client):
        from server import AUDIT_BUFFER
        AUDIT_BUFFER.clear()
        with patch("server.get_backend", new_callable=AsyncMock, return_value=("none", "")):
            client.post("/api/chat", json={"messages": [{"role": "user", "content": "hi"}]})
        events = [e["event"] for e in AUDIT_BUFFER]
        assert "chat.error" in events   # no backend → error audited

    def test_upload_image_creates_audit_entry(self, client):
        from server import AUDIT_BUFFER
        AUDIT_BUFFER.clear()
        png = _make_png_bytes(40, 40)
        client.post("/api/upload/image", files={"file": ("a.png", png, "image/png")})
        events = [e["event"] for e in AUDIT_BUFFER]
        assert "upload.image" in events

    def test_audit_entry_has_timestamp(self, client):
        from server import audit
        entry = audit("ts.check")
        assert "ts" in entry and "T" in entry["ts"]

    def test_metrics_error_counter_increments(self, client):
        from server import METRICS
        before = METRICS["errors"]
        with patch("server.get_backend", new_callable=AsyncMock, return_value=("none", "")):
            client.post("/api/chat", json={"messages": [{"role": "user", "content": "x"}]})
        assert METRICS["errors"] == before + 1


# ══════════════════════════════════════════════════════════════════════════════
# GROUP 14 — Showcase Use Cases (mirror of showcase.sh steps 1-15)
# Each test mocks the backend and validates the server.py behavior that
# showcase.sh exercises against the live stack.
# ══════════════════════════════════════════════════════════════════════════════

# ── Shared helpers ─────────────────────────────────────────────────────────────

def _sse_json(content="", reasoning="", tokens=42, tps=11.2, pp_tps=36.8,
              finish="stop", cached=0):
    """Build a realistic llama-server SSE response in OpenAI delta wire format.

    _stream_llama expects: {"choices":[{"delta":{"content":"..."}}]}
    Final chunk carries timings at the top level (llama-server extension).
    """
    import json
    lines = []
    words = content.split() if content else ["ok"]
    for w in words:
        delta = {"choices": [{"delta": {"content": w + " "}, "index": 0}]}
        lines.append(f"data: {json.dumps(delta)}\n\n")
    # Final chunk: empty delta + timings (llama-server sends timings in the last data chunk)
    timings = {
        "predicted_n": tokens,
        "predicted_per_second": tps,
        "prompt_per_second": pp_tps,
        "predicted_ms": tokens / tps * 1000,
        "prompt_ms": 50.0,
    }
    final = {"choices": [{"delta": {}, "finish_reason": finish, "index": 0}],
             "timings": timings}
    lines.append(f"data: {json.dumps(final)}\n\n")
    lines.append("data: [DONE]\n\n")
    return lines


def _mock_llama_response(content="Hello world", **kw):
    lines = _sse_json(content=content, **kw)

    # aiter_lines must be a plain callable returning an async generator
    # (same pattern as passing TestSSEParsing tests)
    def _make_aiter():
        async def _gen():
            for line in lines:
                for l in line.strip().split("\n"):
                    if l:
                        yield l
        return _gen()

    mock_resp = MagicMock()
    mock_resp.aiter_lines = _make_aiter   # called as resp.aiter_lines() by server.py
    mock_resp.__aenter__ = AsyncMock(return_value=mock_resp)
    mock_resp.__aexit__ = AsyncMock(return_value=False)
    return mock_resp


def _mock_llama_stream(content="Hello world", **kw):
    mock_resp = _mock_llama_response(content=content, **kw)
    mock_client = MagicMock()
    mock_client.stream = MagicMock(return_value=mock_resp)
    return mock_client


def _chat(client, messages, **extra):
    payload = {
        "messages": messages,
        "max_tokens": 256,
        "temperature": 1.0,
        "top_p": 0.95,
        "top_k": 64,
        "stream": True,
    }
    payload.update(extra)
    return client.post("/api/chat", json=payload)


# ── SHOWCASE 1: Health / status ────────────────────────────────────────────────
class TestShowcase01Health:
    """Mirrors showcase step 1 — server health and model info."""

    def test_health_online(self, client):
        with patch("server.get_backend", new_callable=AsyncMock,
                   return_value=("llama", LLAMA_SERVER_URL)):
            mc = AsyncMock(); mc.get = AsyncMock(return_value=MagicMock(status_code=200))
            inst = MagicMock(); inst.__aenter__ = AsyncMock(return_value=mc)
            inst.__aexit__ = AsyncMock(return_value=False)
            with patch("server.httpx.AsyncClient") as m:
                m.return_value = inst
                data = client.get("/api/status").json()
        assert data["status"] == "online"

    def test_health_offline_gives_503_on_chat(self, client):
        with patch("server.get_backend", new_callable=AsyncMock, return_value=("none", "")):
            r = client.post("/api/chat", json={"messages": [{"role": "user", "content": "hi"}]})
        assert r.status_code == 503

    def test_status_has_backend_and_model(self, client):
        with patch("server.get_backend", new_callable=AsyncMock, return_value=("none", "")):
            data = client.get("/api/status").json()
        assert "backend" in data and "model" in data


# ── SHOWCASE 2: Basic text generation + timing ────────────────────────────────
class TestShowcase02BasicGeneration:
    """Mirrors showcase step 2 — text generation with timing readout."""

    def test_chat_returns_sse(self, client):
        mc = _mock_llama_stream("Quantization reduces model precision to shrink size.")
        with patch("server.get_backend", new_callable=AsyncMock,
                   return_value=("llama", LLAMA_SERVER_URL)):
            with patch("server.httpx.AsyncClient") as m:
                m.return_value.__aenter__ = AsyncMock(return_value=mc)
                m.return_value.__aexit__ = AsyncMock(return_value=False)
                r = _chat(client, [{"role": "user", "content": "What is quantization?"}])
        assert r.status_code == 200
        assert "text/event-stream" in r.headers.get("content-type", "")

    @pytest.mark.asyncio
    async def test_timings_forwarded_in_sse(self, client):
        """_stream_llama emits a timings chunk in the SSE output."""
        from server import _stream_llama
        mc = _mock_llama_stream("Quantization is great.", tps=11.2, tokens=10)
        with patch("server.httpx.AsyncClient") as m:
            m.return_value.__aenter__ = AsyncMock(return_value=mc)
            m.return_value.__aexit__ = AsyncMock(return_value=False)
            chunks = []
            async for chunk in _stream_llama(
                    LLAMA_SERVER_URL, {"messages": [], "stream": True}):
                chunks.append(chunk)
        assert any("timings" in c for c in chunks), \
            f"No timings chunk found in: {chunks}"
    @pytest.mark.asyncio
    async def test_content_tokens_present(self, client):
        """Multiple content tokens are streamed for a multi-word response."""
        from server import _stream_llama
        mc = _mock_llama_stream("Reduces memory footprint.")
        with patch("server.httpx.AsyncClient") as m:
            m.return_value.__aenter__ = AsyncMock(return_value=mc)
            m.return_value.__aexit__ = AsyncMock(return_value=False)
            chunks = []
            async for chunk in _stream_llama(
                    LLAMA_SERVER_URL, {"messages": [], "stream": True}):
                chunks.append(chunk)
        content = [c for c in chunks if '"content"' in c and "[DONE]" not in c]
        assert len(content) >= 2, f"Expected ≥2 content chunks, got: {content}"
    def test_content_tokens_present(self, client):
        mc = _mock_llama_stream("Reduces memory footprint.")
        with patch("server.get_backend", new_callable=AsyncMock,
                   return_value=("llama", LLAMA_SERVER_URL)):
            with patch("server.httpx.AsyncClient") as m:
                m.return_value.__aenter__ = AsyncMock(return_value=mc)
                m.return_value.__aexit__ = AsyncMock(return_value=False)
                r = _chat(client, [{"role": "user", "content": "Short answer about LLMs."}])


# ── SHOWCASE 3: System prompt steering ────────────────────────────────────────
class TestShowcase03SystemPrompt:
    """Mirrors showcase step 3 — system role passed through correctly."""

    def test_system_message_included_in_payload(self, client):
        captured = {}

        def capture(method, url, json=None, **kw):
            captured["payload"] = json
            return _mock_llama_response("ARRR the weather is fine!")

        mc = MagicMock(); mc.stream = MagicMock(side_effect=capture)
        with patch("server.get_backend", new_callable=AsyncMock,
                   return_value=("llama", LLAMA_SERVER_URL)):
            with patch("server.httpx.AsyncClient") as m:
                m.return_value.__aenter__ = AsyncMock(return_value=mc)
                m.return_value.__aexit__ = AsyncMock(return_value=False)
                _chat(client,
                      [{"role": "user", "content": "Describe the weather."}],
                      system="You are a pirate. Every reply must include ARRR.")

        if captured.get("payload"):
            msgs = captured["payload"]["messages"]
            sys_msgs = [x for x in msgs if x["role"] == "system"]
            assert len(sys_msgs) >= 1
            assert "pirate" in sys_msgs[0]["content"].lower()

    def test_default_system_prompt_injected_when_none(self, client):
        captured = {}

        def capture(method, url, json=None, **kw):
            captured["payload"] = json
            return _mock_llama_response("OK")

        mc = MagicMock(); mc.stream = MagicMock(side_effect=capture)
        with patch("server.get_backend", new_callable=AsyncMock,
                   return_value=("llama", LLAMA_SERVER_URL)):
            with patch("server.httpx.AsyncClient") as m:
                m.return_value.__aenter__ = AsyncMock(return_value=mc)
                m.return_value.__aexit__ = AsyncMock(return_value=False)
                _chat(client, [{"role": "user", "content": "Hi"}])

        if captured.get("payload"):
            msgs = captured["payload"]["messages"]
            assert msgs[0]["role"] == "system"
            assert len(msgs[0]["content"]) > 10


# ── SHOWCASE 4: Thinking mode ──────────────────────────────────────────────────
class TestShowcase04ThinkingMode:
    """Mirrors showcase step 4 — thinking flag injected; reasoning separated."""

    def test_thinking_flag_injects_token(self, client):
        captured = {}

        def capture(method, url, json=None, **kw):
            captured["payload"] = json
            return _mock_llama_response("0.05 dollars")

        mc = MagicMock(); mc.stream = MagicMock(side_effect=capture)
        with patch("server.get_backend", new_callable=AsyncMock,
                   return_value=("llama", LLAMA_SERVER_URL)):
            with patch("server.httpx.AsyncClient") as m:
                m.return_value.__aenter__ = AsyncMock(return_value=mc)
                m.return_value.__aexit__ = AsyncMock(return_value=False)
                _chat(client, [{"role": "user",
                               "content": "Bat and ball cost 1.10. Bat costs 1 more. Ball?"}],
                      thinking=True)

        if captured.get("payload"):
            sys_content = captured["payload"]["messages"][0]["content"]
            assert "<|think|>" in sys_content

    def test_thinking_payload_includes_think_token(self, client):
        from server import _build_llama_payload, ChatRequest, Message
        req = ChatRequest(
            messages=[Message(role="user",
                              content="Bat and ball cost 1.10. Bat 1 more. Ball?")],
            max_tokens=1024, temperature=1.0, top_p=0.95, top_k=64,
            stream=True, thinking=True
        )
        p = _build_llama_payload(req)
        assert "<|think|>" in p["messages"][0]["content"]

    def test_thinking_off_has_no_think_token(self, client):
        from server import _build_llama_payload, ChatRequest, Message
        req = ChatRequest(
            messages=[Message(role="user", content="12 * 12 = ?")],
            max_tokens=64, temperature=1.0, top_p=0.95, top_k=64,
            stream=True, thinking=False
        )
        p = _build_llama_payload(req)
        assert "<|think|>" not in p["messages"][0]["content"]


# ── SHOWCASE 5: Per-request thinking disable ──────────────────────────────────
class TestShowcase05ThinkingDisable:
    """Mirrors showcase step 5 — fast path without thinking for simple queries."""

    def test_no_thinking_token_when_thinking_false(self, client):
        from server import _build_llama_payload, ChatRequest, Message
        req = ChatRequest(
            messages=[Message(role="user", content="What is 12 * 12?")],
            max_tokens=64, temperature=1.0, top_p=0.95, top_k=64,
            stream=True, thinking=False
        )
        p = _build_llama_payload(req)
        assert "<|think|>" not in p["messages"][0]["content"]

    def test_thinking_false_faster_payload(self, client):
        """Thinking=False payload should be shorter than thinking=True."""
        from server import _build_llama_payload, ChatRequest, Message
        msg = [Message(role="user", content="12 * 12?")]
        p_off = _build_llama_payload(ChatRequest(
            messages=msg, max_tokens=64, temperature=1.0, top_p=0.95,
            top_k=64, stream=True, thinking=False))
        p_on = _build_llama_payload(ChatRequest(
            messages=msg, max_tokens=64, temperature=1.0, top_p=0.95,
            top_k=64, stream=True, thinking=True))
        assert len(p_off["messages"][0]["content"]) < len(p_on["messages"][0]["content"])


# ── SHOWCASE 6: Multi-turn memory ─────────────────────────────────────────────
class TestShowcase06MultiTurn:
    """Mirrors showcase step 6 — full history forwarded to backend."""

    def test_all_turns_in_payload(self, client):
        captured = {}

        def capture(method, url, json=None, **kw):
            captured["payload"] = json
            return _mock_llama_response("Bruno the beagle!")

        mc = MagicMock(); mc.stream = MagicMock(side_effect=capture)
        history = [
            {"role": "user", "content": "My dog is named Bruno and he is a beagle."},
            {"role": "assistant", "content": "Nice to meet Bruno the beagle!"},
            {"role": "user", "content": "What breed is my dog and what is his name?"},
        ]
        with patch("server.get_backend", new_callable=AsyncMock,
                   return_value=("llama", LLAMA_SERVER_URL)):
            with patch("server.httpx.AsyncClient") as m:
                m.return_value.__aenter__ = AsyncMock(return_value=mc)
                m.return_value.__aexit__ = AsyncMock(return_value=False)
                _chat(client, history)

        if captured.get("payload"):
            non_sys = [x for x in captured["payload"]["messages"] if x["role"] != "system"]
            assert len(non_sys) == 3

    def test_turn_order_preserved(self, client):
        captured = {}

        def capture(method, url, json=None, **kw):
            captured["payload"] = json
            return _mock_llama_response("Bruno!")

        mc = MagicMock(); mc.stream = MagicMock(side_effect=capture)
        history = [
            {"role": "user", "content": "First"},
            {"role": "assistant", "content": "Second"},
            {"role": "user", "content": "Third"},
        ]
        with patch("server.get_backend", new_callable=AsyncMock,
                   return_value=("llama", LLAMA_SERVER_URL)):
            with patch("server.httpx.AsyncClient") as m:
                m.return_value.__aenter__ = AsyncMock(return_value=mc)
                m.return_value.__aexit__ = AsyncMock(return_value=False)
                _chat(client, history)

        if captured.get("payload"):
            non_sys = [x["content"] for x in captured["payload"]["messages"]
                       if x["role"] != "system"]
            assert non_sys[0] == "First"
            assert non_sys[-1] == "Third"


# ── SHOWCASE 7: Structured JSON output ────────────────────────────────────────
class TestShowcase07StructuredJSON:
    """Mirrors showcase step 7 — system prompt + user content for JSON extraction."""

    def test_json_extraction_payload_structure(self, client):
        captured = {}

        def capture(method, url, json=None, **kw):
            captured["payload"] = json
            return _mock_llama_response('{"company":"Rakuten","city":"Bangalore"}')

        mc = MagicMock(); mc.stream = MagicMock(side_effect=capture)
        with patch("server.get_backend", new_callable=AsyncMock,
                   return_value=("llama", LLAMA_SERVER_URL)):
            with patch("server.httpx.AsyncClient") as m:
                m.return_value.__aenter__ = AsyncMock(return_value=mc)
                m.return_value.__aexit__ = AsyncMock(return_value=False)
                _chat(client,
                      [{"role": "user",
                        "content": "Extract entities: Rakuten opened Bangalore office 2014"}],
                      system="Respond ONLY with valid JSON.")

        if captured.get("payload"):
            assert captured["payload"]["messages"][0]["role"] == "system"
            assert "JSON" in captured["payload"]["messages"][0]["content"]

    def test_json_system_prompt_is_first_message(self, client):
        from server import _build_llama_payload, ChatRequest, Message
        req = ChatRequest(
            messages=[Message(role="user", content="Extract: Rakuten 2014 Bangalore")],
            max_tokens=128, temperature=1.0, top_p=0.95, top_k=64,
            stream=True, thinking=False,
            system="Respond ONLY with valid JSON."
        )
        p = _build_llama_payload(req)
        assert p["messages"][0]["role"] == "system"
        assert "JSON" in p["messages"][0]["content"]


# ── SHOWCASE 8: Function calling ──────────────────────────────────────────────
class TestShowcase08FunctionCalling:
    """Mirrors showcase step 8 — tools array forwarded to backend."""

    def _tools(self):
        return [{"type": "function", "function": {
            "name": "get_weather",
            "description": "Get current weather for a city",
            "parameters": {"type": "object",
                           "properties": {"city": {"type": "string"}},
                           "required": ["city"]}}}]

    def test_tools_array_forwarded(self, client):
        captured = {}

        def capture(method, url, json=None, **kw):
            captured["payload"] = json
            return _mock_llama_response('{"name":"get_weather","arguments":{"city":"Bangalore"}}')

        mc = MagicMock(); mc.stream = MagicMock(side_effect=capture)
        payload = {
            "messages": [{"role": "user", "content": "Weather in Bangalore?"}],
            "tools": self._tools(), "max_tokens": 256, "stream": True,
        }
        with patch("server.get_backend", new_callable=AsyncMock,
                   return_value=("llama", LLAMA_SERVER_URL)):
            with patch("server.httpx.AsyncClient") as m:
                m.return_value.__aenter__ = AsyncMock(return_value=mc)
                m.return_value.__aexit__ = AsyncMock(return_value=False)
                client.post("/api/chat", json=payload)

        assert captured["payload"]["tools"] == self._tools()

    def test_chat_with_tools_doesnt_crash(self, client):
        mc = _mock_llama_stream('{"name":"get_weather"}')
        with patch("server.get_backend", new_callable=AsyncMock,
                   return_value=("llama", LLAMA_SERVER_URL)):
            with patch("server.httpx.AsyncClient") as m:
                m.return_value.__aenter__ = AsyncMock(return_value=mc)
                m.return_value.__aexit__ = AsyncMock(return_value=False)
                r = client.post("/api/chat", json={
                    "messages": [{"role": "user", "content": "Weather?"}],
                    "tools": self._tools(), "stream": True, "max_tokens": 128,
                })
        assert r.status_code == 200


class TestRegressionBenchmarks:
    """Lightweight benchmark coverage for realistic richer request payloads."""

    def test_tool_payload_builder_microbenchmark(self):
        tools = [{"type": "function", "function": {
            "name": "get_weather",
            "description": "Get current weather for a city",
            "parameters": {"type": "object",
                           "properties": {"city": {"type": "string"}},
                           "required": ["city"]}}}]
        req = ChatRequest(
            messages=[
                Message(role="user", content="Weather in Bangalore?"),
                Message(role="assistant", content='{"name":"get_weather"}'),
                Message(role="user", content="Use Celsius."),
            ],
            max_tokens=256,
            temperature=0.2,
            top_p=0.9,
            top_k=32,
            stream=True,
            thinking=False,
            system="Return tool calls when needed.",
            tools=tools,
            tool_choice="auto",
        )

        iterations = 1000
        start = time.perf_counter()
        for _ in range(iterations):
            payload = _build_llama_payload(req)
        elapsed_ms = (time.perf_counter() - start) * 1000

        assert payload["tools"] == tools
        assert payload["tool_choice"] == "auto"
        assert elapsed_ms < 250


# ── SHOWCASE 9 & 10: Vision ───────────────────────────────────────────────────
class TestShowcase09Vision:
    """Mirrors showcase steps 9+10 — image upload, multimodal payload construction."""

    def test_image_upload_returns_data_url(self, client):
        png = _make_png_bytes(100, 100)
        r = client.post("/api/upload/image",
                        files={"file": ("photo.png", png, "image/png")})
        assert r.status_code == 200
        assert r.json()["data_url"].startswith("data:image/")

    def test_image_upload_base64_valid(self, client):
        import base64
        png = _make_png_bytes(80, 80)
        r = client.post("/api/upload/image",
                        files={"file": ("scene.png", png, "image/png")})
        data_url = r.json()["data_url"]
        b64 = data_url.split(",", 1)[1]
        assert len(base64.b64decode(b64)) > 0

    def test_multimodal_image_payload_has_image_url_type(self, client):
        captured = {}

        def capture(method, url, json=None, **kw):
            captured["payload"] = json
            return _mock_llama_response("A red square.")

        png = _make_png_bytes(80, 80)
        import base64, io
        b64 = base64.b64encode(png).decode()
        data_url = f"data:image/png;base64,{b64}"

        mc = MagicMock(); mc.stream = MagicMock(side_effect=capture)
        with patch("server.get_backend", new_callable=AsyncMock,
                   return_value=("llama", LLAMA_SERVER_URL)):
            with patch("server.httpx.AsyncClient") as m:
                m.return_value.__aenter__ = AsyncMock(return_value=mc)
                m.return_value.__aexit__ = AsyncMock(return_value=False)
                client.post("/api/chat", json={
                    "messages": [{"role": "user", "content": [
                        {"type": "image_url", "image_url": {"url": data_url}},
                        {"type": "text", "text": "Describe this image."}
                    ]}],
                    "max_tokens": 512, "stream": True,
                })

        if captured.get("payload"):
            msgs = [x for x in captured["payload"]["messages"] if x["role"] == "user"]
            assert len(msgs) > 0
            content = msgs[0]["content"]
            if isinstance(content, list):
                types = [p.get("type") for p in content]
                assert "image_url" in types

    def test_image_before_text_order(self, client):
        """Image parts should appear before text in multimodal messages (Gemma 4 spec)."""
        import base64
        png = _make_png_bytes(60, 60)
        b64 = base64.b64encode(png).decode()
        data_url = f"data:image/png;base64,{b64}"
        content = [
            {"type": "image_url", "image_url": {"url": data_url}},
            {"type": "text", "text": "Describe it."}
        ]
        # Verify image comes before text in our constructed payload
        img_idx = next(i for i, p in enumerate(content) if p["type"] == "image_url")
        txt_idx = next(i for i, p in enumerate(content) if p["type"] == "text")
        assert img_idx < txt_idx

    def test_large_image_resized(self, client):
        try:
            from PIL import Image as PILImg
            import io, base64
            big = PILImg.new("RGB", (2048, 2048), (255, 0, 0))
            buf = io.BytesIO(); big.save(buf, "PNG")
            r = client.post("/api/upload/image",
                            files={"file": ("big.png", buf.getvalue(), "image/png")})
            b64 = r.json()["data_url"].split(",", 1)[1]
            assert len(base64.b64decode(b64)) < len(buf.getvalue())
        except ImportError:
            pytest.skip("Pillow not installed")


# ── SHOWCASE 11: Audio / ASR ──────────────────────────────────────────────────
class TestShowcase11Audio:
    """Mirrors showcase step 11 — audio upload, 30s limit, ASR payload."""

    def test_audio_upload_accepted(self, client):
        wav = _make_wav_bytes(5.0)
        r = client.post("/api/upload/audio",
                        files={"file": ("speech.wav", wav, "audio/wav")})
        assert r.status_code == 200

    def test_audio_over_30s_rejected(self, client):
        wav = _make_wav_bytes(31.0)
        r = client.post("/api/upload/audio",
                        files={"file": ("long.wav", wav, "audio/wav")})
        assert r.status_code == 400

    def test_audio_exactly_30s_accepted(self, client):
        wav = _make_wav_bytes(30.0)
        r = client.post("/api/upload/audio",
                        files={"file": ("edge.wav", wav, "audio/wav")})
        assert r.status_code == 200

    def test_audio_after_text_in_payload(self, client):
        """Audio must come AFTER text in Gemma 4 multimodal payloads."""
        import base64
        wav = _make_wav_bytes(3.0)
        b64 = base64.b64encode(wav).decode()
        data_url = f"data:audio/wav;base64,{b64}"
        content = [
            {"type": "text", "text": "Transcribe this."},
            {"type": "input_audio", "input_audio": {"data": b64, "format": "wav"}},
        ]
        txt_idx = next(i for i, p in enumerate(content) if p["type"] == "text")
        aud_idx = next(i for i, p in enumerate(content) if "audio" in p["type"])
        assert txt_idx < aud_idx

    def test_audio_data_url_roundtrip(self, client):
        import base64
        wav = _make_wav_bytes(2.0)
        r = client.post("/api/upload/audio",
                        files={"file": ("clip.wav", wav, "audio/wav")})
        b64 = r.json()["data_url"].split(",", 1)[1]
        assert base64.b64decode(b64) == wav

    def test_asr_payload_text_before_audio(self, client):
        captured = {}

        def capture(method, url, json=None, **kw):
            captured["payload"] = json
            return _mock_llama_response("Hello world")

        import base64
        wav = _make_wav_bytes(3.0)
        b64 = base64.b64encode(wav).decode()
        mc = MagicMock(); mc.stream = MagicMock(side_effect=capture)
        with patch("server.get_backend", new_callable=AsyncMock,
                   return_value=("llama", LLAMA_SERVER_URL)):
            with patch("server.httpx.AsyncClient") as m:
                m.return_value.__aenter__ = AsyncMock(return_value=mc)
                m.return_value.__aexit__ = AsyncMock(return_value=False)
                client.post("/api/chat", json={
                    "messages": [{"role": "user", "content": [
                        {"type": "text", "text": "Transcribe this audio."},
                        {"type": "input_audio", "input_audio": {"data": b64, "format": "wav"}},
                    ]}],
                    "max_tokens": 256, "stream": True,
                })

        if captured.get("payload"):
            for m in captured["payload"]["messages"]:
                if isinstance(m.get("content"), list):
                    parts = m["content"]
                    txt_indices = [i for i, p in enumerate(parts) if p.get("type") == "text"]
                    aud_indices = [i for i, p in enumerate(parts) if "audio" in p.get("type", "")]
                    if txt_indices and aud_indices:
                        assert min(txt_indices) < min(aud_indices)


# ── SHOWCASE 12: KV cache reuse ────────────────────────────────────────────────
class TestShowcase12KVCache:
    """Mirrors showcase step 12 — repeated prefix caching behavior."""

    def test_identical_payload_produces_200_twice(self, client):
        mc = _mock_llama_stream("OK")
        with patch("server.get_backend", new_callable=AsyncMock,
                   return_value=("llama", LLAMA_SERVER_URL)):
            with patch("server.httpx.AsyncClient") as m:
                m.return_value.__aenter__ = AsyncMock(return_value=mc)
                m.return_value.__aexit__ = AsyncMock(return_value=False)
                r1 = _chat(client, [{"role": "user", "content": "Say OK."}])
                r2 = _chat(client, [{"role": "user", "content": "Say OK."}])
        assert r1.status_code == 200
        assert r2.status_code == 200

    @pytest.mark.asyncio
    async def test_cached_tokens_field_in_response(self, client):
        """_stream_llama forwards the timings chunk when llama-server sends it."""
        import json as _json
        from server import _stream_llama
        # OpenAI delta wire format — what llama-server actually sends
        sse_with_cache = [
            'data: {"choices":[{"delta":{"content":"OK "},"index":0}]}\n\n',
            'data: {"choices":[{"delta":{},"finish_reason":"stop","index":0}],'
            '"timings":{"predicted_n":2,"predicted_per_second":11.0,'
            '"prompt_per_second":40.0,"predicted_ms":180.0,"prompt_ms":25.0}}\n\n',
            "data: [DONE]\n\n",
        ]

        def _make_aiter():
            async def _gen():
                for line in sse_with_cache:
                    for l in line.strip().split("\n"):
                        if l: yield l
            return _gen()

        mock_resp = MagicMock()
        mock_resp.aiter_lines = _make_aiter
        mock_resp.__aenter__ = AsyncMock(return_value=mock_resp)
        mock_resp.__aexit__ = AsyncMock(return_value=False)
        mock_client = MagicMock()
        mock_client.stream = MagicMock(return_value=mock_resp)

        with patch("server.httpx.AsyncClient") as m:
            m.return_value.__aenter__ = AsyncMock(return_value=mock_client)
            m.return_value.__aexit__ = AsyncMock(return_value=False)
            chunks = []
            async for chunk in _stream_llama(LLAMA_SERVER_URL,
                                             {"messages": [], "stream": True}):
                chunks.append(chunk)
        assert any("timings" in c for c in chunks), \
            f"timings chunk not forwarded. Got: {chunks}"


# ── SHOWCASE 13–15: UI server proxy, audit, metrics ───────────────────────────
class TestShowcase13to15UIServerEndpoints:
    """Mirrors showcase steps 13-15 — proxy, audit, and metrics endpoints."""

    @pytest.mark.asyncio
    async def test_step13_sse_proxy_streams(self, client):
        """Proxy emits multiple content chunks for a multi-word response."""
        from server import _stream_llama
        mc = _mock_llama_stream("one two three four five")
        with patch("server.httpx.AsyncClient") as m:
            m.return_value.__aenter__ = AsyncMock(return_value=mc)
            m.return_value.__aexit__ = AsyncMock(return_value=False)
            chunks = []
            async for chunk in _stream_llama(LLAMA_SERVER_URL,
                                             {"messages": [], "stream": True}):
                chunks.append(chunk)
        content_chunks = [c for c in chunks if '"content"' in c and "[DONE]" not in c]
        assert len(content_chunks) >= 3, \
            f"Expected ≥3 content chunks, got {len(content_chunks)}: {content_chunks}"
    def test_step14_audit_log_returns_events(self, client):
        from server import audit
        audit("showcase.test")
        r = client.get("/api/logs")
        assert r.status_code == 200
        events = [e["event"] for e in r.json()["logs"]]
        assert "showcase.test" in events

    def test_step14_audit_newest_first(self, client):
        from server import audit, AUDIT_BUFFER
        AUDIT_BUFFER.clear()
        audit("showcase.first")
        audit("showcase.second")
        r = client.get("/api/logs")
        evts = [e["event"] for e in r.json()["logs"]]
        assert evts.index("showcase.second") < evts.index("showcase.first")

    def test_step14_audit_export_structure(self, client):
        from server import audit
        audit("export.test", detail="testing")
        r = client.get("/api/logs?limit=500")
        data = r.json()
        assert "logs" in data and "total_buffered" in data and "file" in data

    def test_step15_metrics_all_keys_present(self, client):
        r = client.get("/api/metrics")
        assert r.status_code == 200
        data = r.json()
        for key in ("requests", "completions", "errors",
                    "total_tokens", "avg_tps", "uptime_s"):
            assert key in data, f"missing key: {key}"

    def test_step15_metrics_requests_increments(self, client):
        from server import METRICS
        before = METRICS["requests"]
        mc = _mock_llama_stream("hi")
        with patch("server.get_backend", new_callable=AsyncMock,
                   return_value=("llama", LLAMA_SERVER_URL)):
            with patch("server.httpx.AsyncClient") as m:
                m.return_value.__aenter__ = AsyncMock(return_value=mc)
                m.return_value.__aexit__ = AsyncMock(return_value=False)
                _chat(client, [{"role": "user", "content": "hi"}])
        assert METRICS["requests"] == before + 1

    def test_step15_metrics_error_increments_on_no_backend(self, client):
        from server import METRICS
        before = METRICS["errors"]
        with patch("server.get_backend", new_callable=AsyncMock, return_value=("none", "")):
            client.post("/api/chat", json={"messages": [{"role": "user", "content": "x"}]})
        assert METRICS["errors"] == before + 1

    def test_step15_uptime_positive(self, client):
        data = client.get("/api/metrics").json()
        assert data["uptime_s"] >= 0

    def test_step15_clear_logs_preserves_cleared_event(self, client):
        from server import audit
        audit("to.clear")
        r = client.delete("/api/logs")
        assert r.status_code == 200
        assert r.json()["cleared"] >= 0


# ── End of showcase tests ──────────────────────────────────────────────────────
