# Phase 6 Explained: AWS Cloud Deployment & Live Demo Playbook

## 1. What Are We Trying to Build in Phase 6?

PromptShield already works end-to-end on your laptop: the Bedrock adapter (Phase 1), enterprise tools (Phase 2), 3-tier defense engine (Phase 3), 104-case red-team benchmark (Phase 4), and multi-user web dashboard (Phase 5).

In **Phase 6** (the final phase), we package PromptShield so it is **cloud-ready on AWS** and **rehearsal-ready for a live audience**:
1. **Multi-Stage `Dockerfile`** — Packages Python + FastAPI + Frontend into a small, hardened, non-root production container.
2. **AWS App Runner Spec & Deploy Script** — Automates pushing to Amazon ECR and deploying HTTPS-enabled App Runner instances that scale cleanly for **10+ concurrent demo users**.
3. **Least-Privilege IAM Policy (`iam_policy.json`)** — Follows AWS security best practices by granting the running container **only** Bedrock invocation/guardrail permissions—no admin keys or hardcoded secrets.
4. **Architecture & Live Demo Rehearsal Playbook** — Step-by-step talking points, live attack sequence (`Shield OFF -> Shield ON -> Layer 2 Block -> Benchmark`), and troubleshooting checklist so anyone can present PromptShield smoothly.

---

## 2. How It Works (Simple Analogy & Flow)

Think of Phase 6 like **shipping a finished product in a sealed, tamper-proof shipping container**:
- On your laptop, you run it with `start_local.bat`.
- In AWS, `deploy/Dockerfile` builds a clean Linux container with our FastAPI app + frontend UI.
- **AWS App Runner** (or ECS Fargate) hosts that container behind automatic HTTPS (`https://<app-id>.awsapprunner.com`), gives it a minimal **IAM Execution Role** (`deploy/iam_policy.json`), and routes up to 10+ concurrent evaluators to `/api/v1/chat` without any hardcoded AWS keys in `.env`.

```
[10+ Evaluators' Browsers] ──HTTPS──► [AWS App Runner / ALB]
                                               │
                                               ▼
                                  [Docker Container (Non-Root)]
                                  [uvicorn backend.app:app:8000]
                                               │
                                 (Assumes Least-Privilege IAM Role)
                                               │
                                               ▼
                                      [Amazon Bedrock API]
```

---

## 3. Exact Phase 6 Build Plan (File by File)

### Files to Build in Phase 6
1. **`deploy/Dockerfile`** *(Multi-Stage Production Container)*
   - **Stage 1 (`builder`)**: Installs Python dependencies from `requirements.txt` into an isolated wheel/prefix directory so build tools don't bloat the final image.
   - **Stage 2 (`runtime`)**: Uses `python:3.12-slim`, copies installed packages + `backend/` + `frontend/`, creates a **non-root user (`promptshield`)**, exposes port `8000`, configures a Docker `HEALTHCHECK` against `/api/v1/health`, and launches `uvicorn backend.app:app`.

2. **`deploy/apprunner.yaml`** *(AWS App Runner Service Config)*
   - Configures runtime (`python3` / container port `8000`), startup command, `/api/v1/health` HTTP health check, and safe default environment variables (`AWS_REGION`, `DEFAULT_MODEL_ID`, `USE_MOCK_BEDROCK`).

3. **`deploy/iam_policy.json`** *(Least-Privilege IAM Policy)*
   - Grants strictly scoped permissions for Amazon Bedrock (`bedrock:InvokeModel`, `bedrock:InvokeModelWithResponseStream`, `bedrock:ApplyGuardrail`) on foundation model ARNs + CloudWatch structured log delivery—zero wildcard `*` admin access.

4. **`deploy/deploy_aws.sh`** *(One-Command AWS Deployment Script)*
   - Bash script with clear preflight checks (`aws`, `docker`), builds the Docker image, pushes to Amazon ECR, and deploys/updates an AWS App Runner service.

5. **`docs/architecture.md`** & **`docs/demo_guide.md`** *(Architecture Reference & Live Rehearsal Guide)*
   - `docs/architecture.md`: Full technical reference covering the 3-tier defense pipeline, session isolation model, Bedrock Converse integration, and security threat model.
   - `docs/demo_guide.md`: Exact 5-minute live presentation script (Scene 1: Benign Query → Scene 2: Shield OFF Email Hijack → Scene 3: Shield ON Protection & Layer 2 Inspector → Scene 4: Live 104-Case Benchmark Scorecard + FAQ answers).

6. **`deploy/verify_deploy.py`** & **`tests/test_phase6_deploy.py`**
   - Runs automated checks verifying:
     - `deploy/Dockerfile` uses multi-stage build, non-root `USER`, `EXPOSE 8000`, and `HEALTHCHECK`.
     - `deploy/iam_policy.json` is valid JSON, has no `Action: "*"` or `Resource: "*"` admin wildcards on Bedrock calls, and includes `bedrock:InvokeModel`.
     - `deploy/apprunner.yaml`, `deploy/deploy_aws.sh`, `docs/architecture.md`, and `docs/demo_guide.md` exist and pass structural validation.

---

## 4. How to Explain Phase 6 to Anyone (30-Second Talk-Track)

> *"In Phase 6, we made PromptShield production-ready for AWS. We packaged the entire FastAPI gateway and web dashboard into a multi-stage, non-root Docker container, added an AWS App Runner deployment pipeline, and locked down permissions using a least-privilege IAM policy that only allows invoking Amazon Bedrock models—with no hardcoded keys. We also wrote a step-by-step live demo playbook so anyone can walk stakeholders through Shield OFF vs Shield ON and the 104-case red-team benchmark in five minutes."*

### Key Interview / Demo Questions & Answers
- **Q: Why use a multi-stage Dockerfile and a non-root user?**
  - **A:** Multi-stage builds keep the production image small and free of compiler/pip caches, while running as a non-root user limits blast radius inside the container—standard enterprise container hardening.
- **Q: How does the app authenticate to Amazon Bedrock in AWS without `.env` keys?**
  - **A:** In AWS App Runner or ECS Fargate, the container assumes an **IAM Instance/Task Role** attached with `deploy/iam_policy.json`, so `boto3` obtains short-lived credentials automatically via AWS IAM.

---

## 5. Verification Plan (Files We Will Run & Test After Your Approval)

Once you confirm to proceed, I will build all Phase 6 files and run:
1. `python -m deploy.verify_deploy` — Validate Dockerfile hardening, IAM policy JSON least-privilege rules, App Runner spec, and documentation completeness.
2. `python -m pytest tests/test_phase6_deploy.py -v` — Run Phase 6 deployment & security-config unit tests.
3. `python -m pytest -v` — Run the complete **Phase 1–6** test suite to confirm 100% pass across the entire repository.
