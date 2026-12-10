# FinSight AI

A multi-agent financial research platform. This repository starts with a local-first development environment; external data providers and credentials are intentionally configured through environment variables.

## Stack

- Backend: Python 3.12+, FastAPI, Pydantic v2, SQLAlchemy, Alembic, LangGraph
- Frontend: React, TypeScript, Vite, Tailwind CSS, Recharts, TanStack Query
- Services: PostgreSQL with pgvector, Redis, Celery
- CI: GitHub Actions

## Quick start

1. Copy `.env.example` to `.env`, replace the SEC contact placeholder with your contact email, add an Alpha Vantage API key for historical stock data, and add an OpenAI API key if you want web research and model analysis.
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

Research jobs are dispatched through Celery and coordinated by a LangGraph fan-out workflow with financial, market, news, competitor, and risk specialists. Findings are checked against returned source URLs before they enter the report, and agent attempts and results are persisted. SEC filings and Alpha Vantage daily data are available through their configured connectors; specialists without a source for their domain report that limitation. When `OPENAI_API_KEY` is configured, each specialist may use one hosted web search for source-linked claims. Web search and model tokens can incur OpenAI API charges; one research job can issue up to five specialist requests.

## Phase 3: primary financial source

The financial specialist uses SEC EDGAR company facts for recognized SEC filer names or tickers. Annual and quarterly filing values retain SEC filing URLs and period-end metadata; common ratios and cash-flow metrics are calculated in Python. SEC requests use the configured `SEC_USER_AGENT` contact string. Companies without SEC filings, including most non-U.S. listings, need another financial provider or the configured OpenAI web-search path.

## Phase 4: research dashboard

The React workspace connects to the research-job API, creates research runs, refreshes job status, keeps a recent-job list, and displays completed reports with source links and deterministic metric tables. Vite proxies `/api` requests to the local FastAPI server during development. Start the frontend with `cd frontend && pnpm install && pnpm dev` after starting the API, Redis, and worker.

## Phase 5: historical market analysis

The market specialist resolves company names or symbols with Alpha Vantage and retrieves the latest 100 daily OHLCV observations when `ALPHA_VANTAGE_API_KEY` is set. It calculates 1-day, 1-week, 1-month, and 3-month historical returns, 20-day annualized volatility, and maximum drawdown in Python. The report includes a price history chart, source link, provider symbol, and as-of date. These are raw as-traded daily closes; they are historical, not real-time, and are not adjusted for dividends or stock splits. Alpha Vantage free keys provide 100 daily observations; full history and adjusted series require premium access. Symbol coverage and regional exchange suffixes depend on Alpha Vantage's symbol search.

## Phase 6: PDF library and RAG

Upload selectable-text PDFs to the Reference library for an exact company name. PDFs are limited to 10 MB, 200 pages, and 400 text chunks. Pages are embedded with OpenAI `text-embedding-3-small` and persisted with pgvector; research retrieves up to five company-matched passages using reciprocal-rank fusion of vector similarity and PostgreSQL full-text search. Retrieved passages cite the original PDF and page. Scanned PDFs need OCR first. Upload and retrieval require `OPENAI_API_KEY` and may incur embedding charges; indexing token counts are stored per PDF. Set `PUBLIC_API_BASE_URL` to the deployed API base so report citations link back to uploaded files.

## Phase 7: global financial statements

For companies without SEC XBRL records, the financial specialist can use Alpha Vantage's symbol search and annual/quarterly income statement, balance sheet, and cash-flow endpoints when `ALPHA_VANTAGE_API_KEY` is configured. SEC remains the first source for its filers; Alpha Vantage provides a regional fallback. Growth and return metrics use matched fiscal periods, and all calculations remain deterministic. Availability and request limits depend on the provider plan.

## Phase 8: evidence verification and retries

The report pipeline recomputes financial and market metric sets from their cited source data and drops mismatches. When narrative claims exist, a separate structured verifier checks that the cited records support each claim; unsupported or unverified claims are omitted. A compact evidence-quality score is added to the report. Transient network, rate-limit, and upstream server errors are retried with bounded backoff. Independent claim verification adds one model request per report with claims and may incur API charges.

## Phase 9: access control and usage visibility

Set `API_AUTH_TOKEN` (generate with `openssl rand -hex 32`) to protect research and document endpoints; the frontend exchanges it for a 12-hour HTTP-only, same-site session cookie. `APP_ENV=production` requires a 32-character token and rejects wildcard host/CORS settings. Configure `ALLOWED_HOSTS` and `CORS_ORIGINS` for the deployed host and serve the frontend and API from the same site. Optional LangSmith tracing is enabled with `LANGSMITH_TRACING=true` and `LANGSMITH_API_KEY`. Reports and document records show provider token usage; dollar cost is not estimated because prices and plans vary.

## Phase 10: deployment and delivery

The repository includes non-root backend and frontend images, a same-site Nginx API proxy, a one-shot migration service, and Compose services for the API, worker, PostgreSQL, Redis, and UI. The GitHub Actions workflow builds the backend and frontend and builds both container images on pushes and pull requests. No cloud account or deployment credentials are stored in the repository.

For a single Linux VM, install Docker Engine and the Compose plugin, clone this repository, copy `.env.example` to `.env`, and set unique random `POSTGRES_PASSWORD`, `REDIS_PASSWORD`, and `API_AUTH_TOKEN` values. Keep database and Redis passwords URL-safe (letters and numbers) unless you URL-encode them in `DATABASE_URL` and `REDIS_URL`. Set `APP_ENV=production`, `ALLOWED_HOSTS` to the public hostname, `CORS_ORIGINS` to the site origin, and `PUBLIC_API_BASE_URL` to `https://your-host/api/v1`. Configure provider keys as needed. Then run `docker compose --profile app up -d --build`. Compose runs Alembic migrations before the API starts; check `docker compose ps` and `docker compose logs api worker` for service status.

Only the web port is exposed by the application stack. PostgreSQL and Redis ports bind to loopback for local administration; leave `DB_BIND_ADDRESS=127.0.0.1`. Put a TLS reverse proxy or managed HTTPS load balancer in front of port 8080, restrict inbound firewall access to HTTPS, and set `WEB_PORT` if another local port is needed. Back up the `postgres_data` volume and protect `.env` with owner-only read permissions. For managed databases, replace the Compose database endpoints and disable the bundled database services. Deployments with multiple API replicas should run migrations once as a release step before rolling out the new version.

## Repository layout

- `backend/`: API and agent system
- `frontend/`: React application
- `infra/`: local service configuration
- `.github/workflows/`: CI

## Configuration

See `.env.example`. Never commit `.env`, API keys, or provider credentials. Financial data must retain source and as-of metadata; historical data must not be presented as real-time data.
