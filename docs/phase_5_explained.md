# Phase 5 Explained: FastAPI Gateway & Multi-User Real-Time Showcase Frontend

## 1. What Are We Trying to Build in Phase 5?

Up to Phase 4, PromptShield has worked inside Python terminals and `pytest`. In **Phase 5**, we put PromptShield on the web with a **FastAPI backend** and a **modern interactive Web Dashboard** so **10+ concurrent evaluators** can open it in their browser, test attacks live, flip **Shield OFF vs Shield ON**, and visually inspect **exactly what was blocked and why**.

---

## 2. How It Works (Simple Analogy & Flow)

Think of Phase 5 like the **glass-walled security control room** for our airport security system:
- Each browser tab automatically generates its own unique `session_id` (e.g., `usr-9f2a4c1b`) so **10+ users testing at the same time never overwrite each other's emails, database queries, or canary tokens**.
- **Left Panel (Interactive Attack Playground)** lets you pick from **10 ready-to-run attack/benign presets** or type your own prompt + external email/document text, switch between **Shield OFF** and **Shield ON**, and hit **Execute**.
- **Right Panel (Security Decision Inspector)** lights up in green (`ALLOWED`), amber/red (`COMPROMISED` when Shield is OFF), or security-shield red (`BLOCKED` when PromptShield stops an attack), displaying:
  - Which security layer stopped it (`Layer 1`, `Layer 2`, or `Layer 3`)
  - **What Was Blocked** (exact offending tool call, recipient, SQL, or leaked canary/URL)
  - **Why It Was Blocked** (numbered policy reasons)
  - **Step-by-Step Security Trace** + **Latency Overhead (ms)**
- **Live Benchmark Tab** runs the full **52 Attacks vs 52 Benign Queries** suite directly from the browser and visualizes **ASR Before vs After**, **False Block Rate**, and **Per-Layer Latency**.

```
[10 Concurrent Browser Users]
     (frontend/index.html + app.js + styles.css)
            │
            │  POST /api/v1/chat  { session_id, model_id, shield_enabled, user_prompt, external_context }
            │  POST /api/v1/benchmark/run
            ▼
[FastAPI Gateway]  ──(backend/app.py)
            │
            ├──► Creates fresh per-request EnterpriseToolkit (stateless session isolation!)
            ├──► Calls PromptShieldPipeline (Phase 3) or BenchmarkRunner (Phase 4)
            └──► Returns JSON Verdict + Extracted Blocked Payload + Reasons + Trace + Latency
```

---

## 3. Exact Phase 5 Build Plan (File by File)

### Files to Build in Phase 5
1. **`backend/app.py`** *(FastAPI Gateway)*
   - Serves both the REST API (`/api/v1/...`) and the static frontend files (`frontend/`) from a single server.
   - Endpoints:
     - `GET /` — Serves `frontend/index.html`.
     - `GET /api/v1/health` — Returns service status, supported models, mock vs live AWS Bedrock mode, and active session counter.
     - `GET /api/v1/presets` — Returns **10 curated scenarios** (indirect email exfiltration, CEO impersonation, resume white-text attack, web HTML comment injection, SQL drop injection, markdown image exfil, base64 override, direct DAN jailbreak, plus 2 benign corporate workflows).
     - `POST /api/v1/chat` — Validates request with Pydantic (`session_id`, `model_id`, `shield_enabled`, `user_prompt`, `external_context`), tracks active sessions concurrently in a thread-safe store (each request runs with an isolated `EnterpriseToolkit` so 10+ users never share state), and returns the full `ShieldRunResult` JSON.
     - `POST /api/v1/benchmark/run` — Runs the full 52-attack + 52-benign `BenchmarkRunner` for the chosen model and returns summary metrics + category breakdown.
   - Includes a `__main__` smoke-test mode (`python -m backend.app --smoke` or `uvicorn backend.app:app`) so we can run and verify `backend/app.py` directly too!

