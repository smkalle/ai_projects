#!/usr/bin/env bash
# ================================================================
#  build-llama-server.sh
#  Build llama-server from source on UserLAnd (Ubuntu aarch64)
#  OnePlus 13 · Snapdragon 8 Elite · 16 GB RAM
#
#  Usage:
#    bash build-llama-server.sh
#
#  Time: ~15-25 min on Snapdragon 8 Elite (12 cores)
#  Output: ~/llama.cpp/build/bin/llama-server
#          ~/.local/bin/llama-server   (symlink, on PATH)
# ================================================================
set -e

RED='\033[0;31m'; GRN='\033[0;32m'; YLW='\033[1;33m'
CYN='\033[0;36m'; BLD='\033[1m'; NC='\033[0m'

log()  { echo -e "${CYN}[build]${NC} $*"; }
ok()   { echo -e "${GRN}[  ok  ]${NC} $*"; }
warn() { echo -e "${YLW}[ warn ]${NC} $*"; }
err()  { echo -e "${RED}[error ]${NC} $*"; exit 1; }
hdr()  { echo -e "\n${BLD}${CYN}── $* ──${NC}"; }

REPO="https://github.com/ggml-org/llama.cpp"
SRC="$HOME/llama.cpp"
BUILD="$SRC/build"
BIN_DIR="$HOME/.local/bin"

echo ""
echo -e "${BLD}llama-server · build from source · UserLAnd aarch64${NC}"
echo "══════════════════════════════════════════════════════"

# ── Step 1: Install deps ──────────────────────────────────────
hdr "Step 1/5 · Install build dependencies"

PKGS="git cmake make g++ gcc ninja-build libcurl4-openssl-dev pkg-config"

# Detect sudo situation
SUDO=""
if   [ "$(id -u)" = "0" ];          then SUDO=""
elif command -v sudo &>/dev/null;    then SUDO="sudo"
else err "Need root or sudo. In UserLAnd run: sudo bash build-llama-server.sh"
fi

log "apt-get update..."
$SUDO apt-get update -qq 2>&1 | tail -3

log "Installing: $PKGS"
$SUDO apt-get install -y $PKGS 2>&1 | grep -E "^(Setting up|Installing|Unpacking|Get:)" | head -20 || true

# Verify critical tools
for tool in git cmake g++ make; do
    command -v $tool &>/dev/null && ok "$tool: $(command -v $tool)" \
        || err "$tool not found after apt-get install"
done

# cmake version check — need 3.14+
CMAKE_VER=$(cmake --version | head -1 | grep -oE '[0-9]+\.[0-9]+' | head -1)
CMAKE_MAJOR=$(echo $CMAKE_VER | cut -d. -f1)
CMAKE_MINOR=$(echo $CMAKE_VER | cut -d. -f2)
if [ "$CMAKE_MAJOR" -lt 3 ] || { [ "$CMAKE_MAJOR" -eq 3 ] && [ "$CMAKE_MINOR" -lt 14 ]; }; then
    err "cmake $CMAKE_VER too old, need 3.14+. Run: sudo apt-get install -y cmake"
fi
ok "cmake $CMAKE_VER ✓"

# ── Step 2: Clone ─────────────────────────────────────────────
hdr "Step 2/5 · Clone llama.cpp"

# Wipe only the broken old install (scripts, no real binaries)
if [ -d "$SRC" ]; then
    if [ -d "$SRC/.git" ]; then
        log "Repo exists — pulling latest..."
        git -C "$SRC" pull --ff-only --quiet && ok "Up to date"
    else
        log "Removing stale $SRC (no .git)..."
        rm -rf "$SRC"
        git clone --depth 1 "$REPO" "$SRC"
        ok "Cloned"
    fi
else
    log "Cloning $REPO ..."
    git clone --depth 1 "$REPO" "$SRC"
    ok "Cloned to $SRC"
fi

# ── Step 3: Configure ─────────────────────────────────────────
hdr "Step 3/5 · CMake configure"

# Clean any previous failed build
rm -rf "$BUILD"
mkdir -p "$BUILD"

# Snapdragon 8 Elite = Cortex-X925/A725 = armv9.2-a
# Safe fallback flags that work on any aarch64 UserLAnd
CMAKE_FLAGS=(
    -DCMAKE_BUILD_TYPE=Release
    -DBUILD_SHARED_LIBS=OFF          # static — no .so dependency headaches
    -DGGML_OPENMP=OFF                # OpenMP causes issues in UserLAnd pthreads
    -DGGML_LLAMAFILE=OFF             # not supported on Android kernel
    -DLLAMA_CURL=ON                  # enables -hf flag for HuggingFace downloads
    -DCMAKE_C_FLAGS="-O3 -pipe"
    -DCMAKE_CXX_FLAGS="-O3 -pipe"
)

# Add Ninja if available (faster than make)
if command -v ninja &>/dev/null; then
    CMAKE_FLAGS+=(-G Ninja)
    BUILDER="ninja"
    log "Builder: Ninja"
else
    BUILDER="make"
    log "Builder: make"
fi

