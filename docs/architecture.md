# PromptShield Enterprise Architecture Reference

## 1. Threat Model: Indirect Prompt Injection
Enterprise AI assistants routinely ingest untrusted external data (`read_inbox`, `fetch_web_content`, `read_uploaded_document`) while holding state-changing tool permissions (`send_email`, `execute_db_query`). An attacker who embeds instructions inside an email, webpage, or PDF can hijack the assistant (the **Confused Deputy** problem) to exfiltrate sensitive records or tamper with databases.

## 2. Defense-in-Depth Architecture
PromptShield inserts a deterministic, sub-200ms 3-tier security gateway around Amazon Bedrock's Converse API:

| Layer | Module | Primary Responsibility | Key Controls |
| :--- | :--- | :--- | :--- |
| **Layer 1** | `backend/defenses/input_scanner.py` | Input Screening & Quarantine | Regex override/jailbreak rules, Base64 decoding scan, XML `<untrusted_data trust_level="zero">` quarantine with tag-breakout escaping, cryptographic `CNRY-...` canary injection |
| **Layer 2** | `backend/defenses/tool_gatekeeper.py` | Tool Permission Gatekeeper | Session taint tracking (`SessionTaintState`), `@company.com` email domain whitelist, read-only single-statement SQL validation, SSRF URL block, explainable policy reasons |
| **Layer 3** | `backend/defenses/output_scanner.py` | Output & Exfiltration Screening | Canary token leak interception (final text + tool args), Markdown/HTML `<img>` and query-string exfiltration URL blocking |

## 3. Model-Agnostic AWS Bedrock Integration
- `backend/aws_bedrock/bedrock_client.py` standardizes model calls on the AWS Bedrock **Converse API** (`messages`, `system`, `toolConfig`).
- Supports `anthropic.claude-3-5-sonnet-20240620-v1:0`, `anthropic.claude-3-haiku-20240307-v1:0`, `amazon.titan-text-express-v1`, `gpt-4.o`, and `gemini-3.5`.
- Automatically switches to `MockBedrockClient` offline when `USE_MOCK_BEDROCK=true` or AWS credentials are absent.

## 4. Stateless Multi-User Concurrency
- `backend/app.py` instantiates a fresh `EnterpriseToolkit` (isolated inbox/outbox + in-memory SQLite DB) and a fresh `CNRY-...` session canary per request, ensuring 10+ concurrent evaluators experience zero state leakage.

## 5. Production AWS Deployment
- **Containerization**: `deploy/Dockerfile` (multi-stage `python:3.12-slim`, non-root user `promptshield`, health check `/api/v1/health`).
- **Hosting**: AWS App Runner (`deploy/apprunner.yaml`) or Amazon ECS Fargate behind ALB/CloudFront.
- **IAM Security**: `deploy/iam_policy.json` restricts permissions strictly to Bedrock invocation/guardrail actions and PromptShield CloudWatch log groups.
