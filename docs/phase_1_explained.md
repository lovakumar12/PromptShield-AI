# Phase 1 Explained: Project Skeleton & AWS Bedrock Client Setup

## 1. What Are We Trying to Build in Phase 1?

Think of **PromptShield** like an airport security checkpoint for an AI assistant.

Before we can build the security scanners (Phase 3) or the enterprise email/database tools (Phase 2), we first need:
1. **A clean project skeleton and settings system** — so the app knows which region, credentials, and AI model to use.
2. **A single, unified "AI Brain Connector" (Bedrock Client Adapter)** — so the rest of our app can talk to **any** supported model (`Claude 3.5 Sonnet`, `Claude 3 Haiku`, `Amazon Titan`, `GPT-4o`, `Gemini 3.5`) using **one consistent message format**.
3. **An Offline Mock Simulator** — so you can build, demo, and test PromptShield on your laptop **with zero AWS account or billing needed**, and seamlessly switch to real AWS Bedrock whenever AWS credentials are provided.

---

## 2. How It Works (Simple Analogy & Flow)

Imagine a universal power adapter:
- Your laptop (PromptShield backend) always sends requests in **one standard format** (the Amazon Bedrock **Converse API** style: `messages`, `system`, `tools`).
- If **AWS credentials are present** (and mock mode is off) and `boto3` is available, the adapter plugs into **real AWS Bedrock** (`bedrock-runtime.converse(...)`).
- If **AWS credentials are missing** (or `USE_MOCK_BEDROCK=true`), the adapter automatically switches to the **Local Mock Simulator**, which mimics realistic LLM replies and tool calls (`read_inbox`, `send_email`, etc.) locally in milliseconds.

```
[PromptShield Backend]
        │
        ▼  (Unified Converse Request: model_id, system, messages, tools)
[BedrockClientAdapter]  ──(backend/aws_bedrock/bedrock_client.py)
        │
        ├──► Real AWS Bedrock (boto3 `converse`)  [when AWS keys exist & mock is OFF]
        │
        └──► MockBedrockClient                    [when testing offline / no AWS keys]
             (backend/aws_bedrock/mock_client.py)
```

---

## 3. Exact Phase 1 Build Plan (File by File)

### Already Created (Environment Setup)
- `requirements.txt` — Lists the Python dependencies (`fastapi`, `uvicorn`, `boto3`, `pydantic`, `pydantic-settings`, `python-dotenv`, `pytest`, `httpx`).
- `.env.example` — Template showing required environment variables (`AWS_REGION`, `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_SESSION_TOKEN`, `DEFAULT_MODEL_ID`, `USE_MOCK_BEDROCK`).

### Files to Build in Phase 1
1. **`backend/__init__.py`**
   - Marks `backend/` as a Python package so imports like `from backend.config import settings` work cleanly.

2. **`backend/config.py`**
   - Loads environment variables (`.env` / OS environment):
     - `AWS_REGION` (default: `us-east-1`)
     - `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_SESSION_TOKEN`
     - `DEFAULT_MODEL_ID` (default: `anthropic.claude-3-5-sonnet-20240620-v1:0`)
     - `USE_MOCK_BEDROCK`
   - Defines the **Model Registry** (`SUPPORTED_MODELS`) for all 5 roadmap models:
     - `anthropic.claude-3-5-sonnet-20240620-v1:0`
     - `anthropic.claude-3-haiku-20240307-v1:0`
     - `amazon.titan-text-express-v1`
     - `gpt-4.o`
     - `gemini-3.5`
   - Includes a helper `has_aws_credentials()` and `should_use_mock()` so the app knows automatically whether to use live AWS or local mock mode.
   - Includes a `__main__` smoke-test block so running `python -m backend.config` prints the active configuration safely (masking secret keys!).

3. **`backend/aws_bedrock/__init__.py`**
   - Exposes `BedrockClient`, `MockBedrockClient`, and unified response/request models cleanly.

