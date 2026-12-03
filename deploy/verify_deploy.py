"""Automated verification script for Phase 6 deployment artifacts and docs."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import yaml

_ROOT_DIR = Path(__file__).resolve().parent.parent
_DEPLOY_DIR = _ROOT_DIR / "deploy"
_DOCS_DIR = _ROOT_DIR / "docs"


def validate_dockerfile(path: Path = _DEPLOY_DIR / "Dockerfile") -> dict[str, Any]:
    """Verify multi-stage build, non-root user, port 8000, and healthcheck."""
    text = path.read_text(encoding="utf-8")
    checks = {
        "exists": path.exists(),
        "multi_stage": text.count("FROM ") >= 2 and "AS builder" in text and "AS runtime" in text,
        "non_root_user": "USER promptshield" in text,
        "exposes_8000": "EXPOSE 8000" in text,
        "has_healthcheck": "HEALTHCHECK" in text and "/api/v1/health" in text,
        "runs_uvicorn": "uvicorn" in text and "backend.app:app" in text,
    }
    if not all(checks.values()):
        failed = [k for k, ok in checks.items() if not ok]
        raise AssertionError(f"Dockerfile failed checks: {failed}")
    return checks


def validate_iam_policy(path: Path = _DEPLOY_DIR / "iam_policy.json") -> dict[str, Any]:
    """Verify least-privilege IAM policy structure and no wildcard admin actions."""
    policy = json.loads(path.read_text(encoding="utf-8"))
    statements = policy.get("Statement", [])
    all_actions: list[str] = []
    for stmt in statements:
        actions = stmt.get("Action", [])
        if isinstance(actions, str):
            actions = [actions]
        all_actions.extend(actions)
        if "*" in actions or "bedrock:*" in actions:
            raise AssertionError(f"Wildcard action prohibited in IAM policy: {actions}")
        resources = stmt.get("Resource", [])
        if isinstance(resources, str):
            resources = [resources]
        if "*" in resources:
            raise AssertionError("Unscoped '*' resource prohibited in least-privilege policy.")

    required = {"bedrock:InvokeModel", "bedrock:ApplyGuardrail"}
    if not required.issubset(set(all_actions)):
        raise AssertionError(f"IAM policy missing required Bedrock actions: {required}")
    return {"statement_count": len(statements), "actions": all_actions}


def validate_apprunner(path: Path = _DEPLOY_DIR / "apprunner.yaml") -> dict[str, Any]:
    """Verify App Runner YAML syntax, port 8000, and healthcheck path."""
    spec = yaml.safe_load(path.read_text(encoding="utf-8"))
    port = spec.get("run", {}).get("network", {}).get("port")
    hc_path = spec.get("healthcheck", {}).get("path")
    if port != 8000 or hc_path != "/api/v1/health":
        raise AssertionError(f"Invalid App Runner spec: port={port}, healthcheck={hc_path}")
    return {"runtime": spec.get("runtime"), "port": port, "healthcheck": hc_path}


def validate_docs_and_script() -> dict[str, Any]:
    """Verify deploy_aws.sh, architecture.md, and demo_guide.md exist and have content."""
    required_files = [
        _DEPLOY_DIR / "deploy_aws.sh",
        _DOCS_DIR / "architecture.md",
        _DOCS_DIR / "demo_guide.md",
    ]
    summary: dict[str, int] = {}
    for fpath in required_files:
        if not fpath.exists():
            raise AssertionError(f"Missing required Phase 6 file: {fpath}")
        content = fpath.read_text(encoding="utf-8")
        if len(content.strip()) < 100:
            raise AssertionError(f"File '{fpath}' appears incomplete.")
        summary[fpath.name] = len(content)
    return summary


def validate_cicd_workflow(
    path: Path = _ROOT_DIR / ".github" / "workflows" / "ci-cd.yml",
) -> dict[str, Any]:
    """Verify GitHub Actions CI/CD workflow YAML syntax and required jobs."""
    workflow = yaml.safe_load(path.read_text(encoding="utf-8"))
    jobs = workflow.get("jobs", {})
    if "ci-test-and-benchmark" not in jobs or "cd-deploy-aws-ecs" not in jobs:
        raise AssertionError("CI/CD workflow missing required CI or CD jobs.")
    return {"jobs": list(jobs.keys())}


def run_all_checks() -> dict[str, Any]:
    """Execute all Phase 6 artifact validations."""
    return {
        "dockerfile": validate_dockerfile(),
        "iam_policy": validate_iam_policy(),
        "apprunner": validate_apprunner(),
        "cicd_workflow": validate_cicd_workflow(),
        "docs_and_script": validate_docs_and_script(),
    }


if __name__ == "__main__":
    results = run_all_checks()
    print("=== PromptShield Phase 6 Deployment Verification ===")
    print(json.dumps(results, indent=2))
