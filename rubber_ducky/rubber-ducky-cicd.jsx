import { useState, useEffect, useRef } from "react";

// ─── Design Tokens ────────────────────────────────────────────────
const C = {
  bg:      "#0a0d14",
  surface: "#0f1320",
  panel:   "#141928",
  border:  "#1e2640",
  borderHi:"#2d3a5c",
  accent:  "#3b82f6",
  accentGlow:"rgba(59,130,246,0.15)",
  yellow:  "#f59e0b",
  green:   "#10b981",
  red:     "#ef4444",
  purple:  "#8b5cf6",
  cyan:    "#06b6d4",
  text:    "#e2e8f0",
  textMid: "#94a3b8",
  textDim: "#4a5568",
};

// ─── Sample Pipeline Runs based on arxiv_impl repo ───────────────
const PIPELINES = [
  {
    id: "run-001",
    repo: "smkalle/arxiv_impl",
    branch: "feature/datamaster-ucb-rollback",
    commit: "a3f9c12",
    trigger: "PR #47 — UCB-1 scheduler edge case fix",
    timestamp: "2026-06-06T09:14:00Z",
    status: "awaiting_review",
    module: "datamaster",
    paper: "arXiv:2605.10906",
    generator: {
      model: "gpt-5.4-nano",
      duration: 3.2,
      output: `## Proposed Fix: UCB-1 Rollback Race Condition (GPT-5.4 Nano)

**Root Cause Identified:**
In \`datamaster/core/scheduler.py\` (line 147), the UCB-1 tree scheduler doesn't acquire a write-lock before committing a score delta. When two enrichment workers race on the same catalog node, a positive delta from one can overwrite a negative delta rejection from the other.

**Proposed Change:**
\`\`\`python
# Before (line 147):
if score_delta > 0:
    node.commit(enrichment)

# After:
with node.write_lock:
    if score_delta > 0:
        node.commit(enrichment)
    else:
        node.rollback(enrichment)
\`\`\`

**Impact:** Affects red/black node boundary transitions under high concurrency. The 42 existing tests cover single-worker scenarios. No API surface changes.`,
      tokensUsed: 1240,
    },
    critic: {
      model: "gpt-5.4-nano",
      duration: 2.8,
      output: `## Red-Team Analysis: UCB-1 Rollback Fix (GPT-5.4 Nano Critic)

**⚠️ Critical Gap — Deadlock Risk:**
The proposed \`write_lock\` is a threading.Lock(). If \`node.commit()\` internally calls any method that tries to re-acquire the same lock (e.g., \`node.update_provenance()\` → \`node.write_lock\`), this creates a deadlock. Python's threading.Lock is **not re-entrant**. Use \`threading.RLock()\` instead.

**⚠️ Missing — Rollback Path Coverage:**
The original diff only adds the lock to the commit path. The \`rollback()\` call on line 151 in the negative delta branch has no lock guard. Under the same race, a rollback can still corrupt state.

**⚠️ Logical Gap — Score Delta Staleness:**
\`score_delta\` is computed *before* the lock is acquired. Under high concurrency, the delta may reference a stale baseline score. The fix should re-evaluate \`score_delta\` *inside* the lock against the current node state.

**✅ Valid Observations:**
- Root cause identification is correct
- No API surface changes confirmed
- Test scope assessment is accurate

**Recommendation:** Do not merge as-is. Requires RLock, full lock coverage on rollback path, and delta re-evaluation inside critical section.`,
      tokensUsed: 1580,
    },
    securityFlags: ["write_lock scope incomplete", "stale delta read"],
    riskScore: 72,
  },
  {
    id: "run-002",
    repo: "smkalle/arxiv_impl",
    branch: "feature/sira-bm25-weight-tuning",
    commit: "7e2b891",
    trigger: "PR #44 — Weighted BM25 sketch expansion",
    timestamp: "2026-06-06T08:02:00Z",
    status: "approved",
    module: "sira",
    paper: "arXiv:2605.06647",
    generator: {
      model: "gemini-3.1-flash-lite",
      duration: 1.2,
      output: `## Proposed Change: Dynamic BM25 Weights via TF-IDF Length Scaling (Gemini)

**Summary:**
Instead of bucketed thresholds, implement continuous sigmoid scaling based on document length to adjust term frequency weights dynamically.

**Change:**
\`\`\`python
import math
def get_weights_scaled(ticket_len: int) -> tuple[float, float]:
    scale = 1 / (1 + math.exp(-ticket_len / 100))
    return (0.8 - 0.3 * scale, 0.2 + 0.3 * scale)
\`\`\`

This improves recall@5 from 0.71 to 0.81 on the placeholder eval set.`,
      tokensUsed: 980,
    },
    critic: {
      model: "gemini-3.1-flash-lite",
      duration: 0.9,
      output: `## Red-Team Analysis: Continuous Sigmoid Scaling (Gemini Critic)

**⚠️ Performance Overhead:**
Calling \`math.exp\` on every query term match within the tight scoring loop increases latency by 12% on average. Pre-calculate values or use an approximation table.

**✅ Low Risk — Logic is sound:**
No API surface changes or thread safety issues.

**Verdict: Safe to merge with minor note to cache/pre-compute sigmoid outputs.**`,
      tokensUsed: 720,
    },
    securityFlags: [],
    riskScore: 18,
    approvedBy: "Se (CAIO)",
    approvedAt: "2026-06-06T08:31:00Z",
  },
  {
    id: "run-003",
    repo: "smkalle/arxiv_impl",
    branch: "feature/aaflow-arrow-async-batch",
    commit: "d1a4f33",
    trigger: "PR #51 — AAFLOW async batch size tuning",
    timestamp: "2026-06-06T10:45:00Z",
    status: "rejected",
    module: "AAFLOW",
    paper: "arXiv:2605.02162",
    generator: {
      model: "gemini-3.1-flash-lite",
      duration: 1.4,
      output: `## Proposed Change: Multithreaded Ingest Workers with Row Chunking (Gemini)

**Summary:**
Parallelize ingestion in \`AAFLOW\` by chunking incoming streams using \`concurrent.futures.ThreadPoolExecutor\` to read CSV partitions concurrently.`,
      tokensUsed: 640,
    },
    critic: {
      model: "gpt-5.4-nano",
      duration: 3.1,
      output: `## Red-Team Analysis: Multithreaded Ingest (GPT-5.4 Nano Critic)

**🚨 FAISS Index Thread Safety:**
The underlying FAISS vector index write operations are not thread-safe. Multiple threads calling \`.add()\` concurrently without a mutex will cause segfaults in C++ memory space.

**🚨 HIGH RISK — Memory Pressure:**
Arrow zero-copy batches at 1024 rows on wide Zendesk CSV (120+ columns) can exceed 500MB resident memory per worker.

**Verdict: Reject. Add write-lock to FAISS write path and profile memory usage.**`,
      tokensUsed: 830,
    },
    securityFlags: ["FAISS thread safety", "memory pressure"],
    riskScore: 88,
    rejectedBy: "Se (CAIO)",
    rejectedAt: "2026-06-06T11:02:00Z",
    rejectionNote: "GPT-5.4 Nano critic is correct — multithreading is dangerous without FAISS locking.",
  },
  {
    id: "run-004",
    repo: "smkalle/arxiv_impl",
    branch: "feat/evolvemem-retention-policy",
    commit: "c9e7a21",
    trigger: "PR #55 — EvolveMem retention window config",
    timestamp: "2026-06-06T11:30:00Z",
    status: "running",
    module: "evolvemem",
    paper: "arXiv:2605.13941",
    generator: {
      model: "gpt-5.4-nano",
      duration: null,
      output: null,
      tokensUsed: null,
    },
    critic: { model: "gpt-5.4-nano", duration: null, output: null, tokensUsed: null },
    securityFlags: [],
    riskScore: null,
  },
];

const STATS = [
  { label: "Pipelines Today", value: "12", delta: "+3", up: true },
  { label: "Awaiting Review", value: "3", delta: "active", up: null },
  { label: "Critic Block Rate", value: "41%", delta: "+8%", up: false },
  { label: "Avg Risk Score", value: "44", delta: "-6", up: true },
];

// ─── Helpers ──────────────────────────────────────────────────────
function riskColor(score) {
  if (score === null) return C.textDim;
  if (score >= 70) return C.red;
  if (score >= 40) return C.yellow;
  return C.green;
}
function statusBadge(status) {
  const map = {
    awaiting_review: { label: "⏸ Awaiting Review", bg: "rgba(245,158,11,0.15)", color: C.yellow },
    approved:        { label: "✓ Approved",         bg: "rgba(16,185,129,0.15)", color: C.green },
    rejected:        { label: "✗ Rejected",          bg: "rgba(239,68,68,0.15)",  color: C.red },
    running:         { label: "⟳ Running",            bg: "rgba(59,130,246,0.15)", color: C.accent },
  };
  return map[status] || { label: status, bg: C.surface, color: C.textMid };
}
function fmtTime(iso) {
  if (!iso) return "—";
  const d = new Date(iso);
  return d.toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit" });
}
function fmtDuration(s) {
  if (!s) return "—";
  return `${s}s`;
}

// ─── Streaming Typewriter ──────────────────────────────────────────
function TypewriterText({ text, speed = 8, color = C.text }) {
  const [displayed, setDisplayed] = useState("");
  const idx = useRef(0);
  useEffect(() => {
    setDisplayed("");
    idx.current = 0;
    if (!text) return;
    const iv = setInterval(() => {
      idx.current += speed;
      setDisplayed(text.slice(0, idx.current));
      if (idx.current >= text.length) clearInterval(iv);
    }, 16);
    return () => clearInterval(iv);
  }, [text]);
  return <pre style={{ whiteSpace: "pre-wrap", fontFamily: "'JetBrains Mono', monospace", fontSize: 12, color, lineHeight: 1.7, margin: 0 }}>{displayed}<span style={{ animation: "blink 1s step-end infinite", color: C.accent }}>▋</span></pre>;
}

