#!/usr/bin/env python3
"""
patch-ui-stats.py — Apply two fixes to the Gemma 4 E2B app:

  1. Show the Thinking toggle on mobile (was hidden by CSS breakpoint)
  2. Display response stats under each reply: time taken, tokens, tok/s
     (real timings forwarded from llama-server, client-side fallback)

Run from the app directory:
    cd ~/workspace/ai_projects/gemma4-e2b-v1.0/gemma4-e2b-app   # or ~/gemma4-e2b-app
    python3 patch-ui-stats.py
"""

import sys, re
from pathlib import Path

APP = Path(".")
UI = APP / "ui.html"
SRV = APP / "server.py"

if not UI.exists() or not SRV.exists():
    sys.exit("Run this from the gemma4-e2b-app directory (ui.html + server.py must be here)")

# ════════════════════════════════════════════════════════════════
# PATCH 1 — server.py: forward llama-server timings in SSE stream
# ════════════════════════════════════════════════════════════════
srv = SRV.read_text()

OLD_SRV = '''                    try:
                        obj = json.loads(data)
                        delta = obj["choices"][0]["delta"].get("content", "")
                        if delta:
                            yield f"data: {json.dumps({'content': delta})}\\n\\n"
                    except Exception:
                        pass'''

NEW_SRV = '''                    try:
                        obj = json.loads(data)
                        delta = obj["choices"][0]["delta"].get("content", "")
                        if delta:
                            yield f"data: {json.dumps({'content': delta})}\\n\\n"
                        # Forward timings from llama-server's final chunk
                        if obj.get("timings"):
                            yield f"data: {json.dumps({'timings': obj['timings']})}\\n\\n"
                    except Exception:
                        pass'''

if "obj.get(\"timings\")" in srv:
    print("[skip] server.py already patched")
elif OLD_SRV in srv:
    srv = srv.replace(OLD_SRV, NEW_SRV, 1)
    SRV.write_text(srv)
    print("[ ok ] server.py: timings forwarding added")
else:
    print("[warn] server.py: target block not found — manual check needed")

# ════════════════════════════════════════════════════════════════
# PATCH 2 — ui.html: show toggle on mobile
# ════════════════════════════════════════════════════════════════
ui = UI.read_text()

OLD_CSS = '''@media(max-width: 700px) {
  #sidebar { display: none; }
  .ctrl-group { display: none; }
}'''

NEW_CSS = '''@media(max-width: 700px) {
  #sidebar { display: none; }
  /* Keep thinking toggle visible on mobile; just tighten it */
  .ctrl-group { padding: 0 6px; }
  .ctrl-label { display: none; }     /* hide "Thinking" text, keep switch */
  .logo span, .model-tag { display: none; }  /* reclaim topbar space */
}
/* msg stats line */
.msg-stats {
  margin-top: 8px; padding-top: 6px;
  border-top: 1px solid var(--rim);
  font-family: var(--mono); font-size: 10px;
  color: var(--muted); display: flex; gap: 12px; flex-wrap: wrap;
}
.msg-stats span b { color: var(--accentHi); font-weight: 600; }'''

if ".msg-stats" in ui:
    print("[skip] ui.html CSS already patched")
elif OLD_CSS in ui:
    ui = ui.replace(OLD_CSS, NEW_CSS, 1)
    print("[ ok ] ui.html: mobile toggle CSS fixed + stats styles added")
else:
    print("[warn] ui.html: CSS block not found — manual check needed")

# Add a tooltip emoji to the toggle so it's identifiable without label
OLD_TOGGLE = '''  <div class="ctrl-group">
    <span class="ctrl-label">Thinking</span>'''
NEW_TOGGLE = '''  <div class="ctrl-group" title="Thinking mode (chain-of-thought)">
    <span style="font-size:14px;">🧠</span>
    <span class="ctrl-label">Thinking</span>'''

if 'title="Thinking mode' in ui:
    print("[skip] ui.html toggle icon already present")
