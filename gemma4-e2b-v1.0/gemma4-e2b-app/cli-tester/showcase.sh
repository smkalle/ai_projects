#!/usr/bin/env bash
# ================================================================
#  showcase.sh — Step-by-step feature showcase & test
#  Gemma 4 E2B QAT Q4_0 · llama-server · OnePlus 13
#
#  Tests 12 capabilities against the llama-server API (:8081)
#  and 3 against the UI server API (:8000), with timing readouts.
#
#  Usage:
#    bash showcase.sh                 # run everything
#    bash showcase.sh 5              # run only step 5
#    bash showcase.sh 5 9 11         # run selected steps
#
#  Optional inputs (auto-skipped if missing):
#    ./test-image.png   — any photo/screenshot for vision steps
#    ./test-audio.wav   — speech clip ≤30s for the ASR step
#
#  Results log: ~/showcase-results-<timestamp>.md
# ================================================================

LLAMA="http://127.0.0.1:8081"
UI="http://127.0.0.1:8000"
OUT="$HOME/showcase-results-$(date +%Y%m%d-%H%M).md"

GRN='\033[0;32m'; YLW='\033[1;33m'; RED='\033[0;31m'
CYN='\033[0;36m'; BLD='\033[1m'; DIM='\033[2m'; NC='\033[0m'

# jq is optional but makes output nicer
HAS_JQ=0; command -v jq &>/dev/null && HAS_JQ=1

# Which steps to run (all if no args)
STEPS="${@:-1 2 3 4 5 6 7 8 9 10 11 12 13 14 15}"
should_run() { echo " $STEPS " | grep -q " $1 "; }

step_hdr() {
    echo "" | tee -a "$OUT"
    echo -e "${BLD}${CYN}━━━ STEP $1 · $2 ━━━${NC}"
    echo "## Step $1 · $2" >> "$OUT"
}

# Extract fields from a chat completion JSON (jq or python fallback)
extract() {  # $1=json $2=what (content|reasoning|tps|finish|tokens)
    if [ "$HAS_JQ" = 1 ]; then
        case "$2" in
          content)   echo "$1" | jq -r '.choices[0].message.content // ""' ;;
          reasoning) echo "$1" | jq -r '.choices[0].message.reasoning_content // ""' ;;
          tps)       echo "$1" | jq -r '.timings.predicted_per_second // 0 | floor' ;;
          pp_tps)    echo "$1" | jq -r '.timings.prompt_per_second // 0 | floor' ;;
          finish)    echo "$1" | jq -r '.choices[0].finish_reason // ""' ;;
          tokens)    echo "$1" | jq -r '.usage.completion_tokens // 0' ;;
          cached)    echo "$1" | jq -r '.usage.prompt_tokens_details.cached_tokens // 0' ;;
        esac
    else
        python3 -c "
import json,sys
d=json.loads(sys.argv[1]); w=sys.argv[2]
try:
  if w=='content':   print(d['choices'][0]['message'].get('content',''))
  elif w=='reasoning':print(d['choices'][0]['message'].get('reasoning_content',''))
  elif w=='tps':     print(int(d.get('timings',{}).get('predicted_per_second',0)))
  elif w=='pp_tps':  print(int(d.get('timings',{}).get('prompt_per_second',0)))
  elif w=='finish':  print(d['choices'][0].get('finish_reason',''))
  elif w=='tokens':  print(d.get('usage',{}).get('completion_tokens',0))
  elif w=='cached':  print(d.get('usage',{}).get('prompt_tokens_details',{}).get('cached_tokens',0))
except Exception: print('')" "$1" "$2"
    fi
}

report() {  # $1=pass/fail/skip $2=message
    case "$1" in
      pass) echo -e "${GRN}  ✅ PASS${NC} — $2"; echo "**PASS** — $2" >> "$OUT" ;;
      fail) echo -e "${RED}  ❌ FAIL${NC} — $2"; echo "**FAIL** — $2" >> "$OUT" ;;
      skip) echo -e "${YLW}  ⏭  SKIP${NC} — $2"; echo "SKIP — $2" >> "$OUT" ;;
    esac
}

show_answer() {  # truncated answer preview
    local txt="$1"
    echo -e "${DIM}  ┌─ response ────────────────${NC}"
    echo "$txt" | head -6 | sed 's/^/  │ /'
    [ "$(echo "$txt" | wc -l)" -gt 6 ] && echo "  │ …"
    echo -e "${DIM}  └───────────────────────────${NC}"
    echo '```' >> "$OUT"; echo "$txt" | head -12 >> "$OUT"; echo '```' >> "$OUT"
}