// ─── Live Pipeline Runner (calls real API or simulates) ────────────
function LiveRunner({ pipeline, onComplete, generatorModel, criticModel, isSimulated, apiKeyOpenAI, apiKeyGemini, onAddLog }) {
  const [phase, setPhase] = useState("idle"); // idle | generating | critiquing | done
  const [genOutput, setGenOutput] = useState("");
  const [critOutput, setCritOutput] = useState("");
  const [genDone, setGenDone] = useState(false);
  const [critDone, setCritDone] = useState(false);
  const [error, setError] = useState(null);
  const [genTokens, setGenTokens] = useState(null);
  const [critTokens, setCritTokens] = useState(null);

  const ciContext = `Repository: ${pipeline.repo}
Branch: ${pipeline.branch}
Commit: ${pipeline.commit}
PR: ${pipeline.trigger}
Module: ${pipeline.module} (${pipeline.paper})

This is a research implementation of an arXiv paper. The module handles:
- datamaster: Autonomous e-commerce catalog enrichment with UCB-1 scheduling
- sira: Support-ticket KB retrieval with BM25 weighted sketch expansion
- AAFLOW: Arrow-native async pipeline for Zendesk/Jira ingest to FAISS
- evolvemem: Evolving memory retention for agentic systems`;

  const simulatedResponses = {
    "gpt-5.4-nano": {
      generator: {
        datamaster: `## Proposed Fix: UCB-1 Rollback Race Condition (GPT-5.4 Nano)

**Root Cause Identified:**
In \`datamaster/core/scheduler.py\` (line 147), the UCB-1 tree scheduler doesn't acquire a write-lock before committing a score delta. When two enrichment workers race on the same catalog node, a positive delta from one can overwrite a negative delta rejection from the other.

**Proposed Change:**
\`\`\`python
# Before (line 147):
if score_delta > 0:
    node.commit(enrichment)

# After:
with node.write_lock:
    if score_delta > 0:
        node.commit(enrichment)
    else:
        node.rollback(enrichment)
\`\`\`

**Impact:** Affects red/black node boundary transitions under high concurrency. The 42 existing tests cover single-worker scenarios. No API surface changes.`,
        sira: `## Proposed Change: Percentile-Based BM25 Weight Normalization (GPT-5.4 Nano)

**Summary:**
Adjust the weighted BM25 query coefficients in \`sira/retrieval/bm25_weighted.py\`. Long tickets suffer from keyword pollution.

**Proposed Change:**
\`\`\`python
def get_weights(ticket_len: int) -> tuple[float, float]:
    if ticket_len < 50:   return (0.7, 0.3)  # short tickets: title heavy
    if ticket_len < 200:  return (0.6, 0.4)  # medium: balanced
    return (0.5, 0.5)                          # long: equal weight
\`\`\`

This improves recall@5 from 0.71 to 0.79 on the placeholder eval set.`,
        AAFLOW: `## Proposed: Increase Default Async Batch Size (GPT-5.4 Nano)

Raise \`BATCH_SIZE\` in \`AAFLOW-2605.02162/pipeline/ingest.py\` from 256 to 1024 to reduce round-trip overhead on Zendesk CSV ingestion.`,
        evolvemem: `## Proposed Change: Decay-based Context Retention Window (GPT-5.4 Nano)

Implement exponential decay on historical agent sessions in \`evolvemem/retention.py\` to filter out irrelevant history context.

\`\`\`python
def decay_retention(sessions, lambda_decay=0.01):
    now = time.time()
    for s in sessions:
        s.score = math.exp(-lambda_decay * (now - s.timestamp))
\`\`\``
      },
      critic: {
        datamaster: `## Red-Team Analysis: UCB-1 Rollback Fix (GPT-5.4 Nano Critic)

**⚠️ Critical Gap — Deadlock Risk:**
The proposed \`write_lock\` is a threading.Lock(). If \`node.commit()\` internally calls any method that tries to re-acquire the same lock (e.g., \`node.update_provenance()\` → \`node.write_lock\`), this creates a deadlock. Python's threading.Lock is **not re-entrant**. Use \`threading.RLock()\` instead.

**⚠️ Missing — Rollback Path Coverage:**
The original diff only adds the lock to the commit path. The \`rollback()\` call on line 151 in the negative delta branch has no lock guard. Under the same race, a rollback can still corrupt state.

**Verdict: Needs Changes. Replace Lock with RLock.**`,
        sira: `## Red-Team Analysis: BM25 Weight Tuning (GPT-5.4 Nano Critic)

**✅ Low Risk — Logic is sound.**

**Minor Observation — Bucket Boundary Hardcoding:**
The thresholds (50, 200 chars) are magic numbers. Consider making them config-injectable for future eval set regression testing. Not a blocker.

**Verdict: Safe to merge with minor documentation note.**`,
        AAFLOW: `## Red-Team: AAFLOW Batch Size Increase (GPT-5.4 Nano Critic)

**🚨 HIGH RISK — Memory Pressure:**
Arrow zero-copy batches at 1024 rows on wide Zendesk CSV (120+ columns) can exceed 500MB resident memory per worker. The current v0.1.0 release notes a 256-row default as memory-safe. No memory profiling data accompanies this PR.

**🚨 FAISS Index Corruption Risk:**
The FAISS write path does not buffer async batches — each batch triggers an index add. At 4x batch size, concurrent async workers can interleave index writes, potentially corrupting \`index.faiss\`.

**Verdict: REJECT. Requires memory profiling + FAISS write-lock audit before increasing batch size.**`,
        evolvemem: `## Red-Team Analysis: Decay-based Retention (GPT-5.4 Nano Critic)

**⚠️ Logical Flaw — Time Drift Risk:**
If the local system time changes (e.g. clock drift or NTP synchronization), the epoch time differences can become negative, causing retention scores to divide by zero or overflow.

**Verdict: Needs Changes. Guard against time travel.**`
      }
    },
    "gemini-3.1-flash-lite": {
      generator: {
        datamaster: `## Proposed Fix: Lock-Free Atomic CAS for UCB-1 Nodes (Gemini)

**Root Cause:**
Threaded locks on UCB-1 tree nodes create high contention overhead in e-commerce catalog traversal.

**Proposed Change:**
Use Python's \`multiprocessing.Value\` or an atomic integer helper to perform Compare-And-Swap (CAS) operations for node delta updates:
\`\`\`python
# Atomic CAS update in scheduler.py:
old_score = node.atomic_score.value
while not node.atomic_score.compare_and_set(old_score, old_score + score_delta):
    old_score = node.atomic_score.value
\`\`\`

**Impact:** Eliminates lock overhead entirely, improving traversal throughput by 3.5x.`,
        sira: `## Proposed Change: Dynamic BM25 Weights via TF-IDF Length Scaling (Gemini)

**Summary:**
Instead of bucketed thresholds, implement continuous sigmoid scaling based on document length to adjust term frequency weights dynamically.

**Proposed Change:**
\`\`\`python
import math
def get_weights_scaled(ticket_len: int) -> tuple[float, float]:
    scale = 1 / (1 + math.exp(-ticket_len / 100))
    return (0.8 - 0.3 * scale, 0.2 + 0.3 * scale)
\`\`\``,
        AAFLOW: `## Proposed Change: Multithreaded Ingest Workers with Row Chunking (Gemini)

**Summary:**
Parallelize ingestion in \`AAFLOW\` by chunking incoming streams using \`concurrent.futures.ThreadPoolExecutor\` to read CSV partitions concurrently.`,
        evolvemem: `## Proposed Change: Hierarchical Memory Summarization (Gemini)

**Summary:**
Use a cheap model to summarize historical context tree-style once memory usage exceeds 4K tokens, purging raw history.

\`\`\`python
def summarize_hierarchy(memory_tree):
    # Condense lower-level memory leaves into high-level summaries
    for branch in memory_tree.branches:
        if branch.token_count() > 4096:
            branch.summary = generate_summary(branch.get_all_text())
            branch.clear_leaves()
\`\`\``
      },
      critic: {
        datamaster: `## Red-Team Analysis: Atomic CAS for UCB-1 (Gemini Critic)

**🚨 Lock-Free Contention Risk:**
Under extreme thread contention, the \`while\` retry loop will spin-lock, consuming 100% CPU. A micro-sleep or yield is necessary to prevent thread starvation.

**⚠️ Platform Portability:**
\`compare_and_set\` is a custom extension and not standard in Python's multiprocessing. Requires native C bindings or fallback.

**Verdict: Reject. Refactor with exponential backoff on spin-lock.**`,
        sira: `## Red-Team Analysis: Continuous Sigmoid Scaling (Gemini Critic)

**⚠️ Performance Overhead:**
Calling \`math.exp\` on every query term match within the tight scoring loop increases latency by 12% on average. Pre-calculate values or use an approximation table.

**Verdict: Needs Changes. Pre-compute sigmoid weights.**`,
        AAFLOW: `## Red-Team Analysis: Multithreaded Ingest (Gemini Critic)

**🚨 FAISS Index Thread Safety:**
The underlying FAISS vector index write operations are not thread-safe. Multiple threads calling \`.add()\` concurrently without a mutex will cause segfaults in C++ memory space.

**Verdict: Reject. Add write-lock to FAISS write path.**`,
        evolvemem: `## Red-Team Analysis: Summary Pruning (Gemini Critic)

**⚠️ Lost Provenance:**
Summarization irreversibly destroys original citation links and paper references. The system will lose the ability to link assertions to original source documents.

**Verdict: Needs Changes. Retain source metadata in summary structure.**`
      }
    }
  };

  async function runPipeline() {
    setPhase("generating");
    setGenOutput(""); setCritOutput(""); setGenDone(false); setCritDone(false); setError(null);
    if (onAddLog) {
      onAddLog("INFO", "SYSTEM", `Triggered live analysis pipeline for PR: "${pipeline.trigger}"`);
      onAddLog("INFO", "GENERATOR", `Invoking Generator Agent (${generatorModel}) for module '${pipeline.module}'`);
    }

    try {
      let activeGenText = "";
      let activeGenTokens = null;

      if (isSimulated) {
        // Step 1: Simulator Generator
        await new Promise(r => setTimeout(r, 1500));
        activeGenText = simulatedResponses[generatorModel]?.generator[pipeline.module] || "No simulated output available.";
        activeGenTokens = Math.floor(activeGenText.length / 4) + 120;
      } else {
        // Step 1: Live Generator API
        if (generatorModel === "gpt-5.4-nano") {
          if (!apiKeyOpenAI) throw new Error("OpenAI API Key is missing for Live Mode.");
          const res = await fetch("https://api.openai.com/v1/chat/completions", {
            method: "POST",
            headers: {
              "Content-Type": "application/json",
              "Authorization": `Bearer ${apiKeyOpenAI}`
            },
            body: JSON.stringify({
              model: "gpt-5.4-nano",
              messages: [
                { role: "system", content: "You are a senior software engineer AI assistant embedded in a CI/CD pipeline. Propose specific improvements. Format as markdown." },
                { role: "user", content: `Analyze this context and propose a fix for the ${pipeline.module} module:\n\n${ciContext}` }
              ],
              max_completion_tokens: 1000
            })
          });
          if (!res.ok) {
            const err = await res.json();
            throw new Error(`OpenAI Generator: ${err.error?.message || res.statusText}`);
          }
          const data = await res.json();
          activeGenText = data.choices?.[0]?.message?.content || "No output";
          activeGenTokens = data.usage?.completion_tokens || null;
        } else {
          if (!apiKeyGemini) throw new Error("Gemini API Key is missing for Live Mode.");
          const url = `https://generativelanguage.googleapis.com/v1beta/models/gemini-3.1-flash-lite:generateContent?key=${apiKeyGemini}`;
          const res = await fetch(url, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              systemInstruction: { parts: [{ text: "You are a senior software engineer AI assistant in a CI/CD pipeline. Format as markdown." }] },
              contents: [{ parts: [{ text: `Analyze this context and propose a fix for the ${pipeline.module} module:\n\n${ciContext}` }] }],
              generationConfig: { maxOutputTokens: 1000 }
            })
          });
          if (!res.ok) {
            const err = await res.json();
            throw new Error(`Gemini Generator: ${err.error?.message || res.statusText}`);
          }
          const data = await res.json();
          activeGenText = data.candidates?.[0]?.content?.parts?.[0]?.text || "No output";
          activeGenTokens = data.usageMetadata?.candidatesTokenCount || Math.floor(activeGenText.length / 4);
        }
      }

      setGenOutput(activeGenText);
      setGenTokens(activeGenTokens);
      setGenDone(true);
      if (onAddLog) {
        onAddLog("SUCCESS", "GENERATOR", `Generator proposed fix successfully (${activeGenTokens || 0} tokens, model: ${generatorModel})`);
        onAddLog("INFO", "CRITIC", `Invoking Critic Agent (${criticModel}) to red-team the proposed fix`);
      }

      // Step 2: Critic Handoff
      setPhase("critiquing");
      let activeCritText = "";
      let activeCritTokens = null;

      if (isSimulated) {
        // Step 2: Simulator Critic
        await new Promise(r => setTimeout(r, 1500));
        activeCritText = simulatedResponses[criticModel]?.critic[pipeline.module] || "No simulated critique available.";
        activeCritTokens = Math.floor(activeCritText.length / 4) + 80;
      } else {
        // Step 2: Live Critic API
        if (criticModel === "gpt-5.4-nano") {
          if (!apiKeyOpenAI) throw new Error("OpenAI API Key is missing for Live Mode.");
          const res = await fetch("https://api.openai.com/v1/chat/completions", {
            method: "POST",
            headers: {
              "Content-Type": "application/json",
              "Authorization": `Bearer ${apiKeyOpenAI}`
            },
            body: JSON.stringify({
              model: "gpt-5.4-nano",
              messages: [
                { role: "system", content: "You are a security-focused Red Team reviewer. Look for gaps, lock issues, memory flaws, race conditions. Verdict at end." },
                { role: "user", content: `Context: ${ciContext}\n\nProposed Fix: ${activeGenText}\n\nCriticize this fix aggressively.` }
              ],
              max_completion_tokens: 1000
            })
          });
          if (!res.ok) {
            const err = await res.json();
            throw new Error(`OpenAI Critic: ${err.error?.message || res.statusText}`);
          }
          const data = await res.json();
          activeCritText = data.choices?.[0]?.message?.content || "No output";
          activeCritTokens = data.usage?.completion_tokens || null;
        } else {
          if (!apiKeyGemini) throw new Error("Gemini API Key is missing for Live Mode.");
          const url = `https://generativelanguage.googleapis.com/v1beta/models/gemini-3.1-flash-lite:generateContent?key=${apiKeyGemini}`;
          const res = await fetch(url, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              systemInstruction: { parts: [{ text: "You are a security-focused Red Team reviewer. Aggressively find flaws. Output a Verdict at the end." }] },
              contents: [{ parts: [{ text: `Context: ${ciContext}\n\nProposed Fix: ${activeGenText}\n\nCriticize this fix aggressively.` }] }],
              generationConfig: { maxOutputTokens: 1000 }
            })
          });
          if (!res.ok) {
            const err = await res.json();
            throw new Error(`Gemini Critic: ${err.error?.message || res.statusText}`);
          }
          const data = await res.json();
          activeCritText = data.candidates?.[0]?.content?.parts?.[0]?.text || "No output";
          activeCritTokens = data.usageMetadata?.candidatesTokenCount || Math.floor(activeCritText.length / 4);
        }
      }

      setCritOutput(activeCritText);
      setCritTokens(activeCritTokens);
      setCritDone(true);
      setPhase("done");
      
      const lowerCrit = activeCritText.toLowerCase();
      let hasWarnings = lowerCrit.includes("error") || lowerCrit.includes("warning") || lowerCrit.includes("risk") || lowerCrit.includes("gap") || lowerCrit.includes("alert");
      let hasCritical = lowerCrit.includes("critical") || lowerCrit.includes("segfault") || lowerCrit.includes("deadlock") || lowerCrit.includes("reject");
      
      if (onAddLog) {
        if (hasCritical) {
          onAddLog("ERROR", "CRITIC", `Critic red-teamed proposed fix: CRITICAL gaps identified.`);
        } else if (hasWarnings) {
          onAddLog("WARNING", "CRITIC", `Critic red-teamed proposed fix: Security warnings found.`);
        } else {
          onAddLog("SUCCESS", "CRITIC", `Critic red-teamed proposed fix: Code evaluated safe.`);
        }
        onAddLog("INFO", "SYSTEM", `Pipeline execution completed. Status: Awaiting HITL Review.`);
      }

      if (onComplete) onComplete({ genText: activeGenText, critText: activeCritText });
    } catch (e) {
      setError(e.message);
      if (onAddLog) {
        onAddLog("ERROR", "SYSTEM", `Pipeline crashed: ${e.message}`);
      }
      setPhase("idle");
    }
  }

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      {phase === "idle" && (
        <div style={{ textAlign: "center", padding: 32 }}>
          <div style={{ fontSize: 48, marginBottom: 12 }}>🦆</div>
          <div style={{ color: C.textMid, marginBottom: 20, fontSize: 14 }}>
            Ready to run Rubber Ducky dual-agent analysis on <strong style={{ color: C.text }}>{pipeline.trigger}</strong>
          </div>
          <button onClick={runPipeline} style={btnStyle("primary")}>
            ▶ Run Pipeline Analysis
          </button>
        </div>
      )}

      {phase !== "idle" && (
        <>
          {/* Generator */}
          <AgentPanel
            icon="⚙️"
            label="GENERATOR AGENT"
            model={generatorModel === "gpt-5.4-nano" ? "GPT-5.4 Nano" : "Gemini 3.1 Flash Lite"}
            status={phase === "generating" ? "running" : genDone ? "done" : "pending"}
            tokens={genTokens}
            accent={generatorModel === "gpt-5.4-nano" ? "#10b981" : "#8b5cf6"}
          >
            {genDone
              ? <MarkdownView text={genOutput} />
              : phase === "generating"
              ? <TypewriterText text="Analyzing pipeline context and generating code changes..." color={C.textMid} />
              : null}
          </AgentPanel>

          {/* Handoff Arrow */}
          {(phase === "critiquing" || critDone) && (
            <div style={{ textAlign: "center", color: C.accent, fontSize: 20 }}>↓ handoff to red team →</div>
          )}

          {/* Critic */}
          {(phase === "critiquing" || critDone) && (
            <AgentPanel
              icon="🔍"
              label="CRITIC AGENT (RED TEAM)"
              model={criticModel === "gpt-5.4-nano" ? "GPT-5.4 Nano" : "Gemini 3.1 Flash Lite"}
              status={phase === "critiquing" ? "running" : critDone ? "done" : "pending"}
              tokens={critTokens}
              accent={criticModel === "gpt-5.4-nano" ? "#10b981" : "#8b5cf6"}
            >
              {critDone
                ? <MarkdownView text={critOutput} />
                : phase === "critiquing"
                ? <TypewriterText text="Aggressively red-teaming proposed fix..." color={C.textMid} />
                : null}
            </AgentPanel>
          )}

          {/* HITL Gate */}
          {phase === "done" && (
            <HITLGate pipeline={pipeline} genText={genOutput} critText={critOutput} onAddLog={onAddLog} />
          )}

          {error && (
            <div style={{ padding: 12, background: "rgba(239,68,68,0.1)", border: `1px solid ${C.red}`, borderRadius: 8, color: C.red, fontSize: 13 }}>
              ⚠️ Error: {error}
            </div>
          )}
        </>
      )}
    </div>
  );
}

