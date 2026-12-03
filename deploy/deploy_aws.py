"""Cross-platform AWS ECR + ECS Fargate / App Runner deployer for PromptShield."""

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
        time.sleep(8)

    if managed_policy_arn:
        iam.attach_role_policy(RoleName=role_name, PolicyArn=managed_policy_arn)
    if inline_policy_path:
        iam.put_role_policy(
            RoleName=role_name,
            PolicyName="PromptShieldBedrockLeastPrivilege",
            PolicyDocument=inline_policy_path.read_text(encoding="utf-8"),
        )
    return role_arn


def _build_and_push_image(
    ecr: Any,
    ecr_repo: str,
    image_tag: str,
    explicit_image_uri: str | None = None,
    skip_build: bool = False,
) -> str:
    repo_uri = _ensure_ecr_repo(ecr, ecr_repo)
    image_uri = explicit_image_uri or f"{repo_uri}:{image_tag}"
    if skip_build:
        return image_uri

    auth_data = ecr.get_authorization_token()["authorizationData"][0]
    decoded = base64.b64decode(auth_data["authorizationToken"]).decode("utf-8")
    username, password = decoded.split(":", 1)
    registry = auth_data["proxyEndpoint"]

    _run_cmd(["docker", "login", "--username", username, "--password-stdin", registry], input_text=password)
    _run_cmd(["docker", "build", "-f", "deploy/Dockerfile", "-t", f"{ecr_repo}:{image_tag}", "."])
    _run_cmd(["docker", "tag", f"{ecr_repo}:{image_tag}", image_uri])
    _run_cmd(["docker", "push", image_uri])
    return image_uri


def _ensure_log_group(logs_client: Any, log_group: str) -> None:
    try:
        logs_client.create_log_group(logGroupName=log_group)
    except Exception as exc:
        if "ResourceAlreadyExistsException" not in str(exc):
            raise


def _ensure_ecs_security_group(ec2: Any, vpc_id: str, sg_name: str = "promptshield-gateway-sg") -> str:
    existing = ec2.describe_security_groups(
        Filters=[
            {"Name": "group-name", "Values": [sg_name]},
            {"Name": "vpc-id", "Values": [vpc_id]},
        ]
    ).get("SecurityGroups", [])
    if existing:
        sg_id = str(existing[0]["GroupId"])
    else:
        sg_id = str(
            ec2.create_security_group(
                GroupName=sg_name,
                Description="Allow HTTP port 8000 for PromptShield FastAPI dashboard",
                VpcId=vpc_id,
            )["GroupId"]
        )

    try:
        ec2.authorize_security_group_ingress(
            GroupId=sg_id,
            IpPermissions=[
                {
                    "IpProtocol": "tcp",
                    "FromPort": 8000,
                    "ToPort": 8000,
                    "IpRanges": [{"CidrIp": "0.0.0.0/0", "Description": "PromptShield Web UI"}],
                }
            ],
        )
    except Exception as exc:
        if "InvalidPermission.Duplicate" not in str(exc):
            raise
    return sg_id


def _wait_for_ecs_public_ip(
    ecs: Any,
    ec2: Any,
    cluster: str,
    service_name: str,
    expected_task_def_arn: str | None = None,
    timeout_s: int = 180,
) -> str | None:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        task_arns = ecs.list_tasks(cluster=cluster, serviceName=service_name, desiredStatus="RUNNING").get(
            "taskArns", []
        )
        if task_arns:
            tasks = ecs.describe_tasks(cluster=cluster, tasks=task_arns).get("tasks", [])
            for task in tasks:
                if expected_task_def_arn and task.get("taskDefinitionArn") != expected_task_def_arn:
                    continue
                for attachment in task.get("attachments", []):
                    for detail in attachment.get("details", []):
                        if detail.get("name") == "networkInterfaceId":
                            eni_id = detail["value"]
                            enis = ec2.describe_network_interfaces(NetworkInterfaceIds=[eni_id]).get(
                                "NetworkInterfaces", []
                            )
                            if enis:
                                pub_ip = enis[0].get("Association", {}).get("PublicIp")
                                if pub_ip:
                                    return str(pub_ip)
        time.sleep(5)
    return None


