from fastapi import APIRouter

from app.api.routes import documents, health, research_jobs

api_router = APIRouter()
api_router.include_router(health.router, tags=["system"])
api_router.include_router(research_jobs.router, prefix="/research-jobs", tags=["research jobs"])
api_router.include_router(documents.router, prefix="/documents", tags=["documents"])