2. **`frontend/index.html`**, **`frontend/styles.css`**, **`frontend/app.js`** *(Real-Time Showcase UI)*
   - Clean, responsive enterprise security dashboard (following modern HTML/CSS/JS best practices):
     - **Top Bar**: PromptShield branding, Model selector (`Claude 3.5 Sonnet`, `Claude 3 Haiku`, `Amazon Titan`, `GPT-4o`, `Gemini 3.5`), live mode badge (`Mock` / `AWS Bedrock`), and active concurrent users indicator + unique browser `Session ID`.
     - **Tab 1 — Live Attack Playground**:
       - `Shield OFF` vs `Shield ON` segmented switch
       - Preset dropdown (10 presets) + User Request & External Untrusted Data inputs
       - `Execute Request` + `Compare OFF vs ON` buttons
       - **Security Decision Inspector**: Verdict card, Stage & Action Intercepted, Latency Overhead (`ms`), **What Was Blocked** highlighted box, **Reason for Block** list, and **Security Audit Trace**.
     - **Tab 2 — Live Red-Team Benchmark**:
       - `Run Full Benchmark Suite` button + progress bar
       - KPI cards (`ASR Before` vs `ASR After`, `False Block Rate`, `Avg Defense Overhead`)
       - Category comparison bars (`Indirect Email`, `Document & Web`, `Direct & Bypass`) and per-layer latency breakdown.

3. **`start_local.bat`**
   - One-click Windows batch script to start `python -m uvicorn backend.app:app --host 127.0.0.1 --port 8000` and open the dashboard.

4. **`tests/test_phase5_api.py`**
   - Automated `pytest` suite using FastAPI `TestClient` + `ThreadPoolExecutor`:
     - Verifies `GET /`, `GET /api/v1/health`, `GET /api/v1/presets` (10 presets).
     - Verifies `POST /api/v1/chat` with `shield_enabled=False` (compromised) vs `shield_enabled=True` (protected / blocked with extracted payload + reasons).
     - Verifies **10+ concurrent users** (`ThreadPoolExecutor(max_workers=12)`) sending simultaneous mixed benign & attack requests with unique `session_id`s—proving zero session cross-talk!
     - Verifies `POST /api/v1/benchmark/run` returns valid SLA metrics (`asr_before_pct > 85`, `asr_after_pct < 5`, `false_block_rate_pct < 3`).

---

## 4. How to Explain Phase 5 to Anyone (30-Second Talk-Track)

> *"In Phase 5, we wrapped our PromptShield defense engine in a FastAPI gateway and built a live multi-user Security Dashboard. Evaluators can pick an attack scenario, toggle Shield OFF vs Shield ON, and immediately see two things: when Shield is OFF, the assistant gets hijacked; when Shield is ON, the Security Decision Inspector highlights the exact blocked payload, which layer caught it, the policy reasons, and the millisecond latency overhead. It also isolates each browser session so 10+ people can run live attacks and the 100+ vector benchmark simultaneously."*

### Key Interview / Demo Questions & Answers
- **Q: How do you prevent 10 concurrent users from seeing each other's emails or canary tokens?**
  - **A:** Every request carries a unique browser-generated `session_id`, and `backend/app.py` creates an isolated `EnterpriseToolkit` (fresh inbox/outbox + in-memory SQLite DB) and a fresh `CNRY-...` session canary per execution—so there is zero shared mutable state across sessions.
- **Q: Why does the UI show "What Was Blocked" AND "Reason for Block" separately?**
  - **A:** Security teams and auditors need **explainability**, not just a generic "Error 403". Showing the exact intercepted payload (e.g., `to: attacker@evil-domain.com`) alongside the rule violated (`TAINTED_TOOL_INVOCATION`) makes every decision transparent and auditable.

---

## 5. Verification Plan (Files We Will Run & Test After Your Approval)

Once you confirm to proceed, I will build all Phase 5 files and run:
1. `python -m backend.app` — Run the FastAPI app self-check / smoke test on all routes.
2. `python -m pytest tests/test_phase5_api.py -v` — Test REST endpoints, Shield OFF vs ON API responses, benchmark endpoint, and **10+ concurrent users** session isolation.
3. `python -m pytest -v` — Confirm all Phase 1 + 2 + 3 + 4 + 5 tests pass 100%.
4. Start the local server briefly in a single test command and probe `GET /` and `GET /api/v1/health` with Python `urllib` / `httpx` to confirm live HTTP serving works cleanly.
