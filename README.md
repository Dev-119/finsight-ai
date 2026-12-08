# FinSight AI

A multi-agent financial research platform. This repository starts with a local-first development environment; external data providers and credentials are intentionally configured through environment variables.

## Stack

- Backend: Python 3.12+, FastAPI, Pydantic v2, SQLAlchemy, Alembic, LangGraph
- Frontend: React, TypeScript, Vite, Tailwind CSS, Recharts, TanStack Query
- Services: PostgreSQL with pgvector, Redis, Celery
- CI: GitHub Actions

## Quick start

1. Copy `.env.example` to `.env` and add an OpenAI API key if you want to enable model-backed research.
2. If Docker Desktop is installed under your user account, add its bundled CLI to this shell: `export PATH="$HOME/Applications/Docker.app/Contents/Resources/bin:$PATH"`.
3. Start infrastructure: `docker compose up -d postgres redis`.
4. Backend: `cd backend && python3 -m venv .venv && source .venv/bin/activate && pip install -e '.[dev]' && alembic upgrade head && uvicorn app.main:app --reload`.
5. Frontend (once dependencies are installed): `cd frontend && pnpm install && pnpm dev`.

API liveness endpoint: http://localhost:8000/api/v1/health; dependency readiness: http://localhost:8000/api/v1/ready.

## Phase 1: backend foundation

Phase 1 provides environment-backed settings, async PostgreSQL and Redis connections, dependency health checks, Alembic migrations, and persistent research job, agent execution, and report records. The research-job API can create, list, and retrieve queued jobs. A background worker and agent orchestration are later phases, so new jobs remain queued until that execution layer is added.

Create a job with `POST /api/v1/research-jobs`, for example:

```json
{
  "company": "Reliance Industries",
  "prompt": "Analyze the last three financial years and identify major risks."
}
```

## Repository layout

- `backend/`: API and agent system
- `frontend/`: React application
- `infra/`: local service configuration
- `.github/workflows/`: CI

## Configuration

See `.env.example`. Never commit `.env`, API keys, or provider credentials. Financial data must retain source and as-of metadata; historical data must not be presented as real-time data.
