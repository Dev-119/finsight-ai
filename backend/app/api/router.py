from fastapi import APIRouter, Depends

from app.api.routes import auth, documents, health, research_jobs
from app.core.security import require_api_access

api_router = APIRouter()
api_router.include_router(health.router, tags=["system"])
api_router.include_router(auth.router, tags=["authentication"])
api_router.include_router(
    research_jobs.router,
    prefix="/research-jobs",
    tags=["research jobs"],
    dependencies=[Depends(require_api_access)],
)
api_router.include_router(
    documents.router,
    prefix="/documents",
    tags=["documents"],
    dependencies=[Depends(require_api_access)],
)
