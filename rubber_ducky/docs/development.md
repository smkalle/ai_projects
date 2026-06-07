# Development Guide

## Local Setup

Install dependencies from the lockfile:

```bash
npm install
```

Use Node.js 20.19+ or 22.12+ for Vite 8 compatibility.

## Run Locally

On a standard local machine:

```bash
npm run dev
```

In this sandboxed workspace, preload the network patch:

```bash
NODE_OPTIONS="--require ./fix-network.cjs" npm run dev
```

Open `http://localhost:5173/`.

## Manual Verification

Before opening a pull request, exercise the main dashboard paths:

- Dashboard: stats, model configuration, and benchmark panels render.
- Live Runner: a queued run can be selected and pipeline analysis starts.
- Run History: historical run details are visible.
- Audit Logs: filters work and commit links navigate to run details.

## Automated Checks

Run the Vitest suite:

```bash
npm test
```

Check dependency advisories:

```bash
npm audit --audit-level=moderate
```

Use `node test-live.cjs` only when validating live OpenAI and Gemini credentials.
