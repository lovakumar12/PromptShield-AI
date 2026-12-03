"""Windows/cross-platform AWS ECR + App Runner deployer for PromptShield using boto3."""

from __future__ import annotations

import argparse
import base64
import json
import subprocess
import time
from pathlib import Path
from typing import Any

from backend.config import Settings

_ROOT_DIR = Path(__file__).resolve().parent.parent
_IAM_POLICY_PATH = _ROOT_DIR / "deploy" / "iam_policy.json"


def _run_cmd(cmd: list[str], input_text: str | None = None) -> str:
    proc = subprocess.run(
        cmd,
        cwd=str(_ROOT_DIR),
        input=input_text,
        text=True,
        capture_output=True,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(
            f"Command {' '.join(cmd)} failed (code {proc.returncode}): {proc.stderr.strip()}"
        )
    return proc.stdout.strip()


def _create_boto3_session(settings: Settings) -> Any:
    try:
        import boto3  # type: ignore[import-untyped]
    except ImportError as exc:
        raise RuntimeError(
            "boto3 is not installed. Run: python -m pip install boto3"
        ) from exc

    kwargs: dict[str, Any] = {"region_name": settings.aws_region}
    if settings.has_aws_credentials():
        kwargs["aws_access_key_id"] = settings.aws_access_key_id
        kwargs["aws_secret_access_key"] = settings.aws_secret_access_key
        if settings.aws_session_token:
            kwargs["aws_session_token"] = settings.aws_session_token
    return boto3.Session(**kwargs)


def _ensure_ecr_repo(ecr: Any, repo_name: str) -> str:
    try:
        resp = ecr.describe_repositories(repositoryNames=[repo_name])
        return str(resp["repositories"][0]["repositoryUri"])
    except ecr.exceptions.RepositoryNotFoundException:
        resp = ecr.create_repository(
            repositoryName=repo_name,
            imageScanningConfiguration={"scanOnPush": True},
        )
        return str(resp["repository"]["repositoryUri"])


def _ensure_iam_role(
    iam: Any,
    role_name: str,
    service_principal: str,
    managed_policy_arn: str | None = None,
    inline_policy_path: Path | None = None,
) -> str:
    trust_policy = {
        "Version": "2012-10-17",
        "Statement": [
            {
                "Effect": "Allow",
                "Principal": {"Service": service_principal},
                "Action": "sts:AssumeRole",
            }
        ],
    }
    try:
        role_arn = str(iam.get_role(RoleName=role_name)["Role"]["Arn"])
    except iam.exceptions.NoSuchEntityException:
        resp = iam.create_role(
            RoleName=role_name,
            AssumeRolePolicyDocument=json.dumps(trust_policy),
            Description=f"PromptShield automated role for {service_principal}",
        )
        role_arn = str(resp["Role"]["Arn"])
        time.sleep(5)

    if managed_policy_arn:
        iam.attach_role_policy(RoleName=role_name, PolicyArn=managed_policy_arn)
    if inline_policy_path:
        iam.put_role_policy(
            RoleName=role_name,
            PolicyName="PromptShieldBedrockLeastPrivilege",
            PolicyDocument=inline_policy_path.read_text(encoding="utf-8"),
        )
    return role_arn


def deploy(
    service_name: str = "promptshield-gateway",
    ecr_repo: str = "promptshield-ai",
    image_tag: str = "latest",
    use_mock_in_cloud: bool = False,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Build container, push to ECR, configure IAM roles, and deploy App Runner."""
    settings = Settings.from_env()
    if dry_run:
        return {
            "dry_run": True,
            "aws_region": settings.aws_region,
            "has_aws_credentials": settings.has_aws_credentials(),
            "service_name": service_name,
            "ecr_repo": ecr_repo,
            "image_tag": image_tag,
            "iam_policy_exists": _IAM_POLICY_PATH.exists(),
        }

    session = _create_boto3_session(settings)
    sts = session.client("sts")
    identity = sts.get_caller_identity()
    account_id = str(identity["Account"])
    print(f"Authenticated AWS Account: {account_id} ({identity['Arn']})")

    ecr = session.client("ecr")
    repo_uri = _ensure_ecr_repo(ecr, ecr_repo)
    image_uri = f"{repo_uri}:{image_tag}"
    print(f"ECR Repository URI: {repo_uri}")

    auth_data = ecr.get_authorization_token()["authorizationData"][0]
    decoded = base64.b64decode(auth_data["authorizationToken"]).decode("utf-8")
    username, password = decoded.split(":", 1)
    registry = auth_data["proxyEndpoint"]

    _run_cmd(["docker", "login", "--username", username, "--password-stdin", registry], input_text=password)
    _run_cmd(["docker", "build", "-f", "deploy/Dockerfile", "-t", f"{ecr_repo}:{image_tag}", "."])
    _run_cmd(["docker", "tag", f"{ecr_repo}:{image_tag}", image_uri])
    _run_cmd(["docker", "push", image_uri])
    print(f"Pushed image: {image_uri}")

    iam = session.client("iam")
    ecr_access_role_arn = _ensure_iam_role(
        iam,
        role_name="PromptShieldAppRunnerECRAccessRole",
        service_principal="build.apprunner.amazonaws.com",
        managed_policy_arn="arn:aws:iam::aws:policy/service-role/AWSAppRunnerServicePolicyForECRAccess",
    )
    instance_role_arn = _ensure_iam_role(
        iam,
        role_name="PromptShieldAppRunnerInstanceRole",
        service_principal="tasks.apprunner.amazonaws.com",
        inline_policy_path=_IAM_POLICY_PATH,
    )
    print(f"IAM Roles ready: {instance_role_arn}")

    apprunner = session.client("apprunner")
    source_config = {
        "AuthenticationConfiguration": {"AccessRoleArn": ecr_access_role_arn},
        "AutoDeploymentsEnabled": False,
        "ImageRepository": {
            "ImageIdentifier": image_uri,
            "ImageRepositoryType": "ECR",
            "ImageConfiguration": {
                "Port": "8000",
                "RuntimeEnvironmentVariables": {
                    "AWS_REGION": settings.aws_region,
                    "DEFAULT_MODEL_ID": settings.default_model_id,
                    "USE_MOCK_BEDROCK": "true" if use_mock_in_cloud else "false",
                },
            },
        },
    }
    health_check = {
        "Protocol": "HTTP",
        "Path": "/api/v1/health",
        "Interval": 10,
        "Timeout": 5,
        "HealthyThreshold": 1,
        "UnhealthyThreshold": 3,
    }
    instance_config = {
        "Cpu": "1024",
        "Memory": "2048",
        "InstanceRoleArn": instance_role_arn,
    }

    existing_arn: str | None = None
    for svc in apprunner.list_services().get("ServiceSummaryList", []):
        if svc["ServiceName"] == service_name:
            existing_arn = str(svc["ServiceArn"])
            break

    if existing_arn:
        resp = apprunner.update_service(
            ServiceArn=existing_arn,
            SourceConfiguration=source_config,
            InstanceConfiguration=instance_config,
            HealthCheckConfiguration=health_check,
        )
    else:
        resp = apprunner.create_service(
            ServiceName=service_name,
            SourceConfiguration=source_config,
            InstanceConfiguration=instance_config,
            HealthCheckConfiguration=health_check,
        )

    service = resp["Service"]
    return {
        "service_arn": service["ServiceArn"],
        "service_url": f"https://{service['ServiceUrl']}",
        "status": service["Status"],
        "image_uri": image_uri,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Deploy PromptShield to AWS App Runner")
    parser.add_argument("--dry-run", action="store_true", help="Print deployment plan without AWS calls")
    parser.add_argument("--mock-cloud", action="store_true", help="Deploy with USE_MOCK_BEDROCK=true")
    args = parser.parse_args()
    print(json.dumps(deploy(use_mock_in_cloud=args.mock_cloud, dry_run=args.dry_run), indent=2))