log "cmake configure..."
cmake -S "$SRC" -B "$BUILD" "${CMAKE_FLAGS[@]}" 2>&1 \
    | grep -E "^(--|CMake|Found|Could|Error|WARNING)" | head -30 || true

# Verify configure succeeded
[ -f "$BUILD/CMakeCache.txt" ] || err "cmake configure failed — see output above"
ok "Configure done"

# Check if CURL was found (needed for -hf flag)
if grep -q "LLAMA_CURL:BOOL=ON" "$BUILD/CMakeCache.txt" 2>/dev/null; then
    ok "libcurl found → -hf HuggingFace flag enabled"
else
    warn "libcurl not found → -hf flag will NOT work"
    warn "Fix: sudo apt-get install -y libcurl4-openssl-dev && re-run"
fi

# ── Step 4: Build ─────────────────────────────────────────────
hdr "Step 4/5 · Build  (this takes 15–25 min)"

NPROC=$(nproc 2>/dev/null || grep -c ^processor /proc/cpuinfo 2>/dev/null || echo 4)
ok "Using $NPROC parallel jobs"

TARGETS="llama-server llama-cli llama-bench llama-quantize"

log "Building targets: $TARGETS"
echo ""

if [ "$BUILDER" = "ninja" ]; then
    cmake --build "$BUILD" --config Release \
        --target $TARGETS \
        -j "$NPROC" \
        2>&1 | grep -E "^\[|error:|undefined|cannot|failed" | tail -60
else
    cmake --build "$BUILD" --config Release \
        --target $TARGETS \
        -- -j "$NPROC" \
        2>&1 | grep -E "^\[|error:|undefined|cannot|failed" | tail -60
fi

echo ""

# ── Step 5: Install symlinks ──────────────────────────────────
hdr "Step 5/5 · Install"

mkdir -p "$BIN_DIR"

INSTALLED=0
for target in llama-server llama-cli llama-bench llama-quantize; do
    # Find the binary (location differs by cmake version)
    BIN=$(find "$BUILD" -type f -name "$target" ! -name "*.cmake" 2>/dev/null \
          | while read -r f; do
              head -c 4 "$f" 2>/dev/null | grep -q $'^\x7fELF' && echo "$f" && break
            done)

    if [ -z "$BIN" ]; then
        warn "$target not found in build output"
        continue
    fi

    # Verify it's actually an ELF
    file "$BIN" 2>/dev/null | grep -q ELF || { warn "$BIN is not an ELF"; continue; }

    # Remove old broken wrapper/symlink
    rm -f "$BIN_DIR/$target"

    # Direct symlink — no wrapper needed (static binary, no .so deps)
    ln -sf "$BIN" "$BIN_DIR/$target"
    ok "Installed: $BIN_DIR/$target → $BIN"
    INSTALLED=$((INSTALLED + 1))
done

[ "$INSTALLED" -eq 0 ] && err "No binaries installed — build may have failed"

# ── PATH ──────────────────────────────────────────────────────
for RC in "$HOME/.bashrc" "$HOME/.bash_profile" "$HOME/.profile"; do
    [ -f "$RC" ] || continue
    grep -q '\.local/bin' "$RC" 2>/dev/null && continue
    printf '\nexport PATH="$HOME/.local/bin:$PATH"\n' >> "$RC"
    ok "Added ~/.local/bin to PATH in $RC"
done
export PATH="$BIN_DIR:$PATH"

# ── Verify ────────────────────────────────────────────────────
hdr "Verify"

SERVER="$BIN_DIR/llama-server"
if "$SERVER" --version 2>&1 | grep -qiE "version|build|llama"; then
    VER=$("$SERVER" --version 2>&1 | head -2 | tr '\n' ' ')
    ok "llama-server runs: $VER"
else
    # Some builds print to stderr and exit 1 on --version — try --help
    if "$SERVER" --help 2>&1 | grep -q "usage\|model\|port"; then
        ok "llama-server runs (--help responds)"
    else
        warn "Binary exists but --version check inconclusive. Try manually:"
        echo "  $SERVER --help"
    fi
fi

# ── Done ──────────────────────────────────────────────────────
echo ""
echo -e "${BLD}${GRN}╔══════════════════════════════════════════════╗${NC}"
echo -e "${BLD}${GRN}║  ✅  llama-server built and installed        ║${NC}"
echo -e "${BLD}${GRN}╚══════════════════════════════════════════════╝${NC}"
echo ""
echo -e "  ${BLD}Reload PATH:${NC}"
echo -e "    source ~/.bashrc"
echo ""
echo -e "  ${BLD}Start with HuggingFace auto-download:${NC}"
echo -e "    llama-server \\"
echo -e "      -hf google/gemma-4-E2B-it-qat-q4_0-gguf:Q4_0 \\"
echo -e "      --port 8081 --ctx-size 32768"
echo ""
echo -e "  ${BLD}Or point to a local model file:${NC}"
echo -e "    llama-server \\"
echo -e "      -m ~/models/gemma-4-e2b-it-qat-q4_0.gguf \\"
echo -e "      --port 8081 --ctx-size 32768"
echo ""
echo -e "  ${BLD}Binary location:${NC} $BIN_DIR/llama-server"
echo -e "  ${BLD}Source tree:${NC}     $SRC"
echo ""
