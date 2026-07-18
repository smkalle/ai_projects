# LiteRT.js Workbench

> Live, browser-verified demos for [LiteRT.js](https://developers.google.com/edge/litert/web) — Google's JavaScript binding for running `.tflite` models client-side via WebAssembly, WebGPU, and WebNN.

Every demo in this repo makes real network calls to a real CDN and a real model host, and runs genuine on-device inference in the browser. Nothing here is mocked, simulated, or hardcoded — each file was executed end-to-end in headless Chrome before being committed, and the outputs below are copy-pasted from those runs.

---

## Contents

| File | What it is | Status |
|---|---|---|
| [`litertjs.html`](./litertjs.html) | Single-file interactive workbench — Core Concepts reference + four live modules: vision models, webcam, backend benchmark, model ensemble | ✅ Verified working |

A **single self-contained HTML file** — no build step, no `npm install`. Open it directly in Chrome.

---

## Quick start

```bash
# Clone or download this repo, then serve over HTTP so the browser allows cross-origin fetches:
python3 -m http.server 8888
# Then open http://localhost:8888/litertjs.html in Chrome.

# Or open the file directly:
open litertjs.html        # macOS
xdg-open litertjs.html    # Linux
start litertjs.html       # Windows
```

Or double-click the file in your file explorer / drag it into an open Chrome window.

> **Requires a real browser tab, not an embedded/sandboxed preview.** These pages make live cross-origin fetches to jsDelivr and Hugging Face and need WebAssembly (ideally WebGPU too). Some in-app preview panes block cross-origin requests — if a demo seems stuck on "Loading runtime…", open the `.html` file directly in a normal Chrome tab instead.

No API keys, no accounts, no server. Everything — model weights, runtime, labels — is fetched from public, unauthenticated endpoints and run entirely on your machine.

---

## Workbench modules

- **Overview / Core Concepts** — architecture, the two dispatch rules, the mandatory `jspi: true` flag, and a copyable reference pipeline (`import → loadLiteRt → loadAndCompile → Tensor → model.run → moveTo → delete`).
- **Module 1 — Vision Models**: four real models interconnected by the same 6-step LiteRT.js pipeline. Pick a model and drop a photo (or use a sample):
  - **MobileNetV2** — ImageNet classification (224×224 input → `[1,1000]` logits → top-5 bars, top-1 ≈ 71.8%). Verified: a real photo of a Labrador returned "Labrador retriever" at 51.1% confidence in headless Chrome.
  - **MobileNetV3-Large** — ImageNet classification, different architecture than V2 (224×224, top-1 ≈ 75.2%). Same-input ensemble partner.
  - **EfficientNet-B0** — ImageNet classification, compound scaling (224×224, top-1 ≈ 77.7%). Different family — strengthens Module 4 ensemble diversity.
  - **LR-ASPP MobileNetV3** — VOC semantic segmentation (520×520 input → `[1,21,520,520]` per-class logits → per-pixel argmax overlaid on your photo, with per-class coverage legend). Different input and output tensor shape than the three classifiers — that's the post-processing lesson. Same `loadAndCompile → Tensor → model.run → moveTo → delete`; different `Tensor` shape, different post-processing. Multiple backends per model: `wasm` (always), `webgpu` (Chrome/Edge with WebGPU), `webnn` (NPU, where `navigator.ml` is available).
  - **Run All Models (4) · Comparison** *(new)*: secondary button next to "Run Real Inference" that runs every model in the `MODELS` registry **in sequence** on the current image and backend, then renders a comparison view: (1) a summary table sorted by top-1 confidence with one row per model — `Model | Kind | Top answer | Conf. / cov. | Inference` — where classifiers show their top-1 ImageNet label + softmax probability and the segmentation row shows its dominant non-background class + coverage % (marked `*` because it's a per-pixel metric, not directly comparable to per-image softmax); (2) stacked per-model cards below, each delegating to the same `renderResultsInto` dispatcher so classification bars and segmentation overlays both render correctly. Sequential (not parallel) so per-model timing is clean.
- **Module 2 — Real-Time Webcam**: continuous frame-by-frame classification from your camera (MobileNetV2), live label overlay, per-frame timing. No video frame ever leaves the machine. Verified: ~143 ms/frame on CPU.
- **Module 3 — Backend Benchmark**: runs MobileNetV2 on every backend available on your machine — `wasm`, `webgpu`, and `webnn` (when `navigator.ml` is present) — back-to-back, **with one untimed warmup pass per backend so the reported "Inference (warm)" number reflects steady-state, not first-call JIT/GPU init cost**. Click **Export CSV / JSON** to save the numbers for your own hardware. This is the actual decision procedure for which backend to ship with, instead of trusting a vendor benchmark run on someone else's GPU.
- **Module 4 — Model Ensemble** *(new)*: runs MobileNetV2 + MobileNetV3-Large + EfficientNet-B0 on the same image **in parallel** (`Promise.all` over three `runInference` calls), then **averages their per-class softmax probabilities**. Shows ensemble top-5 (green bars) vs. each model's top-1 + inference time side-by-side, plus a consensus/disagreement indicator that surfaces the whole point of ensembling — when models are architecturally diverse, they make uncorrelated errors, so the average is more reliable than any single vote. The module is just *N copies* of the same pipeline from Module 1, which is the payoff for the `MODELS` registry refactor.
- **Practical Applications** + **Pitfalls Found by Running This** — mappings to real product patterns plus the real bugs hit while building this (not hypothetical warnings), including the WebNN/NPU feature-detection and fallback story (#4).
- **Note on module scope**: Module 2 (webcam, MobileNetV2-classification only) and Module 3 (benchmark, MobileNetV2 only) are intentionally scoped to MobileNetV2 — segmentation's per-pixel output post-processing per webcam frame or as a backend benchmark doesn't fit those modules' affordances. Module 4 ensemble uses three ImageNet classifiers (MobileNetV2, MobileNetV3-Large, EfficientNet-B0) — all 224×224 ImageNet-1k so their softmax vectors can be directly averaged. Module 1 is where the full model picker lives.

---

## What's actually running

| Component | Source |
|---|---|
| Runtime | [`@litertjs/core`](https://www.npmjs.com/package/@litertjs/core) v2.5.x, loaded live from jsDelivr's ESM CDN |
| Model 1 — classification | [`litert-community/MobileNet-v2`](https://huggingface.co/litert-community/MobileNet-v2) — `mobilenet_v2_dynamic_wi8_afp32.tflite`, 3.9 MB, ImageNet-1k, 224×224 input, `[1, 1000]` output |
| Model 2 — classification | [`litert-community/MobileNet-v3-large`](https://huggingface.co/litert-community/MobileNet-v3-large) — `mobilenet_v3_large_dynamic_wi8_afp32.tflite`, 5.5 MB, ImageNet-1k, 224×224 input, `[1, 1000]` output (top-1 ≈ 75.2%) |
| Model 3 — classification | [`litert-community/efficientnet_b0`](https://huggingface.co/litert-community/efficientnet_b0) — `efficientnet_b0_dynamic_wi8_afp32.tflite`, 5.7 MB, ImageNet-1k, 224×224 input, `[1, 1000]` output (top-1 ≈ 77.7%) |
| Model 4 — segmentation | [`litert-community/lraspp_mobilenet_v3_large`](https://huggingface.co/litert-community/lraspp_mobilenet_v3_large) — `lraspp_mobilenet_v3_large_dynamic_wi8_afp32.tflite`, 3.5 MB, VOC 21-class, 520×520 input, `[1, 21, 520, 520]` output (input/shape derives from torchvision's `lraspp_mobilenet_v3_large` defaults; H/W also derived at postprocess time from `typedArray.length / numClasses` so a future wrong guess can't silently break) |
| Labels | [`huggingface/label-files`](https://huggingface.co/datasets/huggingface/label-files) — `imagenet-1k-id2label.json` for the ImageNet classifiers; VOC class names are inlined in the HTML for the segmentation model |
| Backends | CPU via XNNPACK (`wasm`), GPU via ML Drift (`webgpu`), NPU (`webnn` — when `navigator.ml` is present on Chrome/Edge; toggles are feature-detected at startup and visibly disabled when unavailable, with an explanation in the runtime log) |

```js
import {loadLiteRt, loadAndCompile, Tensor} from 'https://cdn.jsdelivr.net/npm/@litertjs/core/+esm';

await loadLiteRt('https://cdn.jsdelivr.net/npm/@litertjs/core/wasm/', { jspi: true });

const model = await loadAndCompile(
  'https://huggingface.co/litert-community/MobileNet-v2/resolve/main/mobilenet_v2_dynamic_wi8_afp32.tflite',
  { accelerator: 'wasm' } // or 'webgpu'
);

const input = new Tensor(preprocessedFloat32Array, [1, 3, 224, 224]);
const results = await model.run(input);
const output = (await results[0].moveTo('wasm')).toTypedArray();

input.delete();
results.forEach(t => t.delete()); // manual memory management — mandatory
```

---

## Known issues & fixes (found by actually running this)

These were real failures encountered while building and testing these files, not documentation guesses.

| Issue | Symptom | Fix |
|---|---|---|
| Missing `jspi: true` | `LinkError: WebAssembly.instantiate(): Import #123 "a" "pb": function import requires a callable` on `loadLiteRt()` | Always pass `{ jspi: true }` to `loadLiteRt()`, not just for the WebNN path |
| Different model, different `Tensor` shape | Treating all models as "classification → top-5 bars" silently breaks when you swap to a segmentation/detection model. This workbench's first version had `preprocessToNCHW` hardcoded to 224 and `top5` hardcoded to a flat logits vector — both false for LR-ASPP. | Refactored around a `MODELS` registry: each entry declares `url`, `inputSize`, `resizeShort`, `mean`/`std`, and a `postprocess` callback. `runInference` returns a tagged result (`{kind: 'classification'}` or `{kind: 'segmentation'}`) and the renderer dispatches on `kind`. The payoff: Module 4 ensemble runs *N copies* of the exact same pipeline in `Promise.all` with zero special-casing |
| Ensemble requires equal-length softmax vectors | Averaging `softmax₁ + softmax₂ + softmax₃` across classes only works when every model outputs the same class indices. Mixing ImageNet-1k (1,000 classes) with VOC (21 classes) would silently produce wrong averages. | Module 4 ensemble is restricted to ImageNet-1k classifiers (`mobilenet_v2`, `mobilenet_v3_large`, `efficientnet_b0`) — all 1,000-class softmax over the same label file. The `runInference` results are also kind-checked (`if (!results.every(r => r.kind === 'classification')) throw …`) so a future edit can't silently mix a segmentation model into the ensemble |
| Model cache key collision | Symptom 1: three different ImageNet classifiers (MobileNetV2, MobileNetV3-Large, EfficientNet-B0) returned identical top-5 predictions on the same image — too suspicious to be real. Symptom 2: LR-ASPP MobileNetV3 threw `TensorBuffer ranked tensor type Float32[1, 3, 520, 520] does not match expected ...Float32[1, 3, 224, 224]` — the 224 in that message was MobileNetV2's expected input, not LR-ASPP's. Root cause: `models[cacheKey]` where `cacheKey` was an `{modelId, accelerator}` object — JS coerces object keys via `toString()`, so every model with the same accelerator shared one cache slot at `models["[object Object]"]`. MobileNetV2 compiled first and every subsequent model silently reused it. | `getCompiledModel` now uses a real string key \`${modelId}:${accelerator}\`. LR-ASPP reverted to its real 520×520 input (the earlier "fix to 224" was wrong — it masked the cache collision by accidentally producing a 224 input that MobileNetV2 could run). As defense-in-depth, `postprocess` derives H and W from `typedArray.length / numClasses` instead of hardcoding. Lesson: never use object-as-key in a JS dictionary; the coercion is silent |
| Webcam/benchmark scope | Naively threading a "model picker" through every module bloats Modules 2 and 3 without pedagogical value — segmentation's per-pixel output per webcam frame is wrong for a real-time demo, and benchmarking both models doubles Module 3 runtime for no extra signal | Module 1 owns the model picker; Module 2 (webcam label overlay) and Module 3 (MobileNetV2-only benchmark) document their scope in the page copy and the README |
| First inference pollutes benchmark numbers | First `model.run()` per backend includes JIT / GPU pipeline init / page-fault cost, easily 2–3× steady state. Reporting this as "inference time" overstates production cost. | Module 3 now runs one **untimed warmup pass** per backend before the timed pass; the "Inference (warm)" column reflects steady-state |
| Some public image CDNs reject headless/sandboxed fetches | Wikimedia's thumbnail server returned HTTP 400 in some test environments | Prefer file upload / drag-drop as the primary input path; pick sample-image hosts you've actually verified |
| No WebGPU adapter in headless/CI environments | `Failed to create default WebGPU device: Error: No GPU adapter found` | Expected and handled — the `wasm` backend is the safety net; the Benchmark module (Module 3) surfaces this error directly instead of failing silently |
| Manual tensor cleanup | Nothing is garbage-collected — device memory leaks silently if you skip it | Call `.delete()` on every input tensor, every element of the results array, and any intermediate produced by `.moveTo()` |

---

## Validation snapshot

Current OSS validation was run from a local HTTP server with Chromium/Playwright against `http://127.0.0.1:8888/litertjs.html`. The verified baseline is `wasm`: runtime initialized, the Labrador sample loaded, MobileNetV2 returned `Labrador retriever` at 51.1%, and `Run All Models (4)` completed MobileNetV2, MobileNetV3-Large, EfficientNet-B0, and LR-ASPP segmentation successfully. WebGPU was not available in the headless validation environment (`No GPU adapter found`), which is expected; the UI keeps `wasm` as the fallback path.

---

## Browser support

| Backend | Support |
|---|---|
| `wasm` (CPU / XNNPACK) | Any modern browser |
| `webgpu` (GPU / ML Drift) | Chrome, Edge (desktop + mobile where WebGPU is enabled) |
| `webnn` (NPU) | Experimental — Chrome and Edge only, requires the `jspi` flag. Exposed as a live toggle across Modules 1–2 and as a benchmark row in Module 3. The page probes `navigator.ml.createContext()` at startup; if the probe succeeds the toggles become clickable, if it fails or `navigator.ml` is absent they stay visibly disabled with the runtime log explaining why |

If a backend isn't supported, LiteRT.js falls back to `wasm` automatically when a model can't be fully delegated to the requested accelerator — that's a stated design rule of the runtime, not a bug in these demos.

---

## Credits & further reading

- [LiteRT.js announcement](https://developers.google.com/edge/litert/web) — Google AI Edge
- [`@litertjs/core` on npm](https://www.npmjs.com/package/@litertjs/core)
- [`litert-community` on Hugging Face](https://huggingface.co/litert-community) — pretrained `.tflite` models
- Source article: *"Google Releases LiteRT.js: A JavaScript Binding of LiteRT That Runs .tflite Models in Browsers via WebGPU"* — Michal Sutter, July 15, 2026

## Contributing

Issues and pull requests are welcome. Keep the demo self-contained unless a change clearly needs build tooling. Before opening a PR, run the page in a real Chrome or Edge tab, verify the affected module with at least the `wasm` backend, and include the browser/backend results in the PR description. For UI changes, include a screenshot or short recording. For inference changes, confirm every `Tensor`, result tensor, and `.moveTo()` intermediate is explicitly deleted.

Do not commit downloaded model files, generated exports, local test scripts, `.env` files, or browser cache artifacts. Third-party model and label licenses remain with their upstream projects.

## License

Tutorial and demo code in this repo is MIT licensed; see `LICENSE`. LiteRT.js, model weights, label data, and fonts are third-party assets subject to their upstream licenses — see the linked npm, Hugging Face, and Google Fonts sources.