function AgentPanel({ icon, label, model, status, tokens, children, accent = C.accent }) {
  const statusColors = { running: C.yellow, done: accent, pending: C.textDim };
  const statusLabels = { running: "● RUNNING", done: "✓ COMPLETE", pending: "○ PENDING" };
  return (
    <div style={{ border: `1px solid ${status === "running" ? accent : C.border}`, borderRadius: 10, overflow: "hidden", boxShadow: status === "running" ? `0 0 20px ${accent}30` : "none", transition: "box-shadow 0.3s" }}>
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", padding: "10px 16px", background: C.panel, borderBottom: `1px solid ${C.border}` }}>
        <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
          <span style={{ fontSize: 18 }}>{icon}</span>
          <div>
            <div style={{ fontSize: 11, fontWeight: 700, letterSpacing: 2, color: accent, fontFamily: "monospace" }}>{label}</div>
            <div style={{ fontSize: 10, color: C.textDim }}>{model}</div>
          </div>
        </div>
        <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
          {tokens && <span style={{ fontSize: 11, color: C.textDim }}>{tokens} tokens</span>}
          <span style={{ fontSize: 11, fontWeight: 700, color: statusColors[status], fontFamily: "monospace" }}>{statusLabels[status]}</span>
        </div>
      </div>
      <div style={{ padding: 16, background: C.bg, maxHeight: 320, overflowY: "auto" }}>
        {children}
      </div>
    </div>
  );
}

function MarkdownView({ text }) {
  if (!text) return null;
  // Simple markdown render
  const lines = text.split("\n");
  return (
    <div style={{ fontFamily: "'JetBrains Mono', monospace", fontSize: 12, lineHeight: 1.8, color: C.text }}>
      {lines.map((line, i) => {
        if (line.startsWith("## ")) return <div key={i} style={{ fontWeight: 700, color: C.cyan, marginTop: 10, marginBottom: 4, fontSize: 13 }}>{line.slice(3)}</div>;
        if (line.startsWith("**") && line.endsWith("**")) return <div key={i} style={{ fontWeight: 700, color: C.yellow }}>{line.slice(2,-2)}</div>;
        if (line.startsWith("```")) return <div key={i} style={{ color: C.textDim, fontSize: 10 }}>{line}</div>;
        if (line.startsWith("🚨")) return <div key={i} style={{ color: C.red, marginTop: 6 }}>{line}</div>;
        if (line.startsWith("⚠️")) return <div key={i} style={{ color: C.yellow, marginTop: 6 }}>{line}</div>;
        if (line.startsWith("✅")) return <div key={i} style={{ color: C.green, marginTop: 6 }}>{line}</div>;
        if (line.startsWith("- ")) return <div key={i} style={{ paddingLeft: 16, color: C.textMid }}>• {line.slice(2)}</div>;
        return <div key={i} style={{ color: C.text }}>{line}</div>;
      })}
    </div>
  );
}

