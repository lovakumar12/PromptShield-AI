# PromptShield Automated Deployment Strategy (GitHub CI/CD + AWS ECS Fargate)

## 1. Strategic Objective
Deploy **PromptShield** (FastAPI Defense Gateway + Multi-User Web UI) with:
- **Fully automated CI/CD** on every push to `main` via GitHub Actions (`.github/workflows/ci-cd.yml`).
- **Zero local Docker Desktop requirement** — container images are built cleanly on GitHub's Ubuntu runners and pushed to **Amazon ECR**.
- **Verified AWS compute target** — deploys to **Amazon ECS Fargate** (verified authorized for your AWS account; App Runner and CodeBuild are omitted because IAM lacks `apprunner:*` and `codebuild:*` permissions).
- **Least-privilege security** — container runs as non-root `promptshield` (`deploy/Dockerfile`) using an IAM Task Role (`deploy/iam_policy.json`) with zero hardcoded AWS keys.

---

## 2. End-to-End Automated Pipelines

### Path A: Zero-Local-Docker Cloud Bootstrap (Direct to AWS ECS Fargate)
Used when local Docker is unavailable and GitHub Actions Secrets are not yet configured:
1. Run `python -m deploy.deploy_aws --target ecs --no-docker --mock-cloud`
2. ECS Fargate pulls `public.ecr.aws/docker/library/python:3.12-slim` from Amazon ECR Public.
3. The task bootstraps `main.tar.gz` from GitHub, installs `requirements.txt`, attaches least-privilege `PromptShieldECSTaskRole`, and launches `uvicorn backend.app:app` on port `8000`.

### Path B: GitHub Actions CI/CD (`.github/workflows/ci-cd.yml`)
```
git push origin main
        │
        ▼
[Job 1: CI — ci-test-and-benchmark (Ubuntu)]
  1. Install requirements.txt
  2. Run python -m pytest -v (25 unit & SLA tests)
  3. Run python -m deploy.verify_deploy (Dockerfile, IAM, YAML checks)
  4. Run python -m backend.benchmark.eval_runner (52 Attacks vs 52 Benign)
        │  (Only proceeds if 100% green)
        ▼
[Job 2: CD — cd-deploy-aws-ecs (Ubuntu)]
  1. Authenticate to AWS (secrets.AWS_ACCESS_KEY_ID / AWS_SECRET_ACCESS_KEY)
  2. Ensure Amazon ECR repo `promptshield-ai` exists in `us-east-1`
  3. Build multi-stage Docker image (deploy/Dockerfile) & push :<sha> and :latest
  4. Run `python -m deploy.deploy_aws --target ecs --skip-build --image-uri ...`
     ├── Create/verify CloudWatch Log Group `/ecs/promptshield-gateway`
     ├── Create/verify IAM Execution Role & Least-Privilege Task Role
     ├── Create/verify Security Group `promptshield-gateway-sg` (TCP 8000)
     ├── Register ECS Fargate Task Definition (`512 CPU / 1024 MB`)
     └── Create/update ECS Service `promptshield-gateway-svc` & print live URL
```

---

## 3. Environment & Promotion Stages

| Stage | Purpose | Model Backend | Compute | Trigger |
| :--- | :--- | :--- | :--- | :--- |
| **Local Dev** | Rapid feature dev & unit testing | `MockBedrockClient` (`$0` cost) | `uvicorn` on `127.0.0.1:8000` | `start_local.bat` |
| **CI Gate** | Automated regression + ASR/FBR SLA check | `MockBedrockClient` | GitHub Actions (`ubuntu-latest`) | Every `push` / `PR` to `main` |
| **Cloud Demo (AWS ECS)** | Live multi-user evaluation (10+ users) | Mock or Live Amazon Bedrock (`nova-pro` / `llama3-3-70b`) | Amazon ECS Fargate (`desiredCount=1`) | Automated CD on `push` to `main` |

---

## 4. One-Time Setup Prerequisite (GitHub Secrets)
To let GitHub Actions deploy automatically to your AWS account (`175690104888`, `us-east-1`), add these two secrets once in **GitHub → Settings → Secrets and variables → Actions**:
1. `AWS_ACCESS_KEY_ID`
2. `AWS_SECRET_ACCESS_KEY`

After that one-time setup, every `git push` (or manual **Actions → Run workflow**) builds, tests, benchmarks, pushes to ECR, and updates your live ECS Fargate URL automatically.

---

## 5. Verification, Observability & Rollback
- **Post-Deploy Verification**: Open `http://<PUBLIC_IP>:8000/api/v1/health` (or the main dashboard `http://<PUBLIC_IP>:8000/`) printed in the GitHub Actions job summary.
- **CloudWatch Logs**: Container logs stream automatically to `/ecs/promptshield-gateway`.
- **Instant Rollback**: Every build pushes an immutable `:<github.sha>` tag to ECR; rolling back is a single ECS service update to the previous task definition revision.