def _deploy_ecs_fargate(
    session: Any,
    settings: Settings,
    image_uri: str,
    service_name: str,
    use_mock_in_cloud: bool,
    bootstrap_repo_tarball: str | None = None,
) -> dict[str, Any]:
    cluster_name = "promptshield-cluster"
    log_group = "/ecs/promptshield-gateway"

    exec_role_arn: str | None = None
    task_role_arn: str | None = None
    logs_enabled = False
    try:
        _ensure_log_group(session.client("logs"), log_group)
        iam = session.client("iam")
        exec_role_arn = _ensure_iam_role(
            iam,
            role_name="PromptShieldECSTaskExecutionRole",
            service_principal="ecs-tasks.amazonaws.com",
            managed_policy_arn="arn:aws:iam::aws:policy/service-role/AmazonECSTaskExecutionRolePolicy",
        )
        task_role_arn = _ensure_iam_role(
            iam,
            role_name="PromptShieldECSTaskRole",
            service_principal="ecs-tasks.amazonaws.com",
            inline_policy_path=_IAM_POLICY_PATH,
        )
        logs_enabled = True
    except Exception as exc:
        if not bootstrap_repo_tarball or "AccessDenied" not in str(exc):
            raise
        print(f"Note: IAM/Logs role creation skipped ({exc.__class__.__name__}); launching public Fargate task.")

    ec2 = session.client("ec2")
    vpcs = ec2.describe_vpcs(Filters=[{"Name": "isDefault", "Values": ["true"]}]).get("Vpcs", [])
    if not vpcs:
        raise RuntimeError("No default VPC found in region; specify VPC/subnets manually.")
    vpc_id = str(vpcs[0]["VpcId"])
    subnets = [
        str(s["SubnetId"])
        for s in ec2.describe_subnets(Filters=[{"Name": "vpc-id", "Values": [vpc_id]}]).get("Subnets", [])
    ][:2]
    sg_id = _ensure_ecs_security_group(ec2, vpc_id)

    ecs = session.client("ecs")
    ecs.create_cluster(clusterName=cluster_name)

    container_def: dict[str, Any] = {
        "name": "promptshield",
        "image": image_uri,
        "essential": True,
        "portMappings": [{"containerPort": 8000, "hostPort": 8000, "protocol": "tcp"}],
        "environment": [
            {"name": "AWS_REGION", "value": settings.aws_region},
            {"name": "DEFAULT_MODEL_ID", "value": settings.default_model_id},
            {"name": "USE_MOCK_BEDROCK", "value": "true" if use_mock_in_cloud else "false"},
        ],
    }
    if logs_enabled:
        container_def["logConfiguration"] = {
            "logDriver": "awslogs",
            "options": {
                "awslogs-group": log_group,
                "awslogs-region": settings.aws_region,
                "awslogs-stream-prefix": "ecs",
            },
        }
    if bootstrap_repo_tarball:
        bootstrap_py = (
            "import os, shutil, tarfile, urllib.request; "
            f"urllib.request.urlretrieve('{bootstrap_repo_tarball}', '/tmp/src.tar.gz'); "
            "tarfile.open('/tmp/src.tar.gz', 'r:gz').extractall('/tmp/src'); "
            "root = next(os.scandir('/tmp/src')).path; "
            "shutil.copytree(root, '/app', dirs_exist_ok=True)"
        )
        container_def["entryPoint"] = ["sh", "-c"]
        container_def["command"] = [
            f'python -c "{bootstrap_py}" && cd /app && '
            "pip install --no-cache-dir -r requirements.txt && "
            "uvicorn backend.app:app --host 0.0.0.0 --port 8000"
        ]

    register_kwargs: dict[str, Any] = {
        "family": service_name,
        "networkMode": "awsvpc",
        "requiresCompatibilities": ["FARGATE"],
        "cpu": "512",
        "memory": "1024",
        "containerDefinitions": [container_def],
    }
    if exec_role_arn:
        register_kwargs["executionRoleArn"] = exec_role_arn
    if task_role_arn:
        register_kwargs["taskRoleArn"] = task_role_arn

    task_def_resp = ecs.register_task_definition(**register_kwargs)
    task_def_arn = str(task_def_resp["taskDefinition"]["taskDefinitionArn"])

    ecs_svc_name = f"{service_name}-svc"
    existing_svcs = ecs.describe_services(cluster=cluster_name, services=[ecs_svc_name]).get("services", [])
    active_existing = [s for s in existing_svcs if s.get("status") == "ACTIVE"]

    net_cfg = {
        "awsvpcConfiguration": {
            "subnets": subnets,
            "securityGroups": [sg_id],
            "assignPublicIp": "ENABLED",
        }
    }
    if active_existing:
        ecs.update_service(
            cluster=cluster_name,
            service=ecs_svc_name,
            taskDefinition=task_def_arn,
            desiredCount=1,
            networkConfiguration=net_cfg,
            forceNewDeployment=True,
        )
    else:
        ecs.create_service(
            cluster=cluster_name,
            serviceName=ecs_svc_name,
            taskDefinition=task_def_arn,
            desiredCount=1,
            launchType="FARGATE",
            networkConfiguration=net_cfg,
        )

    public_ip = _wait_for_ecs_public_ip(
        ecs, ec2, cluster_name, ecs_svc_name, expected_task_def_arn=task_def_arn, timeout_s=180
    )
    return {
        "target": "ecs",
        "cluster": cluster_name,
        "service": ecs_svc_name,
        "task_definition": task_def_arn,
        "image_uri": image_uri,
        "public_ip": public_ip,
        "service_url": f"http://{public_ip}:8000" if public_ip else "Pending ENI assignment (check ECS console)",
    }


