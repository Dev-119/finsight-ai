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
4. Apply the database schema and start the API: `cd backend && source .venv/bin/activate && alembic upgrade head && uvicorn app.main:app --reload`.
5. In another terminal, start the research worker: `cd backend && source .venv/bin/activate && celery -A app.worker.celery_app:celery_app worker -Q finsight.research -l INFO`.
6. Frontend (once dependencies are installed): `cd frontend && pnpm install && pnpm dev`.

API liveness endpoint: http://localhost:8000/api/v1/health; dependency readiness: http://localhost:8000/api/v1/ready.

## Phase 1: backend foundation

Phase 1 provides environment-backed settings, async PostgreSQL and Redis connections, dependency health checks, Alembic migrations, and persistent research job, agent execution, and report records. The research-job API can create, list, and retrieve jobs. Asynchronous execution is described in Phase 2.

Create a job with `POST /api/v1/research-jobs`, for example:

```json
{
  "company": "Reliance Industries",
  "prompt": "Analyze the last three financial years and identify major risks."
}
```

## Phase 2: agent orchestration

Research jobs are dispatched through Celery and coordinated by a LangGraph fan-out workflow with financial, market, news, competitor, and risk specialists. Findings are checked against returned source URLs before they enter the report, and agent attempts and results are persisted. When `OPENAI_API_KEY` is configured, each specialist can perform one hosted web search and produce source-linked claims. Without it, the specialists mark their sections unavailable. Web search and model tokens can incur OpenAI API charges; one research job can issue up to five specialist requests.

## Repository layout

- `backend/`: API and agent system
- `frontend/`: React application
- `infra/`: local service configuration
- `.github/workflows/`: CI

## Configuration

See `.env.example`. Never commit `.env`, API keys, or provider credentials. Financial data must retain source and as-of metadata; historical data must not be presented as real-time data.
