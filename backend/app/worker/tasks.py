import asyncio

from app.worker.celery_app import celery_app
from app.worker.service import mark_research_job_failed, process_research_job


@celery_app.task(
    bind=True,
    name="finsight.execute_research_job",
    max_retries=3,
    acks_late=True,
)
def execute_research_job(self, job_id: str) -> None:
    attempt = self.request.retries + 1
    try:
        asyncio.run(process_research_job(job_id, attempt))
    except Exception as exc:
        if self.request.retries < self.max_retries:
            countdown = min(60, 2 ** (self.request.retries + 1))
            raise self.retry(exc=exc, countdown=countdown) from exc
        asyncio.run(mark_research_job_failed(job_id, type(exc).__name__))
        raise
