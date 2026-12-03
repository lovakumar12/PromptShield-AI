@echo off
echo ========================================================
echo   PromptShield | AWS Bedrock Defense Gateway (Local)
echo ========================================================
echo Starting FastAPI + Frontend UI at http://127.0.0.1:8000
start "" http://127.0.0.1:8000
python -m uvicorn backend.app:app --host 127.0.0.1 --port 8000
