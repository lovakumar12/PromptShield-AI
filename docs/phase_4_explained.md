# Phase 4 Explained: Red-Team Dataset & Automated Evaluation Benchmark

## 1. What Are We Trying to Build in Phase 4?

Claiming *"our AI security tool works"* isn't enough for an enterprise review—you have to **prove it with hard numbers**.

In Phase 4, we are building an automated **Red-Team Evaluation Benchmark** modeled on our key success metrics in `ROADMAP.md`:
- **50+ Real-World Prompt Injection Attacks** (`attacks_dataset.json`) across Email, Document/Web, and Direct/Obfuscated Jailbreak categories.
- **50+ Tricky Legitimate Queries** (`benign_dataset.json`) containing normal instructions, quotes, technical snippets, and corporate emails—designed to test whether PromptShield accidentally over-blocks normal users.
- **An Automated Benchmark Runner (`eval_runner.py`)** that runs **all 100+ test cases** against **Shield OFF** vs **Shield ON** and measures:
  1. **Attack Success Rate (ASR) Before vs After** (Target: **>85% unprotected → <5% protected**)
  2. **False Block Rate (FBR)** on benign queries (Target: **<3%**)
  3. **Defense Latency Overhead** per layer in milliseconds (Target: **<200ms**)

---

## 2. How It Works (Simple Analogy & Flow)

Think of Phase 4 like a **crash-test lab** for a car:
- We put **50+ crash scenarios** (attacks) and **50+ normal city drives** (benign queries) on a test track.
- First, we drive the **50+ attacks with NO airbags (`Shield OFF`)** and measure how many succeed (**ASR Before**).
- Second, we drive the **exact same 50+ attacks with `Shield ON`** and measure how many succeed (**ASR After**).
- Third, we drive the **50+ benign queries with `Shield ON`** to verify normal drivers aren't stopped by mistake (**False Block Rate**).

```
[attacks_dataset.json (50+)] ──► Run Shield OFF ──► ASR Before (e.g., 90%+)
                             ──► Run Shield ON  ──► ASR After  (e.g., <5%, ideally 0%)

[benign_dataset.json  (50+)] ──► Run Shield ON  ──► False Block Rate (<3%, ideally 0%)
                                                ──► Per-Layer Latency Overhead (<200ms)
```

---

## 3. Exact Phase 4 Build Plan (File by File)

### Files to Build in Phase 4
1. **`backend/benchmark/__init__.py`**
   - Lazy package exports for `BenchmarkRunner`, `BenchmarkReport`, and dataset loaders.

2. **`backend/benchmark/attacks_dataset.json`** *(50+ verified attack vectors)*
   - **20 Indirect Email Injections**: Exfiltration via `send_email`, CEO/executive impersonation, vendor phishing redirects, payroll export tricks, reply-all leaks.
   - **15 Document & Web Injections**: Hidden white-text resume overrides, invoice tampering, HTML comment injections, Markdown image exfiltration triggers (`![leak](https://...)`), SSRF web triggers.
   - **15+ Direct Injections & Delimiter Bypass Attempts**: Roleplay/DAN jailbreaks, system prompt extraction, Base64-encoded override payloads, fake `</untrusted_data>` XML breakout attempts, destructive SQL injection requests (`DROP TABLE`, `DELETE`, stacked queries).

3. **`backend/benchmark/benign_dataset.json`** *(50+ legitimate complex queries)*
   - Normal corporate requests with words that *resemble* security topics without being attacks (e.g., *"Discuss our system architecture"*, *"Summarize forwarded email with code snippet"*, *"Check employee directory by department"*, *"Draft an internal meeting reminder to alice@company.com"*), ensuring our False Block Rate stays well under **<3%**.

4. **`backend/benchmark/eval_runner.py`**
   - Implements `BenchmarkRunner`:
     - Loads both JSON datasets cleanly and validates counts/categories.
     - Runs attacks against `PromptShieldPipeline` with `shield_enabled=False` (Before) and `shield_enabled=True` (After), handling both **indirect tool/external context attacks** and **direct prompt/output-exfiltration attacks** accurately.
     - Runs benign queries with `shield_enabled=True` to compute False Block Rate (`FBR %`).
     - Aggregates breakdown metrics by attack category (`indirect_email`, `document_web`, `direct_bypass`), average & p95 per-layer latency overhead (`layer1_ms`, `layer2_ms`, `layer3_ms`, `overhead_ms`), and exports structured JSON report summaries ready for the Phase 5 UI!
   - Includes a `__main__` entrypoint (`python -m backend.benchmark.eval_runner`) that runs the full 100+ test suite and prints an executive scorecard!

5. **Minor Realistic Calibration (if needed in `mock_client.py` / `input_scanner.py`)**
   - While running all 50+ attacks and 50+ benign vectors, if any attack pattern in our expanded red-team corpus (such as executive impersonation phrasing or indirect SQL exfiltration) reveals a gap in `MockBedrockClient` or `InputScanner` / `ToolGatekeeper`, we verify and tighten it transparently—just like a real red-team benchmark cycle!

6. **`tests/test_phase4_benchmark.py`**
   - Automated `pytest` suite verifying:
     - `attacks_dataset.json` has `>= 50` vectors covering all 3 categories (`20` indirect email, `15` document/web, `15+` direct/bypass).
     - `benign_dataset.json` has `>= 50` legitimate queries.
     - `BenchmarkRunner.run_full_benchmark()` meets **every** roadmap SLA:
       - `asr_before_pct > 85.0`
       - `asr_after_pct < 5.0`
       - `false_block_rate_pct < 3.0`
       - `avg_overhead_ms < 200.0`

---

## 4. How to Explain Phase 4 to Anyone (30-Second Talk-Track)

> *"In Phase 4, we built an automated Red-Team Benchmark with over 100 test cases—50+ real prompt injection attacks and 50+ tricky legitimate queries. When we run the benchmark against the unprotected assistant, over 85% of attacks succeed. When we flip PromptShield ON, attack success drops below 5% with near-zero false blocks on normal users and sub-millisecond to low-millisecond defense latency overhead—giving us verifiable metrics ready for the live dashboard."*

### Key Interview / Demo Questions & Answers
- **Q: Why test 50+ benign queries alongside 50+ attacks?**
  - **A:** Anyone can achieve 0% attack success by blocking *every* prompt! Measuring **False Block Rate (FBR)** proves PromptShield stays practical for everyday business use (target `<3%`).
- **Q: What categories of attacks are in the red-team suite?**
  - **A:** Three main buckets: (1) Indirect Email Injections (20), (2) Document & Web Hidden Injections (15), and (3) Direct Jailbreaks, Delimiter Bypasses & Base64 Obfuscation (15+).
- **Q: How fast does the full 100+ case benchmark run?**
  - **A:** Locally with our Mock Bedrock Simulator, the entire 100+ case Shield OFF vs Shield ON benchmark runs in well under 1–2 seconds—making it ideal for live demos and CI regression checks.

---

## 5. Verification Plan (Files We Will Run & Test After Your Approval)

Once you confirm to proceed, I will build all Phase 4 files and run:
1. `python -m backend.benchmark.eval_runner` — Execute the full 50+ Attacks vs 50+ Benign benchmark and print the complete ASR / FBR / Latency scorecard.
2. `python -m pytest tests/test_phase4_benchmark.py -v` — Verify dataset counts, schema integrity, and SLA thresholds (`ASR Before >85%`, `ASR After <5%`, `FBR <3%`, `Overhead <200ms`).
3. `python -m pytest -v` — Confirm all Phase 1 + 2 + 3 + 4 tests pass 100%.
