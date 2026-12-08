from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db_session
from app.models.research_job import ResearchJob
from app.models.research_report import ResearchReport
from app.schemas.research_job import ResearchJobCreate, ResearchJobRead, ResearchReportRead
from app.worker.tasks import execute_research_job

router = APIRouter()
DatabaseSession = Annotated[AsyncSession, Depends(get_db_session)]


@router.post("", response_model=ResearchJobRead, status_code=status.HTTP_202_ACCEPTED)
async def create_research_job(
    payload: ResearchJobCreate,
    session: DatabaseSession,
) -> ResearchJob:
    job = ResearchJob(company=payload.company, prompt=payload.prompt)
    session.add(job)
    await session.commit()
    await session.refresh(job)
    try:
        execute_research_job.delay(str(job.id))
    except Exception as exc:
        job.status = "failed"
        job.error_message = (
            "The research worker could not be reached. Confirm Redis and worker status."
        )
        await session.commit()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Unable to schedule the research job.",
        ) from exc
    return job


@router.get("", response_model=list[ResearchJobRead])
async def list_research_jobs(
    session: DatabaseSession,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> list[ResearchJob]:
    result = await session.scalars(
        select(ResearchJob).order_by(ResearchJob.created_at.desc()).limit(limit).offset(offset)
    )
    return list(result.all())


@router.get("/{job_id}", response_model=ResearchJobRead)
async def get_research_job(
    job_id: UUID,
    session: DatabaseSession,
) -> ResearchJob:
    job = await session.get(ResearchJob, job_id)
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Research job not found.")
    return job


@router.get("/{job_id}/report", response_model=ResearchReportRead)
async def get_research_report(
    job_id: UUID,
    session: DatabaseSession,
) -> ResearchReport:
    job = await session.get(ResearchJob, job_id)
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Research job not found.")
    report = await session.scalar(
        select(ResearchReport).where(ResearchReport.job_id == job_id)
    )
    if report is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Research report not ready."
        )
    return report
