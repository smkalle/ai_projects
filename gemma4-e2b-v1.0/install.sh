#!/usr/bin/env bash
# ============================================================
#  Gemma 4 E2B QAT GGUF — Install Script
#  Works on: Linux, macOS, Android (Termux), WSL
# ============================================================
set -e

# ── Colors ───────────────────────────────────────────────────
RED='\033[0;31m'; GREEN='\033[0;32m'; YELLOW='\033[1;33m'
BLUE='\033[0;34m'; CYAN='\033[0;36m'; BOLD='\033[1m'; NC='\033[0m'

log()  { echo -e "${CYAN}[gemma4]${NC} $1"; }
ok()   { echo -e "${GREEN}[  ok  ]${NC} $1"; }
warn() { echo -e "${YELLOW}[ warn ]${NC} $1"; }
err()  { echo -e "${RED}[error ]${NC} $1"; exit 1; }
hdr()  { echo -e "\n${BOLD}${BLUE}$1${NC}"; echo "────────────────────────────────────────"; }

# ── Detect platform ─────────────────────────────────────────
detect_platform() {
    if [ -n "$TERMUX_VERSION" ] || [ -d "/data/data/com.termux" ]; then
        PLATFORM="termux"
        INSTALL_DIR="$HOME/gemma4-e2b-app"
    elif [ "$(uname)" = "Darwin" ]; then
        PLATFORM="macos"
        INSTALL_DIR="$HOME/gemma4-e2b-app"
    elif grep -qi microsoft /proc/version 2>/dev/null; then
        PLATFORM="wsl"
        INSTALL_DIR="$HOME/gemma4-e2b-app"
    elif [ "$(uname)" = "Linux" ]; then
        PLATFORM="linux"
        INSTALL_DIR="$HOME/gemma4-e2b-app"
    else
        PLATFORM="unknown"
        INSTALL_DIR="$HOME/gemma4-e2b-app"
    fi
}

# Allow override via env
INSTALL_DIR="${GEMMA4_INSTALL_DIR:-}"
detect_platform
[ -n "$GEMMA4_INSTALL_DIR" ] && INSTALL_DIR="$GEMMA4_INSTALL_DIR"

hdr "Gemma 4 E2B QAT GGUF — Installer"
log "Platform : ${BOLD}$PLATFORM${NC}"
log "Install  : ${BOLD}$INSTALL_DIR${NC}"
echo ""

# ── Check Python ─────────────────────────────────────────────
hdr "1. Checking Python"
PYTHON=""
for cmd in python3 python python3.12 python3.11 python3.10; do
    if command -v "$cmd" &>/dev/null; then
        ver=$("$cmd" -c "import sys; print(sys.version_info.major,sys.version_info.minor)" 2>/dev/null || echo "0 0")
        major=$(echo $ver | cut -d' ' -f1)
        minor=$(echo $ver | cut -d' ' -f2)
        if [ "$major" -ge 3 ] && [ "$minor" -ge 9 ]; then
            PYTHON="$cmd"
            ok "Found $cmd ($("$cmd" --version 2>&1))"
            break
        fi
    fi
done
[ -z "$PYTHON" ] && err "Python 3.9+ not found. Install via: pkg install python (Termux) | brew install python | apt install python3"

# ── Check pip ────────────────────────────────────────────────
hdr "2. Checking pip"
PIP=""
for cmd in pip3 pip "$PYTHON -m pip"; do
    if $cmd --version &>/dev/null 2>&1; then
        PIP="$cmd"; ok "Found pip: $($cmd --version 2>&1 | head -1)"; break
    fi
done
[ -z "$PIP" ] && PIP="$PYTHON -m pip" && warn "Using: $PIP"

# ── Create install directory ──────────────────────────────────
hdr "3. Creating install directory"
mkdir -p "$INSTALL_DIR"
ok "Directory: $INSTALL_DIR"

# ── Copy files ───────────────────────────────────────────────
hdr "4. Installing files"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [ -d "$SCRIPT_DIR/gemma4-e2b-app" ]; then
    APP_SRC="$SCRIPT_DIR/gemma4-e2b-app"
else
    APP_SRC="$SCRIPT_DIR"
fi

