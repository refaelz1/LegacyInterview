# Render Deployment Guide

## Runtime

The current application is the FastAPI backend in `backend/app.py` with the React/Vite frontend built into the same Docker image. The Render Blueprint uses `Dockerfile`; the container installs `requirements-api.txt`, builds the frontend, and starts Uvicorn. It does not deploy the legacy Gradio `app.py` entry point.

Create or update the Render service from `render.yaml`. The health check uses `/health`. Render provides `PORT`; do not set a fixed port in the Blueprint.

## Environment

Configure these values as Render environment variables or secrets. Never put their values in this file or in frontend code.

- `OAUTH_CLIENT_ID` and `OAUTH_CLIENT_SECRET` enable Hugging Face OAuth.
- `GOOGLE_OAUTH_CLIENT_ID` and `GOOGLE_OAUTH_CLIENT_SECRET` enable Google OAuth.
- `OPENAI_API_KEY` is optional when students supply their own session key; `LLM_PROVIDER` selects the configured provider.
- `SUPABASE_URL` and `SUPABASE_SECRET_KEY` enable persistent rounds, submissions, progress, and quotas.
- `COURSE_ID`, `COURSE_INSTRUCTOR_IDENTITIES`, and `COURSE_APPROVED_REPOSITORIES` configure course mode and are optional for standalone use.

Set each OAuth provider's callback URL to the deployed service's `/auth/callback` or `/auth/google/callback` endpoint, as appropriate. Set `OAUTH_REDIRECT_BASE_URL` when the provider callback cannot be inferred from the request.

## Local Checks

Run the documented Python and frontend test commands in `SYSTEM_VERIFICATION.md`. A local Docker build can be checked with:

```powershell
docker build -t legacy-code-challenge .
```

Docker and local tests do not verify live OAuth callbacks, Render secrets, or the applied Supabase schema. Verify those separately in the deployed service.
