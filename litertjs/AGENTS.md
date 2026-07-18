# Repository Guidelines

## Project Structure & Module Organization

This repository is a compact LiteRT.js browser workbench. The source is the single entrypoint `litertjs.html`, which contains the HTML, CSS, JavaScript, model registry, UI modules, and LiteRT.js inference pipeline. `README.MD` documents setup, supported modules, known runtime issues, and verification notes. There is no `src/`, `tests/`, or asset directory at present; model weights, labels, runtime code, and fonts are fetched from public CDNs at runtime.

## Build, Test, and Development Commands

There is no build step and no dependency install.

```bash
python3 -m http.server 8888
```

Serves the directory locally; open `http://localhost:8888/litertjs.html` in Chrome.

```bash
xdg-open litertjs.html
```

Opens the demo directly on Linux. Use a real browser tab, not an embedded preview, because the page performs cross-origin fetches to jsDelivr, Hugging Face, and Google Fonts and uses WebAssembly/WebGPU/WebNN.

## Coding Style & Naming Conventions

Keep the app self-contained unless a real need emerges for a bundler. Use two-space indentation for HTML, CSS, and JavaScript additions. Prefer descriptive camelCase JavaScript names such as `runInference`, `getCompiledModel`, and `renderResultsInto`. Keep model-specific behavior in registry entries instead of scattering conditionals across UI handlers. Preserve the existing CSS custom property pattern and module-oriented comments.

## Testing Guidelines

No automated test framework is configured. Verify changes manually in Chrome by loading the page, watching the runtime status, and exercising the affected module. For inference changes, confirm at least the `wasm` backend works; treat `webgpu` and `webnn` as feature-detected optional paths. Do not claim runtime success from static inspection alone.

When editing LiteRT.js inference code, explicitly delete every `Tensor`, every result tensor, and any `.moveTo()` intermediate. Device memory is not garbage-collected by the runtime.

## Commit & Pull Request Guidelines

Use concise, imperative, capitalized commit messages, for example `Fix model cache key` or `Add backend benchmark export`. Keep commits scoped to this folder and avoid committing runtime outputs or downloaded artifacts.

Pull requests should include a short summary, the modules changed, browser/backend verification performed, and screenshots or screen recordings for visible UI changes. Link issues when applicable and call out any backend-specific limitations.

## Security & Configuration Tips

Do not hardcode API keys or private endpoints. This demo should continue to use public, unauthenticated model and runtime URLs unless a change explicitly introduces documented environment-based configuration.