FILES=(server.py ui.html test_server.py requirements.txt README.md gemma4-e2b-tutorial.html)
for f in "${FILES[@]}"; do
    src="$APP_SRC/$f"
    dst="$INSTALL_DIR/$f"
    if [ -f "$src" ]; then
        cp "$src" "$dst"
        ok "Copied: $f"
    else
        warn "Missing: $f (skipped)"
    fi
done

if [ -d "$APP_SRC/cli-tester" ]; then
    rm -rf "$INSTALL_DIR/cli-tester"
    cp -R "$APP_SRC/cli-tester" "$INSTALL_DIR/cli-tester"
    ok "Copied: cli-tester/"
fi

# ── Install Python dependencies ───────────────────────────────
hdr "5. Installing Python dependencies"

# Termux needs --break-system-packages
EXTRA_FLAGS=""
[ "$PLATFORM" = "termux" ] && EXTRA_FLAGS="--break-system-packages"

$PIP install -r "$INSTALL_DIR/requirements.txt" --quiet $EXTRA_FLAGS \
    || $PIP install fastapi uvicorn httpx python-multipart Pillow pytest pytest-asyncio --quiet $EXTRA_FLAGS \
    || warn "pip install failed — try manually: pip install -r $INSTALL_DIR/requirements.txt"
ok "Python deps installed"

# ── Write launch script ───────────────────────────────────────
hdr "6. Writing launch scripts"

cat > "$INSTALL_DIR/start.sh" << LAUNCHER
#!/usr/bin/env bash
# Gemma 4 E2B — Start UI Server
cd "\$(dirname "\$0")"

# Detect if llama-server or Ollama is already running
if curl -sf http://localhost:8081/health >/dev/null 2>&1; then
    echo "  llama-server detected on :8081"
    export BACKEND=llama
elif curl -sf http://localhost:11434/api/tags >/dev/null 2>&1; then
    echo "  Ollama detected on :11434"
    export BACKEND=ollama
else
    echo ""
    echo "  ⚠  No model backend detected."
    echo "  Start llama-server: llama-server -hf google/gemma-4-E2B-it-qat-q4_0-gguf:Q4_0 --port 8081"
    echo "  OR Ollama:          ollama run hf.co/google/gemma-4-E2B-it-qat-q4_0-gguf:Q4_0"
    echo ""
fi

echo ""
echo "  ♦  Gemma 4 E2B Local Studio"
echo "  →  http://localhost:8000"
echo ""

${PYTHON} server.py
LAUNCHER
chmod +x "$INSTALL_DIR/start.sh"
ok "Created: $INSTALL_DIR/start.sh"

cat > "$INSTALL_DIR/test.sh" << TESTSCRIPT
#!/usr/bin/env bash
# Run the full test suite
cd "\$(dirname "\$0")"
${PYTHON} -m pytest test_server.py -v --tb=short "\$@"
TESTSCRIPT
chmod +x "$INSTALL_DIR/test.sh"
ok "Created: $INSTALL_DIR/test.sh"

# ── macOS: write .command double-click launcher ───────────────
if [ "$PLATFORM" = "macos" ]; then
    cat > "$INSTALL_DIR/Gemma4 E2B Studio.command" << MACAPP
#!/usr/bin/env bash
cd "\$(dirname "\$0")"
bash start.sh
MACAPP
    chmod +x "$INSTALL_DIR/Gemma4 E2B Studio.command"
    ok "Created: Gemma4 E2B Studio.command (double-click to launch)"
fi

# ── Summary ──────────────────────────────────────────────────
hdr "✅  Installation complete"
echo ""
echo -e "  ${BOLD}Location:${NC}  $INSTALL_DIR"
echo ""
echo -e "  ${BOLD}Start server:${NC}"
echo -e "    cd $INSTALL_DIR && bash start.sh"
echo ""
echo -e "  ${BOLD}Run tests:${NC}"
echo -e "    cd $INSTALL_DIR && bash test.sh"
echo ""
echo -e "  ${BOLD}View tutorial:${NC}"
echo -e "    open $INSTALL_DIR/gemma4-e2b-tutorial.html"
echo ""
echo -e "  ${BOLD}Model backends (start one first):${NC}"
echo -e "    llama-server -hf google/gemma-4-E2B-it-qat-q4_0-gguf:Q4_0 --port 8081"
echo -e "    ollama run hf.co/google/gemma-4-E2B-it-qat-q4_0-gguf:Q4_0"
echo ""