CHAT_MS=0
chat() {  # $1=json payload → response json (wall time captured in CHAT_MS)
    local t0=$(date +%s%N 2>/dev/null || date +%s)
    local resp=$(curl -s --max-time 300 "$LLAMA/v1/chat/completions" \
         -H "Content-Type: application/json" -d "$1")
    local t1=$(date +%s%N 2>/dev/null || date +%s)
    if [ ${#t0} -gt 10 ]; then CHAT_MS=$(( (t1 - t0) / 1000000 ))
    else CHAT_MS=$(( (t1 - t0) * 1000 )); fi
    echo "$resp"
}

perf() {  # $1=response json — prints standard timing line + logs it
    local tps=$(extract "$1" tps); local pp=$(extract "$1" pp_tps)
    local tok=$(extract "$1" tokens)
    local secs=$(awk "BEGIN{printf \"%.1f\", $CHAT_MS/1000}")
    local line="⏱ ${secs}s · ⚡ ${tps} tok/s gen · 📥 ${pp} tok/s prompt · 🔢 ${tok} tok"
    echo -e "  ${DIM}${line}${NC}"
    echo "_${line}_" >> "$OUT"
}

echo "# Gemma 4 E2B Showcase — $(date)" > "$OUT"
echo ""
echo -e "${BLD}Gemma 4 E2B · Feature Showcase · 15 steps${NC}"
echo -e "${DIM}Results → $OUT${NC}"

# ════════════════════════════════════════════════════════════════
# STEP 1 — Server health & model info
# ════════════════════════════════════════════════════════════════
if should_run 1; then
step_hdr 1 "Server health & model info"
H=$(curl -s --max-time 5 "$LLAMA/health")
if echo "$H" | grep -q "ok"; then
    report pass "llama-server healthy"
    PROPS=$(curl -s "$LLAMA/props")
    CTX=$(echo "$PROPS" | python3 -c "import json,sys; d=json.load(sys.stdin); print(d.get('default_generation_settings',{}).get('n_ctx','?'))" 2>/dev/null)
    echo -e "  context per slot: ${BLD}${CTX}${NC} tokens"
else
    report fail "llama-server not responding — start it first"; exit 1
fi
fi

# ════════════════════════════════════════════════════════════════
# STEP 2 — Basic text generation + timing baseline
# ════════════════════════════════════════════════════════════════
if should_run 2; then
step_hdr 2 "Basic text generation (timing baseline)"
R=$(chat '{"messages":[{"role":"user","content":"In exactly one sentence, what is quantization in LLMs?"}],"max_tokens":80,"chat_template_kwargs":{"enable_thinking":false}}')
C=$(extract "$R" content)
perf "$R"
if [ -n "$C" ]; then
    report pass "generated"
    show_answer "$C"
else report fail "empty response"; fi
fi

# ════════════════════════════════════════════════════════════════
# STEP 3 — System prompt steering
# ════════════════════════════════════════════════════════════════
if should_run 3; then
step_hdr 3 "System prompt steering (pirate test)"
R=$(chat '{"messages":[
  {"role":"system","content":"You are a pirate. Every reply must include the word ARRR."},
  {"role":"user","content":"Describe the weather today."}],
  "max_tokens":80,"chat_template_kwargs":{"enable_thinking":false}}')
C=$(extract "$R" content)
perf "$R"
if echo "$C" | grep -qi "arr"; then report pass "system prompt steered output"
else report fail "steering ignored"; fi
show_answer "$C"
fi

# ════════════════════════════════════════════════════════════════
# STEP 4 — Thinking mode (separated reasoning)
# ════════════════════════════════════════════════════════════════
if should_run 4; then
step_hdr 4 "Thinking mode — reasoning_content separation"
R=$(chat '{"messages":[{"role":"user","content":"A bat and a ball cost 1.10 dollars in total. The bat costs 1 dollar more than the ball. How much does the ball cost?"}],"max_tokens":1024}')
C=$(extract "$R" content); RC=$(extract "$R" reasoning)
perf "$R"
RLEN=${#RC}
INLINE_THINK=0
echo "$C" | grep -q "<think>\|<|channel>thought" && INLINE_THINK=1
if [ -n "$C" ] && [ "$RLEN" -gt 50 ]; then
    report pass "answer + ${RLEN} chars of separated reasoning"
elif [ "$INLINE_THINK" = 1 ]; then
    report pass "thinking present but INLINE in content — add --jinja --reasoning-format auto to llama-server for clean separation"
    if echo "$C$RC" | grep -qE "0\.05|5 cents|five cents|0\.05 dollars"; then
        report pass "correct answer (\$0.05 — classic trap avoided)"
    else
        report fail "wrong answer (trap not avoided): $C"
    fi
elif [ -z "$C" ]; then
    report fail "EMPTY response — server rejected request or errored. Raw: $(echo "$R" | head -c 200)"
else report fail "no reasoning at all — start llama-server with --jinja --reasoning-format auto"; fi
show_answer "$C"
fi

# ════════════════════════════════════════════════════════════════
# STEP 5 — Thinking OFF per-request (latency saving)
# ════════════════════════════════════════════════════════════════
if should_run 5; then
step_hdr 5 "Per-request thinking disable"
R=$(chat '{"messages":[{"role":"user","content":"What is 12 * 12?"}],"max_tokens":64,"chat_template_kwargs":{"enable_thinking":false}}')
C=$(extract "$R" content); RC=$(extract "$R" reasoning)
perf "$R"
if [ -n "$C" ] && [ -z "$RC" ]; then report pass "no reasoning tokens — fast path works"
else report fail "reasoning_content present despite enable_thinking=false"; fi
show_answer "$C"
fi

# ════════════════════════════════════════════════════════════════
# STEP 6 — Multi-turn conversation memory
# ════════════════════════════════════════════════════════════════
if should_run 6; then
step_hdr 6 "Multi-turn memory"
R=$(chat '{"messages":[
  {"role":"user","content":"My dog is named Bruno and he is a beagle."},
  {"role":"assistant","content":"Nice to meet Bruno the beagle!"},
  {"role":"user","content":"What breed is my dog and what is his name?"}],
  "max_tokens":64,"chat_template_kwargs":{"enable_thinking":false}}')
C=$(extract "$R" content)
perf "$R"
if echo "$C" | grep -qi "bruno" && echo "$C" | grep -qi "beagle"; then
    report pass "recalled both name and breed from history"
else report fail "memory failed: $C"; fi
show_answer "$C"
fi

# ════════════════════════════════════════════════════════════════
# STEP 7 — Structured JSON output
# ════════════════════════════════════════════════════════════════
if should_run 7; then
step_hdr 7 "Structured JSON output"
R=$(chat '{"messages":[
  {"role":"system","content":"Respond ONLY with valid JSON. No markdown, no backticks, no preamble."},
  {"role":"user","content":"Extract entities from: Rakuten opened a Bangalore office in 2014 with 100 engineers. JSON keys: company, city, year, headcount"}],
  "max_tokens":128,"chat_template_kwargs":{"enable_thinking":false}}')
