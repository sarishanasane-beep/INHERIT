"""Versioned /api/v1 API router."""

from __future__ import annotations

from fastapi import APIRouter

from backend.app.api.v1.core_routes import router as core_router
from backend.app.api.v1.github_routes import router as github_router
from backend.app.api.v1.knowledge_handover_routes import router as knowledge_handover_router
from backend.app.api.v1.workspace_routes import router as workspace_router

api_v1_router = APIRouter(prefix="/api/v1")
api_v1_router.include_router(core_router)
api_v1_router.include_router(workspace_router)
api_v1_router.include_router(knowledge_handover_router)
api_v1_router.include_router(github_router)
