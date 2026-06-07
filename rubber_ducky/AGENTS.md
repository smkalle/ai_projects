# Repository Guidelines

## Project Structure & Module Organization

This is a compact Vite + React dashboard prototype. Source files live at the repository root:

- `index.html` mounts the app.
- `main.jsx` creates the React root and imports the main component.
- `rubber-ducky-cicd.jsx` contains the dashboard UI, mock pipeline data, styling tokens, and live-mode logic.
- `vite.config.js` configures React support and injects API-key environment variables.
- `rubber-ducky-cicd.test.jsx` contains the current Vitest smoke test.
- `docs/development.md` documents local run, verification, and test workflow.
- `docs/rubber-ducky-implementation.pdf` keeps the original implementation reference.
- `.gitignore` excludes dependencies, build output, logs, and local env files.
- `fix-network.cjs` patches restricted network-interface access for sandboxed environments.
- `test-live.cjs` is a CLI diagnostic for OpenAI and Gemini credentials.

There is no separate `src/`, `tests/`, or asset directory yet.

## Build, Test, and Development Commands

- `npm install`: install React, Vite, and locked dependencies.
- `npm run dev`: start the Vite dev server on `0.0.0.0:5173`.
- `NODE_OPTIONS="--require ./fix-network.cjs" npm run dev`: start Vite in sandboxed or restricted environments where `os.networkInterfaces()` fails.
- `npm test`: run the Vitest test suite once.
- `node test-live.cjs`: verify `OPENAI_API_KEY` and `GEMINI_API_KEY` can reach their live model endpoints.

No production build script is currently defined.

## Coding Style & Naming Conventions

Use modern React function components and hooks. Keep JSX in `.jsx` files and CommonJS utility scripts in `.cjs` files. Existing code uses two-space indentation, double-quoted imports in JSX, and centralized design tokens through the `C` object. Prefer descriptive names such as `PIPELINES`, `riskScore`, and `approvedAt`.

Keep visual changes consistent with the current dark admin-console style. Reuse existing color tokens and spacing patterns before adding new constants.

## Testing Guidelines

Vitest runs in a `jsdom` environment. For UI changes, add focused `*.test.jsx` coverage and also validate manually by running `npm run dev` and exercising the Dashboard, Live Runner, Run History, and Audit Logs tabs.

Use `node test-live.cjs` only for credential checks; it is not a UI regression test.

## Commit & Pull Request Guidelines

Recent commits use short, imperative summaries such as `Add Memory Bridge prototype` and `Add agent evals console tutorial`. Follow that style: concise subject, capitalized verb, and no trailing period.

Pull requests should include a brief description, manual verification steps, and screenshots for visible UI changes. Link related issues when applicable. Do not commit API keys, generated secrets, or local-only environment values.
