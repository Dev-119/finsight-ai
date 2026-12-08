from typing import Any
from uuid import UUID

from sqlalchemy import select

from app.agents.graph import SPECIALTIES, build_research_graph
from app.db.session import SessionFactory, engine
from app.models.agent_execution import AgentExecution
from app.models.research_job import ResearchJob
from app.models.research_report import ResearchReport


async def process_research_job(job_id: str, attempt: int) -> None:
    try:
        async with SessionFactory() as session:
            job = await session.get(ResearchJob, UUID(job_id))
            if job is None or job.status in {"succeeded", "cancelled"}:
                return
            job.status = "running"
            job.error_message = None
            await session.flush()

            execution_ids: dict[str, str] = {}
            for specialty in SPECIALTIES:
                execution = AgentExecution(
                    job_id=job.id,
                    agent_name=specialty.value,
                    status="pending",
                    attempt=attempt,
                    input_data={"company": job.company, "prompt": job.prompt},
                )
                session.add(execution)
                await session.flush()
                execution_ids[specialty.value] = str(execution.id)
            await session.commit()
            state = {
                "job_id": str(job.id),
                "company": job.company,
                "prompt": job.prompt,
                "execution_ids": execution_ids,
                "findings": [],
            }

        result = await build_research_graph().ainvoke(state)
        report_data: dict[str, Any] = result["report"]

        async with SessionFactory() as session:
            job = await session.get(ResearchJob, UUID(job_id))
            if job is None:
                return
            report = await session.scalar(
                select(ResearchReport).where(ResearchReport.job_id == job.id)
            )
            if report is None:
                report = ResearchReport(job_id=job.id, **report_data)
                session.add(report)
            else:
                for field, value in report_data.items():
                    setattr(report, field, value)
            job.status = "succeeded"
            job.error_message = None
            await session.commit()
    finally:
        # Each retry starts a new event loop, so discard loop-bound pooled connections.
        await engine.dispose()


async def mark_research_job_failed(job_id: str, reason: str) -> None:
    try:
        async with SessionFactory() as session:
            job = await session.get(ResearchJob, UUID(job_id))
            if job is None or job.status in {"succeeded", "cancelled"}:
                return
            job.status = "failed"
            job.error_message = reason[:1000]
            unfinished = await session.scalars(
                select(AgentExecution).where(
                    AgentExecution.job_id == job.id,
                    AgentExecution.status.in_(["pending", "running"]),
                )
            )
            for execution in unfinished:
                execution.status = "failed"
                execution.error_message = reason[:1000]
            await session.commit()
    finally:
        await engine.dispose()