C=$(extract "$R" content)
perf "$R"
CLEAN=$(echo "$C" | sed 's/```json//; s/```//')
if echo "$CLEAN" | python3 -c "import json,sys; d=json.load(sys.stdin); assert 'company' in str(d).lower() or len(d)>0" 2>/dev/null; then
    report pass "valid parseable JSON"
else report fail "invalid JSON: $C"; fi
show_answer "$C"
fi

# ════════════════════════════════════════════════════════════════
# STEP 8 — Function calling (tool use)
# ════════════════════════════════════════════════════════════════
if should_run 8; then
step_hdr 8 "Function calling — native tools API"
R=$(chat '{"messages":[{"role":"user","content":"What is the weather in Bangalore right now?"}],
  "max_tokens":256,
  "tools":[{"type":"function","function":{"name":"get_weather","description":"Get current weather for a city","parameters":{"type":"object","properties":{"city":{"type":"string"}},"required":["city"]}}}],
  "chat_template_kwargs":{"enable_thinking":false}}')
perf "$R"
TOOLCALL=$(echo "$R" | python3 -c "
import json,sys
d=json.load(sys.stdin)
tc=d['choices'][0]['message'].get('tool_calls')
print(json.dumps(tc[0]['function']) if tc else '')" 2>/dev/null)
if [ -n "$TOOLCALL" ]; then
    report pass "model invoked tool: $TOOLCALL"
else
    C=$(extract "$R" content)
    # Some templates emit the call as JSON in content instead
    if echo "$C" | grep -q "get_weather"; then
        report pass "tool call emitted in content (template variant)"
        show_answer "$C"
    else
        report fail "no tool call — template may lack tool support"; show_answer "$C"
    fi
fi
fi

# ════════════════════════════════════════════════════════════════
# STEP 9 — Vision: image understanding
# ════════════════════════════════════════════════════════════════
if should_run 9; then
step_hdr 9 "Vision — image description"
IMG=""
for f in ./test-image.png ./test-image.jpg ; do
    [ -f "$f" ] && IMG="$f" && break
done
if [ -z "$IMG" ]; then
    report skip "no test image (put test-image.png in current dir)"
else
    MIME="image/png"; echo "$IMG" | grep -q jpg && MIME="image/jpeg"
    IMG_B64=$(base64 -w0 "$IMG")
    T0=$(date +%s)
    R=$(curl -s --max-time 300 "$LLAMA/v1/chat/completions" -H "Content-Type: application/json" -d "{
      \"messages\":[{\"role\":\"user\",\"content\":[
        {\"type\":\"image_url\",\"image_url\":{\"url\":\"data:$MIME;base64,$IMG_B64\"}},
        {\"type\":\"text\",\"text\":\"Describe this image in detail. Then give a one-line summary.\"}]}],
      \"max_tokens\":512,\"chat_template_kwargs\":{\"enable_thinking\":false}}")
    T1=$(date +%s)
    C=$(extract "$R" content); TPS=$(extract "$R" tps); PP=$(extract "$R" pp_tps); TOK=$(extract "$R" tokens)
    echo -e "  ${DIM}⏱ $((T1-T0))s wall · ⚡ ${TPS} tok/s gen · 📥 ${PP} tok/s prompt · 🔢 ${TOK} tok${NC}"
    if [ -n "$C" ] && [ ${#C} -gt 50 ]; then
        report pass "image analyzed"
        show_answer "$C"
    else report fail "vision failed — check mmproj loaded: $(echo $R | head -c 200)"; fi
fi
fi

# ════════════════════════════════════════════════════════════════
# STEP 10 — Vision: OCR / text extraction
# ════════════════════════════════════════════════════════════════
if should_run 10; then
step_hdr 10 "Vision — OCR text extraction"
IMG=""
for f in ./test-image.png ./test-image.jpg ./payconf.png; do
    [ -f "$f" ] && IMG="$f" && break
done
if [ -z "$IMG" ]; then
    report skip "no test image"
else
    MIME="image/png"; echo "$IMG" | grep -q jpg && MIME="image/jpeg"
    IMG_B64=$(base64 -w0 "$IMG")
    T0=$(date +%s)
    R=$(curl -s --max-time 300 "$LLAMA/v1/chat/completions" -H "Content-Type: application/json" -d "{
      \"messages\":[{\"role\":\"user\",\"content\":[
        {\"type\":\"image_url\",\"image_url\":{\"url\":\"data:$MIME;base64,$IMG_B64\"}},
        {\"type\":\"text\",\"text\":\"Extract ALL visible text from this image, verbatim, as a list.\"}]}],
      \"max_tokens\":512,\"chat_template_kwargs\":{\"enable_thinking\":false}}")
    T1=$(date +%s)
    C=$(extract "$R" content)
    echo -e "  ${DIM}⏱ $((T1-T0))s wall · ⚡ $(extract "$R" tps) tok/s gen · 🔢 $(extract "$R" tokens) tok${NC}"
    if [ -n "$C" ] && [ ${#C} -gt 20 ]; then report pass "text extracted (verify accuracy manually)"
    else report fail "OCR returned nothing"; fi
    show_answer "$C"
fi
fi

# ════════════════════════════════════════════════════════════════
# STEP 11 — Audio: speech recognition (ASR)
# ════════════════════════════════════════════════════════════════


if should_run 11; then
step_hdr 11 "Audio — speech transcription"
AUD=""
for f in ./test-audio.wav ./test-audio.mp3; do
    [ -f "$f" ] && AUD="$f" && break
done
if [ -z "$AUD" ]; then
    report skip "no test audio (record one: arecord or any voice memo ≤30s as test-audio.wav)"
else
    FMT="wav"; echo "$AUD" | grep -q mp3 && FMT="mp3"
    AUD_B64=$(base64 -w0 "$AUD")
    T0=$(date +%s)
    R=$(curl -s --max-time 300 "$LLAMA/v1/chat/completions" -H "Content-Type: application/json" -d "{
      \"messages\":[{\"role\":\"user\",\"content\":[
        {\"type\":\"text\",\"text\":\"Transcribe this audio exactly. Output only the transcription.\"},
        {\"type\":\"input_audio\",\"input_audio\":{\"data\":\"$AUD_B64\",\"format\":\"$FMT\"}}]}],
      \"max_tokens\":256,\"chat_template_kwargs\":{\"enable_thinking\":false}}")
    T1=$(date +%s)
    C=$(extract "$R" content)
    echo -e "  ${DIM}⏱ $((T1-T0))s wall · ⚡ $(extract "$R" tps) tok/s gen · 🔢 $(extract "$R" tokens) tok${NC}"
    if [ -n "$C" ]; then report pass "transcribed (experimental quality — verify)"
    else report fail "ASR failed: $(echo $R | head -c 200)"; fi
    show_answer "$C"
fi
fi

# ════════════════════════════════════════════════════════════════
# STEP 12 — KV cache reuse (prompt caching)
# ════════════════════════════════════════════════════════════════
if should_run 12; then
step_hdr 12 "KV cache reuse — repeated prefix speedup"
PREFIX='{"messages":[{"role":"system","content":"You are a concise assistant for engineering questions."},{"role":"user","content":"Say OK."}],"max_tokens":16,"chat_template_kwargs":{"enable_thinking":false}}'
R1=$(chat "$PREFIX"); CACHED1=$(extract "$R1" cached); MS1=$CHAT_MS
R2=$(chat "$PREFIX"); CACHED2=$(extract "$R2" cached); MS2=$CHAT_MS
echo -e "  ${DIM}run1: ${MS1}ms (${CACHED1} cached) → run2: ${MS2}ms (${CACHED2} cached)${NC}"
if [ "${CACHED2:-0}" -gt "${CACHED1:-0}" ] || [ "${CACHED2:-0}" -gt 5 ]; then
    report pass "cache hit on repeat: ${CACHED1} → ${CACHED2} cached tokens"
else
    report fail "no cache improvement (${CACHED1} → ${CACHED2})"
fi
fi

# ════════════════════════════════════════════════════════════════
# STEP 13 — UI server: proxy chat path
# ════════════════════════════════════════════════════════════════
if should_run 13; then
step_hdr 13 "UI server — /api/chat proxy + SSE streaming"
S=$(curl -sN --max-time 120 "$UI/api/chat" -H "Content-Type: application/json" \
    -d '{"messages":[{"role":"user","content":"Count from 1 to 5."}],"max_tokens":64,"stream":true}' | head -20)
if echo "$S" | grep -q '"content"'; then
    CHUNKS=$(echo "$S" | grep -c '"content"')
    report pass "SSE streaming through proxy ($CHUNKS chunks sampled)"
else
    report fail "UI server not streaming — is server.py running on :8000?"
fi
fi

# ════════════════════════════════════════════════════════════════
# STEP 14 — UI server: audit log captured the above
# ════════════════════════════════════════════════════════════════
if should_run 14; then
step_hdr 14 "UI server — audit log verification"
L=$(curl -s --max-time 5 "$UI/api/logs?limit=10")
if echo "$L" | grep -q "chat.complete"; then
    report pass "audit trail contains chat.complete events"
elif echo "$L" | grep -q "logs"; then
    report pass "audit endpoint live (no completions logged yet this session)"
else
    report fail "audit endpoint unreachable"
fi
fi

# ════════════════════════════════════════════════════════════════
# STEP 15 — UI server: metrics aggregation
# ════════════════════════════════════════════════════════════════
if should_run 15; then
step_hdr 15 "UI server — usage metrics"
M=$(curl -s --max-time 5 "$UI/api/metrics")
if echo "$M" | grep -q "uptime_s"; then
    report pass "metrics: $M"
else report fail "metrics endpoint unreachable"; fi
fi

# ════════════════════════════════════════════════════════════════
echo ""
echo -e "${BLD}════════════════════════════════════════${NC}"
P=$(grep -c "^\*\*PASS" "$OUT" 2>/dev/null || echo 0)
F=$(grep -c "^\*\*FAIL" "$OUT" 2>/dev/null || echo 0)
S=$(grep -c "^SKIP"     "$OUT" 2>/dev/null || echo 0)
echo -e "  ${GRN}PASS: $P${NC}   ${RED}FAIL: $F${NC}   ${YLW}SKIP: $S${NC}"
echo -e "  Full transcript: ${BLD}$OUT${NC}"
echo ""