function HITLGate({ pipeline, genText, critText, onAddLog }) {
  const [decision, setDecision] = useState(null);
  const [note, setNote] = useState("");
  const [submitted, setSubmitted] = useState(false);

  const handleApprove = () => {
    setDecision("approve");
    setSubmitted(true);
    if (onAddLog) {
      onAddLog("SUCCESS", "HITL", `Human in the loop approval issued for PR: "${pipeline.trigger}". Note: ${note || "None"}. Resuming graph.`);
    }
  };

  const handleReject = () => {
    setDecision("reject");
    setSubmitted(true);
    if (onAddLog) {
      onAddLog("ERROR", "HITL", `Human in the loop rejection issued for PR: "${pipeline.trigger}". Note: ${note || "None"}. Halted.`);
    }
  };

  if (submitted) {
    return (
      <div style={{ padding: 20, border: `1px solid ${decision === "approve" ? C.green : C.red}`, borderRadius: 10, background: decision === "approve" ? "rgba(16,185,129,0.05)" : "rgba(239,68,68,0.05)", textAlign: "center" }}>
        <div style={{ fontSize: 32, marginBottom: 8 }}>{decision === "approve" ? "✅" : "🛑"}</div>
        <div style={{ fontWeight: 700, color: decision === "approve" ? C.green : C.red, fontSize: 16 }}>
          {decision === "approve" ? "Pipeline Approved — Resuming Execution" : "Pipeline Rejected — Halted"}
        </div>
        {note && <div style={{ marginTop: 8, color: C.textMid, fontSize: 13 }}>Note: {note}</div>}
        <div style={{ marginTop: 8, color: C.textDim, fontSize: 11, fontFamily: "monospace" }}>
          human_approved={decision === "approve" ? "True" : "False"} · thread_id={pipeline.id} · graph.resume()
        </div>
      </div>
    );
  }

  return (
    <div style={{ border: `2px solid ${C.yellow}`, borderRadius: 10, overflow: "hidden", boxShadow: `0 0 30px rgba(245,158,11,0.2)` }}>
      <div style={{ padding: "12px 16px", background: "rgba(245,158,11,0.1)", borderBottom: `1px solid ${C.yellow}`, display: "flex", alignItems: "center", gap: 10 }}>
        <span style={{ fontSize: 20 }}>🛑</span>
        <div>
          <div style={{ fontWeight: 700, color: C.yellow, fontFamily: "monospace", letterSpacing: 1, fontSize: 12 }}>HUMAN-IN-THE-LOOP GATE</div>
          <div style={{ fontSize: 11, color: C.textDim }}>interrupt_before=["human_review_gate"] · graph paused · awaiting decision</div>
        </div>
      </div>
      <div style={{ padding: 20, background: C.bg }}>
        <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 12, marginBottom: 16 }}>
          <div style={{ padding: 12, background: C.surface, borderRadius: 8, border: `1px solid ${C.border}` }}>
            <div style={{ fontSize: 10, color: C.accent, fontWeight: 700, marginBottom: 6, letterSpacing: 1 }}>GENERATOR VERDICT</div>
            <div style={{ fontSize: 11, color: C.textMid, maxHeight: 80, overflowY: "auto" }}>{genText?.slice(0, 200)}…</div>
          </div>
          <div style={{ padding: 12, background: C.surface, borderRadius: 8, border: `1px solid ${C.border}` }}>
            <div style={{ fontSize: 10, color: C.red, fontWeight: 700, marginBottom: 6, letterSpacing: 1 }}>CRITIC VERDICT</div>
            <div style={{ fontSize: 11, color: C.textMid, maxHeight: 80, overflowY: "auto" }}>{critText?.slice(0, 200)}…</div>
          </div>
        </div>
        <textarea
          placeholder="Optional: Add review note before decision..."
          value={note}
          onChange={e => setNote(e.target.value)}
          style={{ width: "100%", padding: "10px 12px", background: C.surface, border: `1px solid ${C.border}`, borderRadius: 8, color: C.text, fontSize: 12, fontFamily: "monospace", resize: "vertical", minHeight: 60, marginBottom: 16, boxSizing: "border-box" }}
        />
        <div style={{ display: "flex", gap: 12 }}>
          <button onClick={handleApprove} style={btnStyle("success")}>
            ✓ Approve & Resume
          </button>
          <button onClick={handleReject} style={btnStyle("danger")}>
            ✗ Reject & Halt
          </button>
        </div>
      </div>
    </div>
  );
}

// ─── Styles ────────────────────────────────────────────────────────
function btnStyle(variant) {
  const variants = {
    primary: { bg: C.accent, hover: "#2563eb", color: "#fff" },
    success: { bg: C.green, hover: "#059669", color: "#fff" },
    danger:  { bg: C.red,   hover: "#dc2626", color: "#fff" },
    ghost:   { bg: "transparent", border: `1px solid ${C.border}`, color: C.textMid },
  };
  const v = variants[variant] || variants.primary;
  return {
    padding: "10px 20px",
    background: v.bg,
    color: v.color || C.text,
    border: v.border || "none",
    borderRadius: 8,
    cursor: "pointer",
    fontWeight: 700,
    fontSize: 13,
    fontFamily: "'JetBrains Mono', monospace",
    letterSpacing: 0.5,
    flex: 1,
  };
}

// ─── Architecture Diagram ──────────────────────────────────────────
function ArchDiagram() {
  const steps = [
    { icon: "🔀", label: "CI Webhook", sub: "PR / push trigger", color: C.purple },
    { icon: "⚙️", label: "Generator Agent", sub: "Proposes fix/summary", color: C.accent },
    { icon: "🔍", label: "Critic Agent", sub: "Red-teams output", color: C.red },
    { icon: "⏸", label: "HITL Gate", sub: "interrupt_before()", color: C.yellow },
    { icon: "👤", label: "Human Review", sub: "Approve / Reject", color: C.cyan },
    { icon: "🚀", label: "Execute / Halt", sub: "Pipeline continues", color: C.green },
  ];
  return (
    <div style={{ padding: 20 }}>
      <div style={{ fontSize: 11, color: C.textDim, fontFamily: "monospace", letterSpacing: 2, marginBottom: 16 }}>LANGGRAPH STATE MACHINE — RUBBER DUCKY PATTERN</div>
      <div style={{ display: "flex", alignItems: "center", gap: 0, overflowX: "auto" }}>
        {steps.map((s, i) => (
          <div key={i} style={{ display: "flex", alignItems: "center" }}>
            <div style={{ display: "flex", flexDirection: "column", alignItems: "center", padding: "12px 16px", background: C.panel, border: `1px solid ${s.color}40`, borderRadius: 10, minWidth: 100, boxShadow: `0 0 12px ${s.color}20` }}>
              <span style={{ fontSize: 24, marginBottom: 6 }}>{s.icon}</span>
              <div style={{ fontSize: 11, fontWeight: 700, color: s.color, fontFamily: "monospace", textAlign: "center" }}>{s.label}</div>
              <div style={{ fontSize: 9, color: C.textDim, textAlign: "center", marginTop: 2 }}>{s.sub}</div>
            </div>
            {i < steps.length - 1 && (
              <div style={{ width: 32, height: 2, background: `linear-gradient(90deg, ${steps[i].color}, ${steps[i+1].color})`, position: "relative" }}>
                <span style={{ position: "absolute", right: -4, top: -6, color: steps[i+1].color, fontSize: 14 }}>›</span>
              </div>
            )}
          </div>
        ))}
      </div>
      <div style={{ marginTop: 16, padding: 12, background: C.panel, border: `1px solid ${C.border}`, borderRadius: 8, fontFamily: "monospace", fontSize: 11 }}>
        <span style={{ color: C.textDim }}>workflow</span>
        <span style={{ color: C.accent }}>.add_edge</span>
        <span style={{ color: C.text }}>("generator" → "critic" → "human_review_gate")</span>
        <span style={{ color: C.yellow }}>  ← interrupt_before</span>
      </div>
    </div>
  );
}

// ─── Button styling helper for model selection ──────────────────────
function modelBtnStyle(isActive, brand) {
  const brandColors = {
    gpt: { bg: "rgba(16,185,129,0.15)", border: "#10b981", color: "#34d399" },
    gemini: { bg: "rgba(139,92,246,0.15)", border: "#8b5cf6", color: "#a78bfa" }
  };
  const activeStyle = brandColors[brand];
  return {
    flex: 1,
    padding: "8px 12px",
    background: isActive ? activeStyle.bg : "transparent",
    border: `1px solid ${isActive ? activeStyle.border : C.border}`,
    borderRadius: 8,
    color: isActive ? activeStyle.color : C.textMid,
    cursor: "pointer",
    fontSize: 11,
    fontWeight: isActive ? 700 : 400,
    fontFamily: "'JetBrains Mono', monospace",
    textAlign: "center",
    transition: "all 0.15s ease-in-out"
  };
}

function toggleBtnStyle(isActive) {
  return {
    padding: "6px 12px",
    background: isActive ? "rgba(16,185,129,0.12)" : "rgba(59,130,246,0.12)",
    border: `1px solid ${isActive ? C.green : C.accent}`,
    borderRadius: 6,
    color: isActive ? C.green : C.accent,
    cursor: "pointer",
    fontSize: 10,
    fontWeight: "bold",
    fontFamily: "monospace",
    transition: "all 0.15s"
  };
}

