#!/usr/bin/env bash
set -euo pipefail

# One-command AWS ECR + App Runner deployment script for PromptShield
AWS_REGION="${AWS_REGION:-us-east-1}"
APP_NAME="${APP_NAME:-promptshield-gateway}"
ECR_REPO="${ECR_REPO:-promptshield-ai}"
IMAGE_TAG="${IMAGE_TAG:-latest}"

echo "=== PromptShield AWS Deployment ==="
echo "Region: ${AWS_REGION} | App: ${APP_NAME} | ECR Repo: ${ECR_REPO}"

for cmd in aws docker; do
  if ! command -v "${cmd}" >/dev/null 2>&1; then
    echo "ERROR: Required CLI '${cmd}' not found in PATH." >&2
    exit 1
  fi
done

ACCOUNT_ID="$(aws sts get-caller-identity --query Account --output text)"
ECR_URI="${ACCOUNT_ID}.dkr.ecr.${AWS_REGION}.amazonaws.com/${ECR_REPO}:${IMAGE_TAG}"

echo "[1/4] Ensuring ECR repository exists..."
aws ecr describe-repositories --repository-names "${ECR_REPO}" --region "${AWS_REGION}" >/dev/null 2>&1 \
  || aws ecr create-repository --repository-name "${ECR_REPO}" --region "${AWS_REGION}" >/dev/null

echo "[2/4] Authenticating Docker to Amazon ECR..."
aws ecr get-login-password --region "${AWS_REGION}" \
  | docker login --username AWS --password-stdin "${ACCOUNT_ID}.dkr.ecr.${AWS_REGION}.amazonaws.com"

echo "[3/4] Building and pushing multi-stage Docker image..."
docker build -f deploy/Dockerfile -t "${ECR_REPO}:${IMAGE_TAG}" .
docker tag "${ECR_REPO}:${IMAGE_TAG}" "${ECR_URI}"
docker push "${ECR_URI}"

echo "[4/4] Image pushed: ${ECR_URI}"
echo "Next: Attach deploy/iam_policy.json to your App Runner Instance Role and point App Runner to ${ECR_URI} (port 8000, health check /api/v1/health)."
