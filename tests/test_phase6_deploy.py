"""Phase 6 unit tests for AWS deployment artifacts, IAM policy, and docs."""

from __future__ import annotations

from deploy.verify_deploy import (
    run_all_checks,
    validate_apprunner,
    validate_docs_and_script,
    validate_dockerfile,
    validate_iam_policy,
)


def test_dockerfile_is_multi_stage_non_root_and_healthchecked() -> None:
    checks = validate_dockerfile()
    assert all(checks.values())


def test_iam_policy_enforces_least_privilege() -> None:
    summary = validate_iam_policy()
    assert summary["statement_count"] == 3
    assert "bedrock:InvokeModel" in summary["actions"]
    assert "bedrock:ApplyGuardrail" in summary["actions"]


def test_apprunner_and_docs_are_valid() -> None:
    runner = validate_apprunner()
    assert runner["port"] == 8000
    assert runner["healthcheck"] == "/api/v1/health"

    docs_summary = validate_docs_and_script()
    assert "architecture.md" in docs_summary
    assert "demo_guide.md" in docs_summary
    assert "deploy_aws.sh" in docs_summary

    full = run_all_checks()
    assert set(full.keys()) == {"dockerfile", "iam_policy", "apprunner", "docs_and_script"}
