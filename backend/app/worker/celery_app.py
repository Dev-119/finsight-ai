from celery import Celery

from app.core.config import settings

celery_app = Celery(
    "finsight",
    broker=settings.redis_url,
    backend=settings.redis_url,
    include=["app.worker.tasks"],
)
celery_app.conf.update(
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    task_default_queue="finsight.research",
    task_routes={"finsight.execute_research_job": {"queue": "finsight.research"}},
)