4. **`backend/aws_bedrock/mock_client.py`**
   - Implements `MockBedrockClient` returning responses in the **exact same structure** as AWS Bedrock's Converse API (`output.message.content`, `stopReason`, `usage`, `metrics.latencyMs`).
   - Simulates realistic model behaviors:
     - Normal Q&A responses.
     - Tool-use requests (e.g., if the user asks to summarize emails, it returns a `toolUse` block for `read_inbox`).
     - Simulated prompt-injection susceptibility when unprotected text contains hidden commands (crucial for demonstrating Shield OFF vs Shield ON in later phases!).
   - Includes a `__main__` block so `python -m backend.aws_bedrock.mock_client` runs a live offline demo.

5. **`backend/aws_bedrock/bedrock_client.py`**
   - Implements `BedrockClient`, the unified adapter used by the entire PromptShield project:
     - Validates that the requested `model_id` is in `SUPPORTED_MODELS` (or maps friendly aliases).
     - Routes live Bedrock models through `boto3.client("bedrock-runtime", ...).converse(...)` when live AWS credentials + `boto3` are configured.
     - Gracefully falls back to `MockBedrockClient` when `USE_MOCK_BEDROCK=true`, when AWS credentials are missing, or when `boto3` is not installed locally (while clearly reporting `mode: "mock"` vs `"aws_bedrock"` in the response metadata).
     - Supports `gpt-4.o` and `gemini-3.5` in the unified adapter interface (simulated via mock offline or routed cleanly with clear provider metadata).
   - Includes a `__main__` block so `python -m backend.aws_bedrock.bedrock_client` tests model invocation across supported models.

6. **`tests/test_phase1_bedrock.py`**
   - Automated `pytest` suite verifying:
     - All environment config defaults and credential masking.
     - All 5 supported model IDs are registered and selectable.
     - `MockBedrockClient` returns valid Converse-style responses (both text and `toolUse`).
     - `BedrockClient` automatically falls back to mock mode when AWS credentials are absent, and builds a live `boto3` client when mocked credentials/client are injected.
     - Unsupported model IDs raise a clear `ValueError`.

---

## 4. How to Explain Phase 1 to Anyone (30-Second Talk-Track)

> *"In Phase 1, we built the foundation and AI model adapter for PromptShield. Instead of hardcoding our security engine to a single AI provider, we created a unified Bedrock Converse adapter that supports Claude 3.5 Sonnet, Claude 3 Haiku, Amazon Titan, GPT-4o, and Gemini 3.5 through one standard interface. It also includes an automatic Offline Mock Simulator: if AWS credentials aren't configured, it runs locally without cloud costs, and as soon as you plug in AWS IAM credentials, the exact same code talks directly to Amazon Bedrock."*

### Key Interview / Demo Questions & Answers
- **Q: Why use the AWS Bedrock Converse API instead of model-specific APIs?**
  - **A:** Every model normally expects a different JSON payload. Bedrock's Converse API gives us **one standard format** for messages, system prompts, and tool calls across Claude, Titan, and others—making our security layers model-agnostic.
- **Q: Why build a Mock Bedrock Client?**
  - **A:** It lets us develop, unit-test, and run 50+ red-team benchmarks locally in milliseconds without burning cloud credits or needing internet/AWS access, while keeping the exact same response schema as live AWS Bedrock.
- **Q: Is `boto3` required right now to test locally?**
  - **A:** In our local offline mode, `BedrockClient` works even if `boto3` isn't installed yet on the machine, and automatically uses `boto3` (`bedrock-runtime`) as soon as `boto3` + AWS credentials are present.

---

## 5. Verification Plan (Files We Will Run & Test After Your Approval)

Once you tell me to proceed, I will build all Phase 1 `.py` files and then run and show the output of every single one:
1. `python -m backend.config` — Verify config loading, model registry, and masked credential status.
2. `python -m backend.aws_bedrock.mock_client` — Verify offline mock Converse responses (normal + tool call).
3. `python -m backend.aws_bedrock.bedrock_client` — Verify unified adapter across all 5 supported models.
4. `python -m pytest tests/test_phase1_bedrock.py -v` — Run all Phase 1 unit tests and confirm 100% pass.