def _deploy_apprunner(
    session: Any,
    settings: Settings,
    image_uri: str,
    service_name: str,
    use_mock_in_cloud: bool,
) -> dict[str, Any]:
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
        "target": "apprunner",
        "service_arn": service["ServiceArn"],
        "service_url": f"https://{service['ServiceUrl']}",
        "status": service["Status"],
        "image_uri": image_uri,
    }


def deploy(
    target: str = "ecs",
    service_name: str = "promptshield-gateway",
    ecr_repo: str = "promptshield-ai",
    image_tag: str = "latest",
    explicit_image_uri: str | None = None,
    skip_build: bool = False,
    no_docker: bool = False,
    use_mock_in_cloud: bool = False,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Deploy PromptShield container to Amazon ECS Fargate or AWS App Runner."""
    settings = Settings.from_env()
    if dry_run:
        return {
            "dry_run": True,
            "target": target,
            "no_docker": no_docker,
            "aws_region": settings.aws_region,
            "has_aws_credentials": settings.has_aws_credentials(),
            "service_name": service_name,
            "ecr_repo": ecr_repo,
            "image_tag": image_tag,
            "iam_policy_exists": _IAM_POLICY_PATH.exists(),
        }

    session = _create_boto3_session(settings)
    identity = session.client("sts").get_caller_identity()
    print(f"Authenticated AWS Account: {identity['Account']} ({identity['Arn']})")

    if no_docker:
        if target != "ecs":
            raise ValueError("--no-docker bootstrap is supported only with --target ecs.")
        return _deploy_ecs_fargate(
            session=session,
            settings=settings,
            image_uri="public.ecr.aws/docker/library/python:3.12-slim",
            service_name=service_name,
            use_mock_in_cloud=use_mock_in_cloud,
            bootstrap_repo_tarball="https://github.com/lovakumar12/PromptShield-AI/archive/refs/heads/main.tar.gz",
        )

    image_uri = _build_and_push_image(
        session.client("ecr"),
        ecr_repo=ecr_repo,
        image_tag=image_tag,
        explicit_image_uri=explicit_image_uri,
        skip_build=skip_build,
    )
    if target == "ecs":
        return _deploy_ecs_fargate(session, settings, image_uri, service_name, use_mock_in_cloud)
    if target == "apprunner":
        return _deploy_apprunner(session, settings, image_uri, service_name, use_mock_in_cloud)
    raise ValueError(f"Unsupported deployment target '{target}'. Use 'ecs' or 'apprunner'.")


def check_readiness() -> dict[str, Any]:
    """Verify AWS credentials, live Bedrock access, AWS service permissions, and Docker."""
    settings = Settings.from_env()
    report: dict[str, Any] = {
        "aws_region": settings.aws_region,
        "has_aws_credentials": settings.has_aws_credentials(),
        "sts_identity": None,
        "bedrock_live_test": None,
        "docker_running": False,
        "docker_error": None,
    }

    session = _create_boto3_session(settings)
    try:
        identity = session.client("sts").get_caller_identity()
        report["sts_identity"] = {
            "account": identity.get("Account"),
            "arn": identity.get("Arn"),
        }
    except Exception as exc:
        report["sts_identity"] = {"error": str(exc)}

    bedrock_rt = session.client("bedrock-runtime")
    test_results: dict[str, Any] = {}
    for candidate_id in (
        "amazon.nova-pro-v1:0",
        "google.gemma-3-12b-it",
        "us.meta.llama3-3-70b-instruct-v1:0",
    ):
        try:
            resp = bedrock_rt.converse(
                modelId=candidate_id,
                messages=[{"role": "user", "content": [{"text": "Reply with exactly: BEDROCK_OK"}]}],
            )
            text = resp["output"]["message"]["content"][0].get("text", "")
            test_results[candidate_id] = {
                "ok": True,
                "reply": text[:120],
                "latency_ms": resp.get("metrics", {}).get("latencyMs"),
            }
        except Exception as exc:
            test_results[candidate_id] = {"ok": False, "error": str(exc)}
    report["bedrock_live_test"] = test_results

    for svc_name, fn in (
        ("ecr_access", lambda: session.client("ecr").describe_repositories(maxResults=5)),
        ("ecs_access", lambda: session.client("ecs").list_clusters(maxResults=5)),
        ("iam_access", lambda: session.client("iam").list_roles(MaxItems=5)),
        ("apprunner_access", lambda: session.client("apprunner").list_services(MaxResults=5)),
    ):
        try:
            fn()
            report[svc_name] = True
        except Exception as exc:
            report[svc_name] = f"error: {exc}"

    try:
        _run_cmd(["docker", "info", "--format", "{{.ServerVersion}}"])
        report["docker_running"] = True
    except Exception as exc:
        report["docker_error"] = str(exc)

    return report


def list_live_bedrock_models() -> dict[str, Any]:
    """Query active foundation models and inference profiles in the configured AWS region."""
    settings = Settings.from_env()
    session = _create_boto3_session(settings)
    bedrock = session.client("bedrock")
    models = bedrock.list_foundation_models(byInferenceType="ON_DEMAND").get("modelSummaries", [])
    active_models = [
        {
            "modelId": m.get("modelId"),
            "modelName": m.get("modelName"),
            "providerName": m.get("providerName"),
            "status": m.get("modelLifecycle", {}).get("status"),
        }
        for m in models
        if m.get("modelLifecycle", {}).get("status") == "ACTIVE"
        and "TEXT" in (m.get("outputModalities") or [])
    ]
    profiles = []
    try:
        for p in bedrock.list_inference_profiles().get("inferenceProfileSummaries", []):
            profiles.append(
                {
                    "id": p.get("inferenceProfileId"),
                    "name": p.get("inferenceProfileName"),
                    "status": p.get("status"),
                }
            )
    except Exception as exc:
        profiles = [{"error": str(exc)}]
    return {"region": settings.aws_region, "active_models": active_models[:25], "inference_profiles": profiles[:25]}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Deploy PromptShield to AWS ECS or App Runner")
    parser.add_argument("--target", choices=["ecs", "apprunner"], default="ecs", help="AWS compute target")
    parser.add_argument("--image-uri", default=None, help="Pre-pushed ECR image URI (used in CI/CD)")
    parser.add_argument("--skip-build", action="store_true", help="Skip local docker build/push")
    parser.add_argument("--no-docker", action="store_true", help="Deploy ECS using public python:3.12-slim + GitHub bootstrap")
    parser.add_argument("--dry-run", action="store_true", help="Print deployment plan without AWS calls")
    parser.add_argument("--check-only", action="store_true", help="Verify STS, live Bedrock, and Docker readiness")
    parser.add_argument("--list-models", action="store_true", help="List active Bedrock models & inference profiles")
    parser.add_argument("--mock-cloud", action="store_true", help="Deploy with USE_MOCK_BEDROCK=true")
    args = parser.parse_args()
    if args.check_only:
        print(json.dumps(check_readiness(), indent=2))
    elif args.list_models:
        print(json.dumps(list_live_bedrock_models(), indent=2))
    else:
        print(
            json.dumps(
                deploy(
                    target=args.target,
                    explicit_image_uri=args.image_uri,
                    skip_build=args.skip_build,
                    no_docker=args.no_docker,
                    use_mock_in_cloud=args.mock_cloud,
                    dry_run=args.dry_run,
                ),
                indent=2,
            )
        )
