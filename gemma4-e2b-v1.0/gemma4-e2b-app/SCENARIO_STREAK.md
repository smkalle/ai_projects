# Realistic Scenario Streak

Goal: test realistic scenarios, document any failure, add regression and benchmark coverage, fix it, then restart the success streak. Stop after 10 successful cases in a row.

## Failure 2026-06-19: function tools were dropped

- Scenario: a client sends a realistic function-calling chat request with `tools` and `tool_choice`.
- Evidence before fix: mocked end-to-end `POST /api/chat` returned `200`, but the forwarded llama payload keys were only `max_tokens`, `messages`, `model`, `stream`, `temperature`, `top_k`, and `top_p`.
- Expected: OpenAI-compatible llama payloads and Ollama payloads should preserve `tools`; `tool_choice` should be forwarded when provided.
- Regression coverage: `TestPayloadBuilders.test_llama_payload_forwards_tools_and_tool_choice`, `TestPayloadBuilders.test_ollama_payload_forwards_tools_and_tool_choice`, and the tightened `TestShowcase08FunctionCalling.test_tools_array_forwarded`.
- Benchmark coverage: `TestRegressionBenchmarks.test_tool_payload_builder_microbenchmark` exercises a multi-turn tool request 1,000 times and checks the richer payload stays fast enough for proxy use.
- Fix: `ChatRequest` now accepts `tools` and `tool_choice`, and both backend payload builders forward them.
- Streak status: reset to 0 after this failure; restart after the fix verifies.

## Restarted streak: 10 successful cases

Evidence command:

```bash
pytest -q \
  test_server.py::TestShowcase01Health::test_health_online \
  test_server.py::TestIntegration::test_full_text_chat_llama \
  test_server.py::TestShowcase03SystemPrompt::test_system_message_included_in_payload \
  test_server.py::TestShowcase04ThinkingMode::test_thinking_payload_includes_think_token \
  test_server.py::TestShowcase06MultiTurn::test_turn_order_preserved \
  test_server.py::TestShowcase07StructuredJSON::test_json_extraction_payload_structure \
  test_server.py::TestShowcase08FunctionCalling::test_tools_array_forwarded \
  test_server.py::TestIntegration::test_image_upload_then_chat \
  test_server.py::TestIntegration::test_audio_upload_then_chat \
  test_server.py::TestShowcase13to15UIServerEndpoints::test_step15_metrics_requests_increments
```

Result: `10 passed in 0.92s`.

Successful cases, in order:

1. Health check reports an online llama backend when latency ping succeeds.
2. Basic text chat returns an SSE response through the proxy.
3. Custom system prompt is included as the first backend message.
4. Thinking mode injects the expected thinking token.
5. Multi-turn conversation order is preserved.
6. Structured JSON extraction prompt reaches the backend payload.
7. Function-calling `tools` are forwarded to the backend payload.
8. Image upload returns a data URL and can be sent in a multimodal chat.
9. Audio upload returns a data URL and can be sent in a multimodal chat.
10. Metrics request counter increments after a chat request.

Full-suite verification after the fix: `151 passed in 2.76s`.