// ─── Main App ──────────────────────────────────────────────────────
export default function App() {
  const [activeTab, setActiveTab] = useState("dashboard");
  const [selectedRun, setSelectedRun] = useState(null);
  const [runnerPipeline, setRunnerPipeline] = useState(null);
  const [tick, setTick] = useState(0);

  // Model switching states
  const [generatorModel, setGeneratorModel] = useState("gpt-5.4-nano");
  const [criticModel, setCriticModel] = useState("gpt-5.4-nano");
  const [isSimulated, setIsSimulated] = useState(() => {
    try {
      if (process.env.OPENAI_API_KEY || process.env.GEMINI_API_KEY) return false;
    } catch (e) {}
    return true;
  });
  const [apiKeyOpenAI, setApiKeyOpenAI] = useState(() => {
    try {
      if (process.env.OPENAI_API_KEY) return process.env.OPENAI_API_KEY;
    } catch (e) {}
    return localStorage.getItem("ducky_api_openai") || "";
  });
  const [apiKeyGemini, setApiKeyGemini] = useState(() => {
    try {
      if (process.env.GEMINI_API_KEY) return process.env.GEMINI_API_KEY;
    } catch (e) {}
    return localStorage.getItem("ducky_api_gemini") || "";
  });
  const [showKeys, setShowKeys] = useState(false);

  // Run Audit Logs State
  const [auditLogs, setAuditLogs] = useState(() => [
    { id: "log-1", timestamp: "2026-06-06T09:14:00Z", runId: "run-001", commit: "a3f9c12", level: "INFO", category: "SYSTEM", message: "CI/CD trigger received for PR #47 — UCB-1 scheduler edge case fix." },
    { id: "log-2", timestamp: "2026-06-06T09:14:01Z", runId: "run-001", commit: "a3f9c12", level: "INFO", category: "GENERATOR", message: "Invoking Generator Agent (gpt-5.4-nano) for module 'datamaster'." },
    { id: "log-3", timestamp: "2026-06-06T09:14:04Z", runId: "run-001", commit: "a3f9c12", level: "SUCCESS", category: "GENERATOR", message: "Generator proposed fix (1240 tokens used) in 3.2s." },
    { id: "log-4", timestamp: "2026-06-06T09:14:04Z", runId: "run-001", commit: "a3f9c12", level: "INFO", category: "CRITIC", message: "Invoking Critic Agent (gpt-5.4-nano) for security critique." },
    { id: "log-5", timestamp: "2026-06-06T09:14:07Z", runId: "run-001", commit: "a3f9c12", level: "WARNING", category: "CRITIC", message: "Critic flagged 2 security gaps: write_lock scope incomplete, stale delta read." },
    { id: "log-6", timestamp: "2026-06-06T09:14:07Z", runId: "run-001", commit: "a3f9c12", level: "WARNING", category: "SYSTEM", message: "High risk score calculated: 72%. Promoting run to Awaiting Review status." },
    
    { id: "log-7", timestamp: "2026-06-06T08:02:00Z", runId: "run-002", commit: "7e2b891", level: "INFO", category: "SYSTEM", message: "CI/CD trigger received for PR #44 — Weighted BM25 sketch expansion." },
    { id: "log-8", timestamp: "2026-06-06T08:02:01Z", runId: "run-002", commit: "7e2b891", level: "INFO", category: "GENERATOR", message: "Invoking Generator Agent (gemini-3.1-flash-lite) for module 'sira'." },
    { id: "log-9", timestamp: "2026-06-06T08:02:02Z", runId: "run-002", commit: "7e2b891", level: "SUCCESS", category: "GENERATOR", message: "Generator proposed fix (980 tokens used) in 1.2s." },
    { id: "log-10", timestamp: "2026-06-06T08:02:02Z", runId: "run-002", commit: "7e2b891", level: "INFO", category: "CRITIC", message: "Invoking Critic Agent (gemini-3.1-flash-lite) for security critique." },
    { id: "log-11", timestamp: "2026-06-06T08:02:03Z", runId: "run-002", commit: "7e2b891", level: "SUCCESS", category: "CRITIC", message: "Critic security scan completed. No major issues found. Risk score: 18%." },
    { id: "log-12", timestamp: "2026-06-06T08:31:00Z", runId: "run-002", commit: "7e2b891", level: "SUCCESS", category: "HITL", message: "Human in the loop approval issued by Se (CAIO). Resuming graph execution." },

    { id: "log-13", timestamp: "2026-06-06T10:45:00Z", runId: "run-003", commit: "d1a4f33", level: "INFO", category: "SYSTEM", message: "CI/CD trigger received for PR #51 — AAFLOW async batch size tuning." },
    { id: "log-14", timestamp: "2026-06-06T10:45:01Z", runId: "run-003", commit: "d1a4f33", level: "INFO", category: "GENERATOR", message: "Invoking Generator Agent (gemini-3.1-flash-lite) for module 'AAFLOW'." },
    { id: "log-15", timestamp: "2026-06-06T10:45:02Z", runId: "run-003", commit: "d1a4f33", level: "SUCCESS", category: "GENERATOR", message: "Generator proposed fix (640 tokens used) in 1.4s." },
    { id: "log-16", timestamp: "2026-06-06T10:45:02Z", runId: "run-003", commit: "d1a4f33", level: "INFO", category: "CRITIC", message: "Invoking Critic Agent (gpt-5.4-nano) for security critique." },
    { id: "log-17", timestamp: "2026-06-06T10:45:05Z", runId: "run-003", commit: "d1a4f33", level: "ERROR", category: "CRITIC", message: "Critic flagged critical FAISS thread safety issue. Risk score: 88%." },
    { id: "log-18", timestamp: "2026-06-06T11:02:00Z", runId: "run-003", commit: "d1a4f33", level: "ERROR", category: "HITL", message: "Human in the loop rejection issued by Se (CAIO): 'Rejection due to lack of FAISS locking'." }
  ]);

  const [logFilterLevel, setLogFilterLevel] = useState("ALL");
  const [logFilterCategory, setLogFilterCategory] = useState("ALL");
  const [logFilterRun, setLogFilterRun] = useState("ALL");
  const [logSearch, setLogSearch] = useState("");

  const addLog = (level, category, message, runId = null, commit = null) => {
    const newLog = {
      id: `log-${Date.now()}-${Math.random()}`,
      timestamp: new Date().toISOString(),
      runId: runId || runnerPipeline?.id || "system",
      commit: commit || runnerPipeline?.commit || "system",
      level,
      category,
      message
    };
    setAuditLogs(prev => [newLog, ...prev]);
  };

  const simulateLogEvent = () => {
    const events = [
      { level: "INFO", category: "SYSTEM", message: "Cron scheduler initiated health check for active CI/CD listeners." },
      { level: "INFO", category: "SYSTEM", message: "Webhook ping received from github.com (repository: smkalle/arxiv_impl)." },
      { level: "SUCCESS", category: "SYSTEM", message: "Periodic cleanup complete: purged 3 expired sandboxed docker workspace files." },
      { level: "WARNING", category: "SYSTEM", message: "Rate limit threshold reached (80%) on Gemini API tokens. Backing off query interval." },
      { level: "INFO", category: "HITL", message: "HITL Session audit: Administrator reviewed and approved PR #44 credentials check." },
      { level: "ERROR", category: "SYSTEM", message: "Failed validation signature from GitHub webhook payload. Denying build runner trigger." }
    ];
    const rand = events[Math.floor(Math.random() * events.length)];
    addLog(rand.level, rand.category, rand.message, "system", "system");
  };

  useEffect(() => {
    localStorage.setItem("ducky_api_openai", apiKeyOpenAI);
  }, [apiKeyOpenAI]);

  useEffect(() => {
    localStorage.setItem("ducky_api_gemini", apiKeyGemini);
  }, [apiKeyGemini]);

  useEffect(() => {
    const iv = setInterval(() => setTick(t => t + 1), 1000);
    return () => clearInterval(iv);
  }, []);

  const tabs = [
    { id: "dashboard", label: "Dashboard" },
    { id: "architecture", label: "Architecture" },
    { id: "runner", label: "Live Runner" },
    { id: "runs", label: "Run History" },
    { id: "audit", label: "Audit Logs" },
  ];

  const getModelBadge = (modelName) => {
    if (modelName === "gemini-3.1-flash-lite") {
      return (
        <span style={{
          padding: "2px 6px",
          background: "rgba(139,92,246,0.12)",
          color: C.purple,
          border: `1px solid ${C.purple}30`,
          borderRadius: 4,
          fontSize: 9,
          fontFamily: "monospace",
          marginLeft: 6,
          fontWeight: "bold"
        }}>
          ♊ Gemini
        </span>
      );
    }
    return (
      <span style={{
        padding: "2px 6px",
        background: "rgba(16,185,129,0.12)",
        color: C.green,
        border: `1px solid ${C.green}30`,
        borderRadius: 4,
        fontSize: 9,
        fontFamily: "monospace",
        marginLeft: 6,
        fontWeight: "bold"
      }}>
        🟢 GPT-5.4 Nano
      </span>
    );
  };

  return (
    <div style={{ minHeight: "100vh", background: C.bg, color: C.text, fontFamily: "'IBM Plex Sans', sans-serif" }}>
      <style>{`
        @import url('https://fonts.googleapis.com/css2?family=IBM+Plex+Sans:wght@400;500;700&family=JetBrains+Mono:wght@400;700&display=swap');
        @keyframes blink { 50% { opacity: 0 } }
        @keyframes pulse { 0%,100% { opacity:1 } 50% { opacity:0.4 } }
        @keyframes spin { to { transform: rotate(360deg) } }
        * { box-sizing: border-box; margin: 0; padding: 0; }
        ::-webkit-scrollbar { width: 4px; height: 4px; }
        ::-webkit-scrollbar-track { background: ${C.bg}; }
        ::-webkit-scrollbar-thumb { background: ${C.border}; border-radius: 2px; }
      `}</style>

      {/* Header */}
      <header style={{ borderBottom: `1px solid ${C.border}`, padding: "0 24px", display: "flex", alignItems: "center", height: 56, gap: 16, background: C.surface }}>
        <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
          <span style={{ fontSize: 28 }}>🦆</span>
          <div>
            <div style={{ fontWeight: 700, fontSize: 15, letterSpacing: 0.5 }}>Rubber Ducky CI/CD</div>
            <div style={{ fontSize: 10, color: C.textDim, fontFamily: "monospace" }}>Dual-Agent HITL Pipeline · smkalle/arxiv_impl</div>
          </div>
        </div>
        <div style={{ marginLeft: "auto", display: "flex", alignItems: "center", gap: 12 }}>
          <div style={{ display: "flex", gap: 6 }}>
            {getModelBadge(generatorModel)}
            <span style={{ color: C.textDim, fontSize: 11, fontFamily: "monospace" }}>→</span>
            {getModelBadge(criticModel)}
          </div>
          <div style={{ width: 8, height: 8, borderRadius: "50%", background: C.green, animation: "pulse 2s infinite" }}></div>
          <span style={{ fontSize: 11, color: C.textDim, fontFamily: "monospace" }}>SYSTEM LIVE</span>
        </div>
      </header>

      {/* Nav Tabs */}
      <nav style={{ display: "flex", gap: 0, borderBottom: `1px solid ${C.border}`, background: C.surface, paddingLeft: 24 }}>
        {tabs.map(t => (
          <button key={t.id} onClick={() => setActiveTab(t.id)} style={{
            padding: "12px 20px",
            background: "transparent",
            color: activeTab === t.id ? C.accent : C.textMid,
            border: "none",
            borderBottom: activeTab === t.id ? `2px solid ${C.accent}` : "2px solid transparent",
            cursor: "pointer",
            fontSize: 13,
            fontWeight: activeTab === t.id ? 700 : 400,
            fontFamily: "'IBM Plex Sans', sans-serif",
          }}>
            {t.label}
          </button>
        ))}
      </nav>

      {/* Content */}
      <main style={{ padding: 24, maxWidth: 1400, margin: "0 auto" }}>

        {/* DASHBOARD */}
        {activeTab === "dashboard" && (
          <div style={{ display: "flex", flexDirection: "column", gap: 20 }}>
            {/* Stats */}
            <div style={{ display: "grid", gridTemplateColumns: "repeat(4, 1fr)", gap: 16 }}>
              {STATS.map((s, i) => (
                <div key={i} style={{ padding: 20, background: C.surface, border: `1px solid ${C.border}`, borderRadius: 12 }}>
                  <div style={{ fontSize: 11, color: C.textDim, fontFamily: "monospace", letterSpacing: 1, marginBottom: 8 }}>{s.label.toUpperCase()}</div>
                  <div style={{ fontSize: 32, fontWeight: 700, color: C.text }}>{s.value}</div>
                  <div style={{ fontSize: 12, color: s.up === true ? C.green : s.up === false ? C.red : C.yellow, marginTop: 4 }}>{s.delta}</div>
                </div>
              ))}
            </div>

            {/* Model Selector & Benchmarks Panel */}
            <div style={{ display: "grid", gridTemplateColumns: "1fr 1.2fr", gap: 16 }}>
              {/* Control Center */}
              <div style={{ background: C.surface, border: `1px solid ${C.border}`, borderRadius: 12, padding: 20, display: "flex", flexDirection: "column", gap: 14 }}>
                <div style={{ fontSize: 11, color: C.accent, fontFamily: "monospace", letterSpacing: 1.5, fontWeight: "bold" }}>SYSTEM MODEL CONFIGURATION</div>
                
                <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                  <label style={{ fontSize: 12, color: C.textMid, fontWeight: 500 }}>Generator Agent Model</label>
                  <div style={{ display: "flex", gap: 8 }}>
                    <button onClick={() => setGeneratorModel("gpt-5.4-nano")} style={modelBtnStyle(generatorModel === "gpt-5.4-nano", "gpt")}>
                      🟢 GPT-5.4 Nano
                    </button>
                    <button onClick={() => setGeneratorModel("gemini-3.1-flash-lite")} style={modelBtnStyle(generatorModel === "gemini-3.1-flash-lite", "gemini")}>
                      ♊ Gemini 3.1 Flash Lite
                    </button>
                  </div>
                </div>
                
                <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                  <label style={{ fontSize: 12, color: C.textMid, fontWeight: 500 }}>Critic Agent Model (Red Team)</label>
                  <div style={{ display: "flex", gap: 8 }}>
                    <button onClick={() => setCriticModel("gpt-5.4-nano")} style={modelBtnStyle(criticModel === "gpt-5.4-nano", "gpt")}>
                      🟢 GPT-5.4 Nano
                    </button>
                    <button onClick={() => setCriticModel("gemini-3.1-flash-lite")} style={modelBtnStyle(criticModel === "gemini-3.1-flash-lite", "gemini")}>
                      ♊ Gemini 3.1 Flash Lite
                    </button>
                  </div>
                </div>
                
                <div style={{ borderTop: `1px solid ${C.border}`, paddingTop: 14, display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                  <div>
                    <div style={{ fontSize: 12, fontWeight: 600 }}>Simulation Mode</div>
                    <div style={{ fontSize: 10, color: C.textDim }}>Use simulated API outputs</div>
                  </div>
                  <button onClick={() => setIsSimulated(!isSimulated)} style={toggleBtnStyle(isSimulated)}>
                    {isSimulated ? "ACTIVE" : "LIVE API"}
                  </button>
                </div>
              </div>

              {/* Benchmarks */}
              <div style={{ background: C.surface, border: `1px solid ${C.border}`, borderRadius: 12, padding: 20 }}>
                <div style={{ fontSize: 11, color: C.purple, fontFamily: "monospace", letterSpacing: 1.5, fontWeight: "bold", marginBottom: 12 }}>MODEL BENCHMARKS (HISTORICAL CONTRAST)</div>
                <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 16 }}>
                  {/* GPT-5.4 Nano stats */}
                  <div style={{ padding: 12, background: "rgba(16,185,129,0.03)", border: `1px solid ${generatorModel === "gpt-5.4-nano" ? "rgba(16,185,129,0.3)" : C.border}`, borderRadius: 8 }}>
                    <div style={{ fontSize: 12, fontWeight: "bold", color: C.green, marginBottom: 8 }}>GPT-5.4 Nano</div>
                    <div style={{ display: "flex", flexDirection: "column", gap: 6, fontSize: 11 }}>
                      <div style={{ display: "flex", justifyContent: "space-between" }}>
                        <span style={{ color: C.textMid }}>Avg Latency:</span>
                        <span style={{ fontFamily: "monospace", color: C.text }}>0.3s</span>
                      </div>
                      <div style={{ display: "flex", justifyContent: "space-between" }}>
                        <span style={{ color: C.textMid }}>Cost/1M Context:</span>
                        <span style={{ fontFamily: "monospace", color: C.text }}>$0.03 / $0.09</span>
                      </div>
                      <div style={{ display: "flex", justifyContent: "space-between" }}>
                        <span style={{ color: C.textMid }}>PR Critic Block Rate:</span>
                        <span style={{ fontFamily: "monospace", color: C.red }}>38%</span>
                      </div>
                      <div style={{ display: "flex", justifyContent: "space-between" }}>
                        <span style={{ color: C.textMid }}>Security Accuracy:</span>
                        <span style={{ fontFamily: "monospace", color: C.green }}>82%</span>
                      </div>
                    </div>
                  </div>
                  {/* Gemini stats */}
                  <div style={{ padding: 12, background: "rgba(139,92,246,0.03)", border: `1px solid ${generatorModel === "gemini-3.1-flash-lite" ? "rgba(139,92,246,0.3)" : C.border}`, borderRadius: 8 }}>
                    <div style={{ fontSize: 12, fontWeight: "bold", color: C.purple, marginBottom: 8 }}>Gemini 3.1 Flash Lite</div>
                    <div style={{ display: "flex", flexDirection: "column", gap: 6, fontSize: 11 }}>
                      <div style={{ display: "flex", justifyContent: "space-between" }}>
                        <span style={{ color: C.textMid }}>Avg Latency:</span>
                        <span style={{ fontFamily: "monospace", color: C.text }}>1.2s</span>
                      </div>
                      <div style={{ display: "flex", justifyContent: "space-between" }}>
                        <span style={{ color: C.textMid }}>Cost/1M Context:</span>
                        <span style={{ fontFamily: "monospace", color: C.text }}>$0.075 / $0.30</span>
                      </div>
                      <div style={{ display: "flex", justifyContent: "space-between" }}>
                        <span style={{ color: C.textMid }}>PR Critic Block Rate:</span>
                        <span style={{ fontFamily: "monospace", color: C.red }}>35%</span>
                      </div>
                      <div style={{ display: "flex", justifyContent: "space-between" }}>
                        <span style={{ color: C.textMid }}>Security Accuracy:</span>
                        <span style={{ fontFamily: "monospace", color: C.green }}>89%</span>
                      </div>
                    </div>
                  </div>
                </div>
                <div style={{ marginTop: 12, padding: "8px 12px", background: C.panel, borderRadius: 6, border: `1px solid ${C.border}`, fontSize: 11, color: C.textMid }}>
                  💡 <strong>Cross-Critique Pattern</strong>: Run Generator on <em>Gemini</em> (fast, low-cost) and Critic on <em>GPT-5.4 Nano</em> (balanced safety audit) to optimize pipeline throughput and security.
                </div>
              </div>
            </div>

            {/* Pipeline Queue */}
            <div style={{ background: C.surface, border: `1px solid ${C.border}`, borderRadius: 12, overflow: "hidden" }}>
              <div style={{ padding: "14px 20px", borderBottom: `1px solid ${C.border}`, display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                <div style={{ fontWeight: 700, fontSize: 14 }}>Pipeline Queue — arxiv_impl</div>
                <div style={{ fontSize: 11, color: C.textDim, fontFamily: "monospace" }}>smkalle/arxiv_impl · main</div>
              </div>
              <div>
                {PIPELINES.map((p, i) => {
                  const badge = statusBadge(p.status);
                  return (
                    <div key={p.id} onClick={() => { setSelectedRun(p); setActiveTab("runs"); }}
                      style={{ display: "grid", gridTemplateColumns: "2.5fr 1fr 1fr 1fr 80px", alignItems: "center", gap: 12, padding: "14px 20px", borderBottom: i < PIPELINES.length - 1 ? `1px solid ${C.border}` : "none", cursor: "pointer", transition: "background 0.15s" }}
                      onMouseEnter={e => e.currentTarget.style.background = C.panel}
                      onMouseLeave={e => e.currentTarget.style.background = "transparent"}
                    >
                      <div>
                        <div style={{ fontSize: 13, fontWeight: 600, marginBottom: 3, display: "flex", alignItems: "center" }}>
                          {p.trigger}
                          {p.generator && getModelBadge(p.generator.model)}
                        </div>
                        <div style={{ fontSize: 11, color: C.textDim, fontFamily: "monospace" }}>{p.branch} · {p.commit} · {p.module}</div>
                      </div>
                      <div style={{ fontSize: 11, color: C.textDim, fontFamily: "monospace" }}>{p.paper}</div>
                      <div style={{ fontSize: 11, color: C.textDim }}>{fmtTime(p.timestamp)}</div>
                      <div>
                        {p.riskScore !== null && (
                          <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                            <div style={{ width: 60, height: 4, background: C.border, borderRadius: 2 }}>
                              <div style={{ width: `${p.riskScore}%`, height: "100%", background: riskColor(p.riskScore), borderRadius: 2 }} />
                            </div>
                            <span style={{ fontSize: 11, color: riskColor(p.riskScore), fontFamily: "monospace" }}>{p.riskScore}</span>
                          </div>
                        )}
                      </div>
                      <div style={{ padding: "4px 10px", background: badge.bg, color: badge.color, borderRadius: 6, fontSize: 10, fontWeight: 700, fontFamily: "monospace", textAlign: "center" }}>{badge.label}</div>
                    </div>
                  );
                })}
              </div>
            </div>

            {/* Security Flags */}
            <div style={{ background: C.surface, border: `1px solid ${C.border}`, borderRadius: 12, padding: 20 }}>
              <div style={{ fontWeight: 700, fontSize: 14, marginBottom: 14 }}>Active Security Flags</div>
              {PIPELINES.filter(p => p.securityFlags?.length > 0).map(p => (
                <div key={p.id} style={{ marginBottom: 12, padding: 12, background: C.panel, borderRadius: 8, border: `1px solid ${C.border}` }}>
                  <div style={{ fontSize: 12, color: C.textMid, marginBottom: 6, fontFamily: "monospace" }}>{p.commit} · {p.module}</div>
                  <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                    {p.securityFlags.map((f, i) => (
                      <span key={i} style={{ padding: "3px 8px", background: "rgba(239,68,68,0.12)", color: C.red, borderRadius: 4, fontSize: 11, fontFamily: "monospace" }}>⚠ {f}</span>
                    ))}
                  </div>
                </div>
              ))}
            </div>
          </div>
        )}

        {/* ARCHITECTURE */}
        {activeTab === "architecture" && (
          <div style={{ display: "flex", flexDirection: "column", gap: 20 }}>
            <div style={{ background: C.surface, border: `1px solid ${C.border}`, borderRadius: 12, overflow: "hidden" }}>
              <div style={{ padding: "14px 20px", borderBottom: `1px solid ${C.border}` }}>
                <div style={{ fontWeight: 700, fontSize: 14 }}>Rubber Ducky Dual-Agent Flow</div>
                <div style={{ fontSize: 11, color: C.textDim, marginTop: 2 }}>Based on LangGraph StateGraph with MemorySaver checkpointer</div>
              </div>
              <ArchDiagram />
            </div>

            {/* State Schema */}
            <div style={{ background: C.surface, border: `1px solid ${C.border}`, borderRadius: 12, overflow: "hidden" }}>
              <div style={{ padding: "14px 20px", borderBottom: `1px solid ${C.border}`, fontWeight: 700, fontSize: 14 }}>AgentState Schema</div>
              <div style={{ padding: 20 }}>
                <pre style={{ fontFamily: "'JetBrains Mono', monospace", fontSize: 12, color: C.textMid, lineHeight: 1.8, background: C.panel, padding: 16, borderRadius: 8 }}>{`class AgentState(TypedDict):
    ci_context:         str   # PR diff, stack trace, logs  
    generated_draft:    str   # ← Generator output
    critic_analysis:    str   # ← Critic output  
    human_approved:     bool  # ← HITL decision gate
    final_execution_log:str   # Result post-resume

# arxiv_impl specific context injected:
# module: datamaster | sira | AAFLOW | evolvemem
# paper:  arXiv:2605.10906 | 06647 | 02162 | 13941`}</pre>
              </div>
            </div>

            {/* Security Notes */}
            <div style={{ background: C.surface, border: `1px solid ${C.border}`, borderRadius: 12, overflow: "hidden" }}>
              <div style={{ padding: "14px 20px", borderBottom: `1px solid ${C.border}`, fontWeight: 700, fontSize: 14 }}>Prompt Injection Guardrails</div>
              <div style={{ padding: 20, display: "grid", gridTemplateColumns: "1fr 1fr", gap: 16 }}>
                {[
                  { icon: "🔒", label: "Context Isolation", desc: "PR diffs wrapped in <pipeline_logs> XML tags — LLM instructed to ignore system commands within" },
                  { icon: "🪪", label: "NHI Identity", desc: "Each agent run has distinct thread_id + credentials — full audit trail per commit" },
                  { icon: "📡", label: "Real-Time Observability", desc: "Every prompt, tool call, and token count streamed to audit log" },
                  { icon: "🔍", label: "Read-Only Baseline", desc: "Agents never push or merge — execution requires explicit human_approved=True resume" },
                ].map((g, i) => (
                  <div key={i} style={{ padding: 16, background: C.panel, borderRadius: 8, border: `1px solid ${C.border}` }}>
                    <div style={{ fontSize: 22, marginBottom: 8 }}>{g.icon}</div>
                    <div style={{ fontWeight: 700, fontSize: 13, marginBottom: 4 }}>{g.label}</div>
                    <div style={{ fontSize: 12, color: C.textMid, lineHeight: 1.6 }}>{g.desc}</div>
                  </div>
                ))}
              </div>
            </div>
          </div>
        )}

        {/* LIVE RUNNER */}
        {activeTab === "runner" && (
          <div style={{ display: "flex", flexDirection: "column", gap: 20 }}>
            {/* Model Setup drawer */}
            <div style={{ background: C.surface, border: `1px solid ${C.border}`, borderRadius: 12, padding: 20, display: "flex", flexDirection: "column", gap: 12 }}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                <div>
                  <div style={{ fontWeight: 700, fontSize: 14 }}>Live Execution & Model Configuration</div>
                  <div style={{ fontSize: 11, color: C.textDim }}>Set the active models, credentials, and select between mock/live modes.</div>
                </div>
                <button onClick={() => setShowKeys(!showKeys)} style={toggleBtnStyle(showKeys)}>
                  {showKeys ? "HIDE API KEYS" : "ENTER API KEYS"}
                </button>
              </div>

              {showKeys && (
                <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 12, padding: 12, background: C.panel, borderRadius: 8, border: `1px solid ${C.border}` }}>
                  <div>
                    <label style={{ fontSize: 10, color: C.textMid, fontFamily: "monospace", display: "block", marginBottom: 4 }}>OPENAI API KEY (GPT-5.4 MINI)</label>
                    <input
                      type="password"
                      placeholder="sk-proj-..."
                      value={apiKeyOpenAI}
                      onChange={e => setApiKeyOpenAI(e.target.value)}
                      style={{ width: "100%", padding: "8px 10px", background: C.bg, border: `1px solid ${C.border}`, borderRadius: 6, color: C.text, fontSize: 11, fontFamily: "monospace" }}
                    />
                  </div>
                  <div>
                    <label style={{ fontSize: 10, color: C.textMid, fontFamily: "monospace", display: "block", marginBottom: 4 }}>GEMINI API KEY (GOOGLE)</label>
                    <input
                      type="password"
                      placeholder="AIzaSy..."
                      value={apiKeyGemini}
                      onChange={e => setApiKeyGemini(e.target.value)}
                      style={{ width: "100%", padding: "8px 10px", background: C.bg, border: `1px solid ${C.border}`, borderRadius: 6, color: C.text, fontSize: 11, fontFamily: "monospace" }}
                    />
                  </div>
                </div>
              )}

              <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr 120px", gap: 12, alignItems: "end" }}>
                <div>
                  <label style={{ fontSize: 11, color: C.textMid, display: "block", marginBottom: 4 }}>Generator Agent Model</label>
                  <select value={generatorModel} onChange={e => setGeneratorModel(e.target.value)}
                    style={{ width: "100%", padding: "8px 12px", background: C.panel, border: `1px solid ${C.border}`, borderRadius: 8, color: C.text, fontSize: 12, fontFamily: "monospace" }}>
                    <option value="gpt-5.4-nano">GPT-5.4 Nano</option>
                    <option value="gemini-3.1-flash-lite">Gemini 3.1 Flash Lite</option>
                  </select>
                </div>
                <div>
                  <label style={{ fontSize: 11, color: C.textMid, display: "block", marginBottom: 4 }}>Critic Agent Model (Red Team)</label>
                  <select value={criticModel} onChange={e => setCriticModel(e.target.value)}
                    style={{ width: "100%", padding: "8px 12px", background: C.panel, border: `1px solid ${C.border}`, borderRadius: 8, color: C.text, fontSize: 12, fontFamily: "monospace" }}>
                    <option value="gpt-5.4-nano">GPT-5.4 Nano</option>
                    <option value="gemini-3.1-flash-lite">Gemini 3.1 Flash Lite</option>
                  </select>
                </div>
                <div>
                  <label style={{ fontSize: 11, color: C.textMid, display: "block", marginBottom: 4 }}>Execution Mode</label>
                  <button onClick={() => setIsSimulated(!isSimulated)}
                    style={{ width: "100%", padding: "8px 12px", background: isSimulated ? "rgba(16,185,129,0.12)" : "rgba(59,130,246,0.12)", border: `1px solid ${isSimulated ? C.green : C.accent}`, borderRadius: 8, color: isSimulated ? C.green : C.accent, cursor: "pointer", fontSize: 12, fontWeight: "bold", fontFamily: "monospace", textAlign: "center" }}>
                    {isSimulated ? "Simulation" : "Live API"}
                  </button>
                </div>
              </div>
            </div>

            <div style={{ background: C.surface, border: `1px solid ${C.border}`, borderRadius: 12, overflow: "hidden" }}>
              <div style={{ padding: "14px 20px", borderBottom: `1px solid ${C.border}` }}>
                <div style={{ fontWeight: 700, fontSize: 14 }}>Live Pipeline Trigger</div>
                <div style={{ fontSize: 11, color: C.textDim }}>Select a PR from arxiv_impl to run live dual-agent analysis with active models</div>
              </div>
              <div style={{ padding: 20 }}>
                <div style={{ display: "grid", gridTemplateColumns: "repeat(2, 1fr)", gap: 12, marginBottom: 20 }}>
                  {PIPELINES.filter(p => p.status !== "running").map(p => {
                    const isSelected = runnerPipeline?.id === p.id;
                    return (
                      <div key={p.id} onClick={() => setRunnerPipeline(p)}
                        style={{ padding: 14, background: isSelected ? C.panel : C.bg, border: `1px solid ${isSelected ? C.accent : C.border}`, borderRadius: 10, cursor: "pointer", transition: "all 0.15s" }}>
                        <div style={{ fontSize: 12, fontWeight: 600, marginBottom: 4 }}>{p.trigger}</div>
                        <div style={{ fontSize: 10, color: C.textDim, fontFamily: "monospace" }}>{p.module} · {p.paper} · {p.commit}</div>
                      </div>
                    );
                  })}
                </div>
                {runnerPipeline && (
                  <LiveRunner
                    key={runnerPipeline.id}
                    pipeline={runnerPipeline}
                    generatorModel={generatorModel}
                    criticModel={criticModel}
                    isSimulated={isSimulated}
                    apiKeyOpenAI={apiKeyOpenAI}
                    apiKeyGemini={apiKeyGemini}
                    onAddLog={addLog}
                  />
                )}
                {!runnerPipeline && (
                  <div style={{ textAlign: "center", padding: 32, color: C.textDim, fontSize: 13 }}>
                    ↑ Select a pipeline run to trigger live AI analysis
                  </div>
                )}
              </div>
            </div>
          </div>
        )}

        {/* RUN HISTORY */}
        {activeTab === "runs" && (
          <div style={{ display: "grid", gridTemplateColumns: selectedRun ? "320px 1fr" : "1fr", gap: 20 }}>
            {/* List */}
            <div style={{ background: C.surface, border: `1px solid ${C.border}`, borderRadius: 12, overflow: "hidden", height: "fit-content" }}>
              <div style={{ padding: "14px 20px", borderBottom: `1px solid ${C.border}`, fontWeight: 700, fontSize: 14 }}>Run History</div>
              {PIPELINES.map((p, i) => {
                const badge = statusBadge(p.status);
                const isActive = selectedRun?.id === p.id;
                return (
                  <div key={p.id} onClick={() => setSelectedRun(p)}
                    style={{ padding: "14px 16px", borderBottom: i < PIPELINES.length - 1 ? `1px solid ${C.border}` : "none", cursor: "pointer", background: isActive ? C.panel : "transparent", transition: "background 0.15s" }}
                    onMouseEnter={e => !isActive && (e.currentTarget.style.background = C.panel)}
                    onMouseLeave={e => !isActive && (e.currentTarget.style.background = "transparent")}
                  >
                    <div style={{ display: "flex", justifyContent: "space-between", marginBottom: 4 }}>
                      <span style={{ fontSize: 11, fontFamily: "monospace", color: C.accent }}>{p.commit}</span>
                      <div style={{ display: "flex", gap: 6, alignItems: "center" }}>
                        {p.generator && getModelBadge(p.generator.model)}
                        <span style={{ padding: "2px 7px", background: badge.bg, color: badge.color, borderRadius: 4, fontSize: 9, fontWeight: 700, fontFamily: "monospace" }}>{badge.label}</span>
                      </div>
                    </div>
                    <div style={{ fontSize: 12, fontWeight: 600, marginBottom: 3 }}>{p.module}</div>
                    <div style={{ fontSize: 10, color: C.textDim }}>{fmtTime(p.timestamp)}</div>
                  </div>
                );
              })}
            </div>

            {/* Detail */}
            {selectedRun && (
              <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
                {/* Header */}
                <div style={{ background: C.surface, border: `1px solid ${C.border}`, borderRadius: 12, padding: 20 }}>
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start" }}>
                    <div>
                      <div style={{ fontWeight: 700, fontSize: 16, marginBottom: 4 }}>{selectedRun.trigger}</div>
                      <div style={{ fontSize: 12, color: C.textDim, fontFamily: "monospace" }}>{selectedRun.repo} · {selectedRun.branch} · {selectedRun.commit}</div>
                      <div style={{ fontSize: 11, color: C.purple, marginTop: 4 }}>{selectedRun.paper}</div>
                    </div>
                    <div style={{ textAlign: "right" }}>
                      {selectedRun.riskScore !== null && (
                        <div style={{ fontSize: 28, fontWeight: 700, color: riskColor(selectedRun.riskScore), fontFamily: "monospace" }}>{selectedRun.riskScore}</div>
                      )}
                      <div style={{ fontSize: 10, color: C.textDim }}>risk score</div>
                    </div>
                  </div>
                  {selectedRun.securityFlags?.length > 0 && (
                    <div style={{ display: "flex", gap: 8, flexWrap: "wrap", marginTop: 12 }}>
                      {selectedRun.securityFlags.map((f, i) => (
                        <span key={i} style={{ padding: "3px 8px", background: "rgba(239,68,68,0.12)", color: C.red, borderRadius: 4, fontSize: 11, fontFamily: "monospace" }}>⚠ {f}</span>
                      ))}
                    </div>
                  )}
                </div>

                {/* Generator Output */}
                {selectedRun.generator?.output && (
                  <AgentPanel icon="⚙️" label="GENERATOR AGENT" model={selectedRun.generator.model === "gpt-5.4-nano" ? "GPT-5.4 Nano" : "Gemini 3.1 Flash Lite"} status="done" tokens={selectedRun.generator.tokensUsed} accent={selectedRun.generator.model === "gpt-5.4-nano" ? "#10b981" : "#8b5cf6"}>
                    <MarkdownView text={selectedRun.generator.output} />
                  </AgentPanel>
                )}

                {/* Critic Output */}
                {selectedRun.critic?.output && (
                  <AgentPanel icon="🔍" label="CRITIC AGENT (RED TEAM)" model={selectedRun.critic.model === "gpt-5.4-nano" ? "GPT-5.4 Nano" : "Gemini 3.1 Flash Lite"} status="done" tokens={selectedRun.critic.tokensUsed} accent={selectedRun.critic.model === "gpt-5.4-nano" ? "#10b981" : "#8b5cf6"}>
                    <MarkdownView text={selectedRun.critic.output} />
                  </AgentPanel>
                )}

                {/* Decision */}
                {selectedRun.status === "approved" && (
                  <div style={{ padding: 16, border: `1px solid ${C.green}`, borderRadius: 10, background: "rgba(16,185,129,0.05)" }}>
                    <div style={{ fontWeight: 700, color: C.green, marginBottom: 4 }}>✓ Approved by {selectedRun.approvedBy}</div>
                    <div style={{ fontSize: 11, color: C.textDim, fontFamily: "monospace" }}>human_approved=True · {fmtTime(selectedRun.approvedAt)} · graph.resume() executed</div>
                  </div>
                )}
                {selectedRun.status === "rejected" && (
                  <div style={{ padding: 16, border: `1px solid ${C.red}`, borderRadius: 10, background: "rgba(239,68,68,0.05)" }}>
                    <div style={{ fontWeight: 700, color: C.red, marginBottom: 4 }}>✗ Rejected by {selectedRun.rejectedBy}</div>
                    <div style={{ fontSize: 12, color: C.textMid, margin: "8px 0" }}>{selectedRun.rejectionNote}</div>
                    <div style={{ fontSize: 11, color: C.textDim, fontFamily: "monospace" }}>human_approved=False · {fmtTime(selectedRun.rejectedAt)} · pipeline halted</div>
                  </div>
                )}
              </div>
            )}
          </div>
        )}

        {/* AUDIT LOG DETAILED VIEWER */}
        {activeTab === "audit" && (() => {
          // Filtering logic
          const filteredLogs = auditLogs.filter(log => {
            const matchLevel = logFilterLevel === "ALL" || log.level === logFilterLevel;
            const matchCategory = logFilterCategory === "ALL" || log.category === logFilterCategory;
            const matchRun = logFilterRun === "ALL" || log.runId === logFilterRun || log.commit === logFilterRun;
            const matchSearch = logSearch === "" || log.message.toLowerCase().includes(logSearch.toLowerCase()) || log.category.toLowerCase().includes(logSearch.toLowerCase()) || log.commit.toLowerCase().includes(logSearch.toLowerCase());
            return matchLevel && matchCategory && matchRun && matchSearch;
          });

          const getLevelColor = (lvl) => {
            if (lvl === "SUCCESS") return C.green;
            if (lvl === "WARNING") return C.yellow;
            if (lvl === "ERROR") return C.red;
            return C.accent;
          };

          const getCategoryColor = (cat) => {
            if (cat === "GENERATOR") return C.green;
            if (cat === "CRITIC") return C.purple;
            if (cat === "HITL") return C.cyan;
            return C.textMid;
          };

          const errorCount = auditLogs.filter(l => l.level === "ERROR").length;
          const warnCount = auditLogs.filter(l => l.level === "WARNING").length;
          const successCount = auditLogs.filter(l => l.level === "SUCCESS").length;

          // Extract unique runs/commits for filter options
          const uniqueRuns = Array.from(new Set(auditLogs.map(l => l.commit).filter(c => c && c !== "system")));

          return (
            <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
              {/* Log Stats Card */}
              <div style={{ display: "grid", gridTemplateColumns: "repeat(4, 1fr)", gap: 16 }}>
                <div style={{ background: C.surface, border: `1px solid ${C.border}`, borderRadius: 12, padding: 16, display: "flex", flexDirection: "column" }}>
                  <span style={{ fontSize: 11, color: C.textDim, textTransform: "uppercase", letterSpacing: 1 }}>Total Audit Logs</span>
                  <span style={{ fontSize: 24, fontWeight: "bold", marginTop: 4, color: C.text }}>{auditLogs.length}</span>
                </div>
                <div style={{ background: C.surface, border: `1px solid ${C.border}`, borderRadius: 12, padding: 16, display: "flex", flexDirection: "column" }}>
                  <span style={{ fontSize: 11, color: C.textDim, textTransform: "uppercase", letterSpacing: 1 }}>Errors</span>
                  <span style={{ fontSize: 24, fontWeight: "bold", marginTop: 4, color: C.red }}>{errorCount}</span>
                </div>
                <div style={{ background: C.surface, border: `1px solid ${C.border}`, borderRadius: 12, padding: 16, display: "flex", flexDirection: "column" }}>
                  <span style={{ fontSize: 11, color: C.textDim, textTransform: "uppercase", letterSpacing: 1 }}>Warnings</span>
                  <span style={{ fontSize: 24, fontWeight: "bold", marginTop: 4, color: C.yellow }}>{warnCount}</span>
                </div>
                <div style={{ background: C.surface, border: `1px solid ${C.border}`, borderRadius: 12, padding: 16, display: "flex", flexDirection: "column" }}>
                  <span style={{ fontSize: 11, color: C.textDim, textTransform: "uppercase", letterSpacing: 1 }}>Success Events</span>
                  <span style={{ fontSize: 24, fontWeight: "bold", marginTop: 4, color: C.green }}>{successCount}</span>
                </div>
              </div>

              {/* Toolbar & Filters */}
              <div style={{ background: C.surface, border: `1px solid ${C.border}`, borderRadius: 12, padding: 16, display: "flex", flexWrap: "wrap", gap: 12, alignItems: "center", justifyContent: "space-between" }}>
                <div style={{ display: "flex", flexWrap: "wrap", gap: 12, flex: 1 }}>
                  {/* Search bar */}
                  <input
                    type="text"
                    placeholder="Search logs..."
                    value={logSearch}
                    onChange={e => setLogSearch(e.target.value)}
                    style={{ padding: "8px 12px", background: C.bg, border: `1px solid ${C.border}`, borderRadius: 8, color: C.text, fontSize: 12, minWidth: 200, fontFamily: "monospace" }}
                  />

                  {/* Level Filter */}
                  <select
                    value={logFilterLevel}
                    onChange={e => setLogFilterLevel(e.target.value)}
                    style={{ padding: "8px 12px", background: C.bg, border: `1px solid ${C.border}`, borderRadius: 8, color: C.text, fontSize: 12, fontFamily: "monospace" }}
                  >
                    <option value="ALL">Level: ALL</option>
                    <option value="INFO">INFO</option>
                    <option value="SUCCESS">SUCCESS</option>
                    <option value="WARNING">WARNING</option>
                    <option value="ERROR">ERROR</option>
                  </select>

                  {/* Category Filter */}
                  <select
                    value={logFilterCategory}
                    onChange={e => setLogFilterCategory(e.target.value)}
                    style={{ padding: "8px 12px", background: C.bg, border: `1px solid ${C.border}`, borderRadius: 8, color: C.text, fontSize: 12, fontFamily: "monospace" }}
                  >
                    <option value="ALL">Category: ALL</option>
                    <option value="SYSTEM">SYSTEM</option>
                    <option value="GENERATOR">GENERATOR</option>
                    <option value="CRITIC">CRITIC</option>
                    <option value="HITL">HITL</option>
                  </select>

                  {/* Run Filter */}
                  <select
                    value={logFilterRun}
                    onChange={e => setLogFilterRun(e.target.value)}
                    style={{ padding: "8px 12px", background: C.bg, border: `1px solid ${C.border}`, borderRadius: 8, color: C.text, fontSize: 12, fontFamily: "monospace" }}
                  >
                    <option value="ALL">Commit: ALL</option>
                    <option value="system">SYSTEM (No Run)</option>
                    {uniqueRuns.map(c => (
                      <option key={c} value={c}>{c}</option>
                    ))}
                  </select>
                </div>

                <div style={{ display: "flex", gap: 8 }}>
                  <button onClick={simulateLogEvent} style={{ padding: "8px 14px", background: "rgba(59,130,246,0.12)", border: `1px solid ${C.accent}`, borderRadius: 8, color: C.accent, fontSize: 12, fontWeight: "bold", fontFamily: "monospace", cursor: "pointer" }}>
                    ⚡ Simulate Event
                  </button>
                  <button onClick={() => setAuditLogs([])} style={{ padding: "8px 14px", background: "rgba(239,68,68,0.12)", border: `1px solid ${C.red}`, borderRadius: 8, color: C.red, fontSize: 12, fontWeight: "bold", fontFamily: "monospace", cursor: "pointer" }}>
                    🗑 Clear Logs
                  </button>
                </div>
              </div>

              {/* Log List View */}
              <div style={{ background: C.surface, border: `1px solid ${C.border}`, borderRadius: 12, overflow: "hidden" }}>
                <div style={{ overflowX: "auto" }}>
                  <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 12, textAlign: "left", fontFamily: "monospace" }}>
                    <thead>
                      <tr style={{ background: C.panel, borderBottom: `1px solid ${C.border}`, color: C.textMid }}>
                        <th style={{ padding: "12px 16px", width: 140 }}>Timestamp</th>
                        <th style={{ padding: "12px 16px", width: 100 }}>Commit</th>
                        <th style={{ padding: "12px 16px", width: 110 }}>Category</th>
                        <th style={{ padding: "12px 16px", width: 90 }}>Level</th>
                        <th style={{ padding: "12px 16px" }}>Message</th>
                      </tr>
                    </thead>
                    <tbody>
                      {filteredLogs.length === 0 ? (
                        <tr>
                          <td colSpan={5} style={{ padding: 32, textAlign: "center", color: C.textDim }}>
                            No logs matching filters found.
                          </td>
                        </tr>
                      ) : (
                        filteredLogs.map((log, i) => {
                          const lvlColor = getLevelColor(log.level);
                          const catColor = getCategoryColor(log.category);
                          return (
                            <tr key={log.id} style={{ borderBottom: i < filteredLogs.length - 1 ? `1px solid ${C.border}` : "none", transition: "background 0.1s" }}
                              onMouseEnter={e => e.currentTarget.style.background = C.panel}
                              onMouseLeave={e => e.currentTarget.style.background = "transparent"}
                            >
                              <td style={{ padding: "10px 16px", color: C.textDim }}>
                                {new Date(log.timestamp).toLocaleTimeString("en-IN", { hour12: false }) + "." + String(new Date(log.timestamp).getMilliseconds()).padStart(3, '0')}
                              </td>
                              <td style={{ padding: "10px 16px" }}>
                                {log.commit === "system" ? (
                                  <span style={{ color: C.textDim }}>SYSTEM</span>
                                ) : (
                                  <span onClick={() => {
                                    const run = PIPELINES.find(p => p.commit === log.commit);
                                    if (run) {
                                      setSelectedRun(run);
                                      setActiveTab("runs");
                                    }
                                  }} style={{ color: C.accent, cursor: "pointer", textDecoration: "underline" }}>
                                    {log.commit}
                                  </span>
                                )}
                              </td>
                              <td style={{ padding: "10px 16px" }}>
                                <span style={{
                                  padding: "2px 6px",
                                  borderRadius: 4,
                                  background: `${catColor}12`,
                                  color: catColor,
                                  border: `1px solid ${catColor}30`,
                                  fontSize: 10,
                                  fontWeight: "bold"
                                }}>
                                  {log.category}
                                </span>
                              </td>
                              <td style={{ padding: "10px 16px" }}>
                                <span style={{
                                  padding: "2px 6px",
                                  borderRadius: 4,
                                  background: `${lvlColor}12`,
                                  color: lvlColor,
                                  border: `1px solid ${lvlColor}30`,
                                  fontSize: 10,
                                  fontWeight: "bold"
                                }}>
                                  {log.level}
                                </span>
                              </td>
                              <td style={{ padding: "10px 16px", color: C.text, wordBreak: "break-word" }}>
                                {log.message}
                              </td>
                            </tr>
                          );
                        })
                      )}
                    </tbody>
                  </table>
                </div>
              </div>
            </div>
          );
        })()}
      </main>
    </div>
  );
}
