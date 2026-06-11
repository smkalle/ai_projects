#!/data/data/com.termux/files/usr/bin/bash
# ================================================================
#  bench-sweep.sh — Find YOUR device's optimal llama settings
#
#  Sweeps: thread counts, KV cache types, flash attention
#  Runtime: ~10-15 min total. Phone on charger, screen on,
#  no other heavy apps (thermals skew everything).
#
#  Usage:  bash bench-sweep.sh
# ================================================================

MODEL="$HOME/models/gemma-4-e2b-q4_0.gguf"
[ -f "$MODEL" ] || { echo "Model not found: $MODEL"; exit 1; }

termux-wake-lock 2>/dev/null || true
RESULTS="$HOME/bench-results-$(date +%Y%m%d-%H%M).txt"

run_bench() {
    local label="$1"; shift
    echo "── $label" | tee -a "$RESULTS"
    # -p 256: prompt processing test · -n 64: generation test · -r 2: 2 reps
    llama-bench -m "$MODEL" -p 256 -n 64 -r 2 "$@" 2>/dev/null \
        | grep -E "pp256|tg64" | tee -a "$RESULTS"
    echo "" | tee -a "$RESULTS"
    sleep 20   # thermal cooldown between runs — IMPORTANT for fair numbers
}

echo "Benchmark sweep — results saved to $RESULTS"
echo "~15 min total (includes cooldown pauses). Keep phone on charger."
echo ""

# ── Sweep 1: thread count (the biggest variable) ──────────────
for t in 4 6 8; do
    run_bench "threads=$t" -t $t
done

# ── Sweep 2: flash attention on/off at best-guess threads ─────
run_bench "fa=off t=6"  -t 6 -fa 0
run_bench "fa=on  t=6"  -t 6 -fa 1

# ── Sweep 3: KV cache quantization (needs fa on for V) ────────
run_bench "kv=f16/f16  t=6" -t 6 -fa 1 -ctk f16  -ctv f16
run_bench "kv=q8/q8    t=6" -t 6 -fa 1 -ctk q8_0 -ctv q8_0
run_bench "kv=q4/q8    t=6" -t 6 -fa 1 -ctk q4_0 -ctv q8_0

echo "════════════════════════════════════════"
echo "Full results: $RESULTS"
echo ""
echo "How to read:"
echo "  pp256 row = prompt processing tok/s (higher = faster prefill)"
echo "  tg64 row  = generation tok/s        (higher = faster typing)"
echo ""
echo "Apply the winner to start-llama-optimized.sh:"
echo "  --threads N  -fa on/off  --cache-type-k X --cache-type-v Y"
