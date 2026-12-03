# PromptShield-AI

Enterprise-grade **3-Tier Indirect Prompt Injection Defense Gateway** for **Amazon Bedrock** and tool-calling LLM assistants.

## Key Capabilities
- **Layer 1 (`backend/defenses/input_scanner.py`)**: Direct override/jailbreak/Base64 detection, `<untrusted_data>` XML quarantine with breakout escaping, and cryptographic session canary tokens (`CNRY-...`).
- **Layer 2 (`backend/defenses/tool_gatekeeper.py`)**: Session taint tracking, `@company.com` email domain whitelisting, read-only SQL validation, SSRF URL blocking, and explainable policy reports.
- **Layer 3 (`backend/defenses/output_scanner.py`)**: Canary leak interception and Markdown/HTML image exfiltration blocking.
- **Red-Team Benchmark (`backend/benchmark/eval_runner.py`)**: Automated evaluation across **52 attacks** vs **52 benign queries** measuring ASR Before/After, False Block Rate, and per-layer latency overhead.
- **Multi-User Showcase UI (`frontend/`)**: FastAPI gateway + interactive dashboard for side-by-side **Shield OFF vs Shield ON** inspection.

## Quickstart (Local)
```powershell
python -m uvicorn backend.app:app --host 127.0.0.1 --port 8000
```
Or double-click `start_local.bat` and open http://127.0.0.1:8000.

## Run Tests
```powershell
python -m pytest -v
```

## Documentation
- [ROADMAP.md](ROADMAP.md)
- [Architecture Reference](docs/architecture.md)
- [Live Demo Rehearsal Guide](docs/demo_guide.md)
- Per-phase walkthroughs: `docs/phase_1_explained.md` through `docs/phase_6_explained.md`
