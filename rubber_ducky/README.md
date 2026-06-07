# 🦆 Rubber Ducky CI/CD Dashboard Admin Console

[![Build Status](https://img.shields.io/badge/build-passing-brightgreen.svg)](#)
[![License](https://img.shields.io/badge/license-MIT-blue.svg)](#)
[![Node Version](https://img.shields.io/badge/node-%3E%3D%2018.0.0-blue.svg)](#)
[![Models](https://img.shields.io/badge/models-GPT--5.4%20Nano%20%7C%20Gemini%203.1%20Flash%20Lite-purple.svg)](#)

Welcome to the **Rubber Ducky CI/CD Admin Monitoring Dashboard**. This tool provides a beautiful, dark-mode administrative console to monitor and check dual-agent Human-in-the-Loop (HITL) security audits on code changes for the `smkalle/arxiv_impl` repository. 

The dashboard enables you to switch between model configurations, review proposed fixes from the **Generator Agent**, inspect security vulnerabilities flagged by the **Critic Agent (Red Team)**, issue human approvals/rejections, and monitor detailed logs in real time.

---

## ⚡ Architecture Flow

The workflow models a structured multi-agent chain with a human gate:

```mermaid
graph TD
    A[CI/CD Webhook Trigger] -->|New Commit| B[Generator Agent]
    B -->|Proposes Fix / Code Changes| C[Critic Agent / Red-Team]
    C -->|Agresively Audits & Computes Risk Score| D[Human-In-The-Loop Gate]
    D -->|Approve & Resume| E[graph.resume() / Code Pushed to Prod]
    D -->|Reject & Halt| F[Pipeline Halted / Notification Sent]
    
    B -.->|Logs activity| G[Run Audit Log Viewer]
    C -.->|Logs audits| G
    D -.->|Logs decisions| G
```

### The 4 Supported arXiv Paper Modules
The dashboard tracks pull request audits that target the following research implementations:
*   **`datamaster`** (arXiv:2605.10906): Autonomous catalog enrichment with UCB-1 scheduling.
*   **`sira`** (arXiv:2605.06647): Continuous BM25 retrieval weight scaling.
*   **`AAFLOW`** (arXiv:2605.02162): Async ingestion pipelines with Apache Arrow.
*   **`evolvemem`** (arXiv:2605.13941): Evolving agent memory decay and retention models.

---

## 🛠️ Tech Stack & Dependencies

*   **Frontend Core**: React 18.3 (using JSX, Hooks, and inline CSS layout tokens).
*   **Dev Server & Build Tool**: Vite 8 (configured for ultra-fast bundling and Hot Module Replacement).
*   **Runtime Environment**: Node.js 20.19+ or 22.12+.
*   **External Fonts**: IBM Plex Sans (system/UI typography) & JetBrains Mono (logs & code panels).

---

## 📁 Repository Directory Structure

```
/rubber_ducky
├── package.json          # Node dependencies (React, Vite) and script shortcuts
├── package-lock.json     # Lockfile for reproducible npm builds
├── .gitignore            # Excludes dependencies, build output, logs, and local env files
├── index.html            # Entry HTML mounting page
├── main.jsx              # React mounting logic
├── vite.config.js        # Vite config with React plugin and API key injection
├── rubber-ducky-cicd.jsx # Core administrative console code, styling, and mockup database
├── rubber-ducky-cicd.test.jsx # Vitest smoke test for the dashboard shell
├── docs/development.md  # Local run, verification, and test workflow
├── docs/rubber-ducky-implementation.pdf # Original implementation reference
├── fix-network.cjs       # Sandbox network query patch
├── test-live.cjs         # CLI script to test OpenAI & Gemini API credentials
├── AGENTS.md             # Contributor guide for future maintainers and agents
└── README.md             # Developer documentation (this file)
```

---

## 🚀 Step-by-Step Installation & Setup

Follow these commands to install and start the dashboard console.

### 1. Clone & Navigate
Navigate to your project directory:
```bash
cd /home/userland/workspace/ai_projects/rubber_ducky
```

### 2. Install Dependencies
Install the required React and Vite packages:
```bash
npm install
```
This will download and configure all packages specified in the `package.json`.

---

## ⚙️ API Configuration (Simulation vs Live Mode)

The dashboard console runs in two distinct modes:

### A. High-Fidelity Simulation Mode (Default)
If no API credentials are provided, the system runs simulated executions using a pre-loaded database of paper-specific agent outputs. This is ideal for safe local previews and offline manual verification.

### B. Live API Mode
To query live LLM models, you must provide your API keys. You can do this in two ways:

#### Option 1: Set Environment Variables (Recommended)
Set the keys in your shell prior to launching the server:
```bash
export OPENAI_API_KEY="sk-proj-..."
export GEMINI_API_KEY="AIzaSy..."
```
The Vite dev server will dynamically capture these keys via the `define` block in `vite.config.js` and inject them as global variables (`process.env.OPENAI_API_KEY` and `process.env.GEMINI_API_KEY`) at compile time.

#### Option 2: Enter Keys in the UI
In the web application, click the **🔑 API Credentials** footer drawer at the bottom left to enter keys directly into your local browser's `localStorage` state.

---

## 🖥️ Running the Application

### Standard Local Run
If you are running on a standard OS (macOS, Windows, or desktop Linux), launch the dev server with:
```bash
npm run dev
```

### Sandboxed / Restricted Environments Run (Critical Fix)
If you run inside a sandboxed workspace, a rootless Docker container, or an Android/Termux container, Node's `os.networkInterfaces()` method will throw a permission crash (`uv_interface_addresses returned Unknown system error 13`).

To bypass this restriction, launch the server by pre-loading our custom network interface hook script:
```bash
NODE_OPTIONS="--require ./fix-network.cjs" npm run dev
```
The server will boot successfully and listen on:  
👉 **`http://localhost:5173/`**

---

## 🧪 Automated Tests

Run the Vitest suite with:
```bash
npm test
```

The current suite includes a React smoke test that mounts the dashboard and verifies the main shell renders. Add new UI tests as `*.test.jsx` files.

---

## 🔌 Testing Credentials via CLI

To verify that your environment variables are set up correctly and can connect to the target LLM providers, run the standalone diagnostics script:
```bash
node test-live.cjs
```
This script tests:
1.  **OpenAI (gpt-5.4-nano)**: Verifies authorization headers and ensures the model handles the `max_completion_tokens` parameter.
2.  **Gemini (gemini-3.1-flash-lite)**: Verifies the `generateContent` endpoint over the Google Gen AI Beta API.

For pull-request verification steps, see [`docs/development.md`](docs/development.md).

---

## 🧭 Admin Dashboard Navigation Guide

### 1. Dashboard Tab
*   **System stats**: Review active queue size, critic block rates, and risk scoring averages.
*   **Model configuration card**: Configure active models globally and toggle between **Simulation** and **Live API** modes.
*   **Model benchmarking panel**: Contrast cost per 1M context tokens, avg latency, and security accuracy (e.g. GPT-5.4 Nano latency: `0.3s` vs Gemini 3.1 Flash Lite latency: `1.2s`).

### 2. Live Runner Tab
*   Select a pending pipeline queue item from the sidebar.
*   Click **`▶ Run Pipeline Analysis`** to start execution.
*   Check the real-time agent panels which show **`● RUNNING`** and **`✓ COMPLETE`** state badges.
*   Review the code proposal, read the Red Team criticism, and submit approval or rejection inside the pause-gated **Human review** card.

### 3. Run History Tab
*   Browse through a list of past runs, filtering by status.
*   Examine historical risk scores, security flags, proposed files, and review notes.

### 4. Audit Logs Tab
*   Monitor system-wide events, model token metrics, and HITL gate actions in a table format.
*   **Link Navigation**: Clicking any commit hash (e.g. `a3f9c12`) in the logs will automatically redirect you back to the **Run History** tab and display that run's specific details.
*   **Event Simulation**: Click **⚡ Simulate Event** to inject test webhooks or NTP sync checks to verify the log viewer's indexing response.