elif OLD_TOGGLE in ui:
    ui = ui.replace(OLD_TOGGLE, NEW_TOGGLE, 1)
    print("[ ok ] ui.html: brain icon added to toggle")
else:
    print("[warn] ui.html: toggle block not found")

# ════════════════════════════════════════════════════════════════
# PATCH 3 — ui.html JS: capture timings + render stats line
# ════════════════════════════════════════════════════════════════

# 3a. Track timing state in sendMessage
OLD_JS1 = '''  let fullText = '';

  try {'''
NEW_JS1 = '''  let fullText = '';
  let llamaTimings = null;
  const t0 = performance.now();
  let tokenCount = 0;

  try {'''

if "llamaTimings" in ui:
    print("[skip] ui.html JS timing vars already present")
elif OLD_JS1 in ui:
    ui = ui.replace(OLD_JS1, NEW_JS1, 1)
    print("[ ok ] ui.html: timing vars added")
else:
    print("[warn] ui.html: JS block 1 not found")

# 3b. Capture timings + count tokens in the stream loop
OLD_JS2 = '''        try {
          const obj = JSON.parse(data);
          fullText += obj.content || '';
          cursor.remove();'''
NEW_JS2 = '''        try {
          const obj = JSON.parse(data);
          if (obj.timings) { llamaTimings = obj.timings; continue; }
          if (obj.content) tokenCount++;
          fullText += obj.content || '';
          cursor.remove();'''

if "obj.timings" in ui:
    print("[skip] ui.html JS stream capture already patched")
elif OLD_JS2 in ui:
    ui = ui.replace(OLD_JS2, NEW_JS2, 1)
    print("[ ok ] ui.html: stream timing capture added")
else:
    print("[warn] ui.html: JS block 2 not found")

# 3c. Render stats line after generation completes
OLD_JS3 = '''    // Save assistant message
    if (fullText) {
      chat.messages.push({ role: 'assistant', content: fullText });'''
NEW_JS3 = '''    // Render stats line (time taken, tokens, tok/s)
    if (fullText) {
      const elapsedS = (performance.now() - t0) / 1000;
      const stats = document.createElement('div');
      stats.className = 'msg-stats';
      if (llamaTimings) {
        const t = llamaTimings;
        const genS  = (t.predicted_ms / 1000).toFixed(1);
        const tps   = t.predicted_per_second.toFixed(1);
        const ppTps = t.prompt_per_second ? t.prompt_per_second.toFixed(1) : '—';
        stats.innerHTML =
          `<span>⏱ <b>${elapsedS.toFixed(1)}s</b> total</span>` +
          `<span>⚡ <b>${tps}</b> tok/s gen</span>` +
          `<span>📥 <b>${ppTps}</b> tok/s prompt</span>` +
          `<span>🔢 <b>${t.predicted_n}</b> tokens</span>`;
      } else {
        const tps = tokenCount > 0 ? (tokenCount / elapsedS).toFixed(1) : '—';
        stats.innerHTML =
          `<span>⏱ <b>${elapsedS.toFixed(1)}s</b></span>` +
          `<span>⚡ ~<b>${tps}</b> chunks/s</span>`;
      }
      bubble.appendChild(stats);
    }

    // Save assistant message
    if (fullText) {
      chat.messages.push({ role: 'assistant', content: fullText });'''

if "msg-stats'" in ui and "predicted_per_second" in ui:
    print("[skip] ui.html stats rendering already patched")
elif OLD_JS3 in ui:
    ui = ui.replace(OLD_JS3, NEW_JS3, 1)
    print("[ ok ] ui.html: stats line rendering added")
else:
    print("[warn] ui.html: JS block 3 not found")

UI.write_text(ui)

print()
print("Done. Restart the UI server:")
print("  LLAMA_SERVER_URL=http://127.0.0.1:8081 BACKEND=llama python3 server.py")
print("Then hard-refresh the browser (clear cache or Ctrl+Shift+R).")
