#!/usr/bin/env python3
"""
patch-mobile-sidebar.py — Make the sidebar accessible on mobile.

Adds a hamburger (☰) button to the topbar that slides the sidebar
in as an overlay drawer on screens under 700px. Desktop unchanged.

Run from the app directory:
    cd ~/workspace/ai_projects/gemma4-e2b-v1.0/gemma4-e2b-app
    python3 patch-mobile-sidebar.py
Then restart server.py and HARD-refresh the browser.
"""

import sys
from pathlib import Path

UI = Path("ui.html")
if not UI.exists():
    sys.exit("Run this from the gemma4-e2b-app directory (ui.html must be here)")

ui = UI.read_text()
changed = 0

# ── 1. CSS: drawer behavior on mobile ─────────────────────────
OLD_CSS = '''@media(max-width: 700px) {
  #sidebar { display: none; }'''

NEW_CSS = '''/* Mobile drawer */
#menuBtn {
  display: none;
  width: 34px; height: 34px; border-radius: 8px;
  background: var(--surface); border: 1px solid var(--rim);
  color: var(--text); font-size: 17px; cursor: pointer;
  align-items: center; justify-content: center; flex-shrink: 0;
}
#sidebarOverlay {
  display: none; position: fixed; inset: 0;
  background: rgba(0,0,0,.55); z-index: 150;
}
#sidebarOverlay.visible { display: block; }

@media(max-width: 700px) {
  #menuBtn { display: flex; }
  #sidebar {
    position: fixed; top: 0; left: 0; bottom: 0;
    z-index: 160;
    transform: translateX(-105%);
    transition: transform .25s ease;
    box-shadow: 4px 0 24px rgba(0,0,0,.5);
  }
  #sidebar.open { transform: translateX(0); }'''

if "#menuBtn" in ui:
    print("[skip] drawer CSS already present")
elif OLD_CSS in ui:
    ui = ui.replace(OLD_CSS, NEW_CSS, 1)
    print("[ ok ] drawer CSS added")
    changed += 1
else:
    print("[warn] CSS target not found")

# ── 2. HTML: hamburger button in topbar ───────────────────────
OLD_BAR = '''<div id="topbar">
  <div class="logo">'''
NEW_BAR = '''<div id="topbar">
  <button id="menuBtn" onclick="toggleSidebar()" title="Menu">☰</button>
  <div class="logo">'''

if 'id="menuBtn"' in ui and "toggleSidebar()" in ui:
    print("[skip] hamburger button already present")
elif OLD_BAR in ui:
    ui = ui.replace(OLD_BAR, NEW_BAR, 1)
    print("[ ok ] hamburger button added")
    changed += 1
else:
    print("[warn] topbar target not found")

# ── 3. HTML: overlay element after topbar status panel ────────
OLD_OVERLAY_ANCHOR = '''<!-- MAIN APP -->
<div id="app">'''
NEW_OVERLAY = '''<div id="sidebarOverlay" onclick="closeSidebar()"></div>

<!-- MAIN APP -->
<div id="app">'''

if 'id="sidebarOverlay"' in ui:
    print("[skip] overlay element already present")
elif OLD_OVERLAY_ANCHOR in ui:
    ui = ui.replace(OLD_OVERLAY_ANCHOR, NEW_OVERLAY, 1)
    print("[ ok ] overlay element added")
    changed += 1
else:
    print("[warn] overlay anchor not found")

# ── 4. JS: toggle functions + auto-close on chat switch ───────
OLD_JS_ANCHOR = '''function toggleStatusPanel() {'''
NEW_JS = '''function toggleSidebar() {
  const sb = document.getElementById('sidebar');
  const ov = document.getElementById('sidebarOverlay');
  const open = sb.classList.toggle('open');
  ov.classList.toggle('visible', open);
}
function closeSidebar() {
  document.getElementById('sidebar').classList.remove('open');
  document.getElementById('sidebarOverlay').classList.remove('visible');
}

function toggleStatusPanel() {'''

if "function toggleSidebar()" in ui:
    print("[skip] toggle JS already present")
elif OLD_JS_ANCHOR in ui:
    ui = ui.replace(OLD_JS_ANCHOR, NEW_JS, 1)
    print("[ ok ] toggle JS added")
    changed += 1
else:
    print("[warn] JS anchor not found")

# ── 5. JS: close drawer when a chat is selected / created ─────
OLD_SWITCH = '''function switchChat(id) {
  activeChatId = id;'''
NEW_SWITCH = '''function switchChat(id) {
  closeSidebar();
  activeChatId = id;'''

if "closeSidebar();\n  activeChatId" in ui:
    print("[skip] switchChat auto-close already present")
elif OLD_SWITCH in ui:
    ui = ui.replace(OLD_SWITCH, NEW_SWITCH, 1)
    print("[ ok ] switchChat auto-close added")
    changed += 1
else:
    print("[warn] switchChat target not found")

OLD_NEW = '''function newChat() {
  const id = 'chat_' + Date.now();'''
NEW_NEW = '''function newChat() {
  closeSidebar();
  const id = 'chat_' + Date.now();'''

if "closeSidebar();\n  const id = 'chat_'" in ui:
    print("[skip] newChat auto-close already present")
elif OLD_NEW in ui:
    ui = ui.replace(OLD_NEW, NEW_NEW, 1)
    print("[ ok ] newChat auto-close added")
    changed += 1
else:
    print("[warn] newChat target not found")

UI.write_text(ui)
print()
print(f"Applied {changed} change(s).")
print("Restart server.py and hard-refresh the browser (or open a private tab).")
