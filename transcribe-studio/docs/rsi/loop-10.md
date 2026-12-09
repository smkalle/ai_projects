# Loop 10 — grand verification and release

**Theme:** end-to-end proof that the whole system works, then a checklist a human
can follow to confirm it on their own machine.

## Final verification matrix

| Area | Check | Result |
|------|-------|--------|
| **Tests** | `npm test` (all loops) | 68 pass, 0 fail |
| **Verify gate** | `npm run verify` (live surface) | 14/14 checks passed |
| **Viewport audit** | 390 / 768 / 1280 px | no overflow, targets ≥ 40 px |
| **Security headers** | live `/` response | CSP, `nosniff`, `DENY`, `no-referrer`, `vary` |
| **CORS policy** | extension yes, evil.example no | verified in verify + tests |
| **Rate limit** | `/health` reports 60/min, 429 + `Retry-After` | verified in tests |
| **Samples gate** | `/health` carries `samples.ok` | true + detail `5 samples` |
| **Key hygiene** | verify asserts no key in logs | pass |
| **Weight budget** | HTML+CSS+JS | 55 KB (limit 220 KB) |
| **Error mapper** | shared, 7 error classes covered | unit tests + UI tests |
| **DiffWords** | CJK + spaced parity with WER | unit tests |
| **Cancel/Timeout** | abort controller + 20 min ceiling | UI tests + manual |
| **Accessibility** | skip link, focus, busy, reduced motion | UI tests + audit |
| **Extension parity** | shared modules, diff, troubleshooting link | UI tests |

## Screenshots captured (local)

- `final-880.png` — desktop form at 880 px
- `final-390.png` — phone form at 390 px
- `final-docs.png` — docs page with troubleshooting table
- `final-result.png` — transcript with reference diff (English sample)
- `final-ja.png` — transcript with reference diff (Japanese sample)

## Human validation guide

Run this on a clean machine (or a fresh VM) to confirm the release:

```bash
# 0. Prerequisites
node --version    # >= 20
chromium --version # or chrome/brave/edge

# 1. Clone and install nothing (zero deps)
git clone https://github.com/smkalle/ai_projects.git
cd ai_projects/transcribe-studio

# 2. Start the offline demo stack (no Cohere key needed)
npm run mock &            # mock Cohere on :8899
PORT=8896 PROXY_TOKEN=demo-token \
  COHERE_TRANSCRIPTIONS_URL=http://127.0.0.1:8899/v2/audio/transcriptions \
  node server/server.js & # proxy on :8896

# 3. Automated gates
npm test                  # 68 tests must pass
npm run verify            # 14 live checks must pass
npm run audit:viewport -- http://127.0.0.1:8896/  # 3 PASS

# 4. Manual smoke (open in browser)
open http://127.0.0.1:8896/
#   - Header shows "online · key from you · no token needed" (green pills)
#   - Click "short" sample → "Transcribe" → words appear, player works
#   - Click a word → audio seeks
#   - "Reference transcript" shows diff with struck-through misses
#   - "Help" pill opens /docs, footer "Help" link same
#   - Press Escape → popup closes (if extension loaded)

open http://127.0.0.1:8896/#key=demo&token=demo-token&sample=ja-short
#   - Language auto-pins to Japanese
#   - Character count shown, 100% match

# 5. Extension (optional but recommended)
#   chrome://extensions → Developer mode → Load unpacked → extension/
#   Click toolbar icon → Settings → Proxy URL http://127.0.0.1:8896, Proxy token demo-token → Save
#   Record tab → stop → transcript appears with word timestamps
#   Upload file → same result view with diff

# 6. Security spot-check
curl -sI http://127.0.0.1:8896/ | grep -i "content-security-policy"
#   Must contain: default-src 'none'; frame-ancestors 'none'
curl -s http://127.0.0.1:8896/health | jq .samples
#   Must show: {"ok":true,"detail":"5 samples"}

# 7. Failure modes (all should show actionable hint + troubleshooting link)
#   - No proxy running → "Could not reach the proxy"
#   - Wrong token → "Proxy token required" (opens Credentials)
#   - Oversized non-WAV → "Request body too large" (suggests WAV)
#   - Rate limit (set RATE_LIMIT=1) → 429 with Retry-After, "Try again" appears

# 8. Cleanup
pkill -f "mock-cohere|server.js"
```

## What the ten loops delivered

| Loop | Deliverable |
|------|-------------|
| 01 | One-command `npm run verify` gate |
| 02 | Keyboard/screen-reader accessibility |
| 03 | Cancel, timeout, actionable error mapper |
| 04 | Rate limit, CORS policy, 405, request ceilings |
| 05 | Phone layout, touch targets, viewport audit script |
| 06 | Troubleshooting table, deep-linked from every error |
| 07 | Reference diff (per-word alignment) |
| 08 | Sample integrity gate on `/health` and `check:samples` |
| 09 | Extension parity (shared errors, diff, cancel, help) |
| 10 | Grand verification, screenshots, human checklist |

## Release state

- **Branch:** `main` (all loops committed and pushed)
- **Live service:** `https://omakalle2.tail443cf5.ts.net/` (systemd user service)
- **Tests:** 68 passing
- **Docs:** `/docs` + `docs/rsi/loop-01..10.md` + `docs/troubleshooting.png` + `docs/diff-example.png`
- **No known regressions.**

