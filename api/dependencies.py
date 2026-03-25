"""FastAPI 의존성 주입 — 엔진, 설정, DB 세션 등을 라우터에 제공한다."""

from __future__ import annotations

from collections.abc import AsyncGenerator

from fastapi import Depends, HTTPException, Request, Security
from fastapi.security import APIKeyHeader
from sqlalchemy.ext.asyncio import AsyncSession

from api.config import Settings
from model.serving.engine_base import BaseEngine

_api_key_header = APIKeyHeader(name="X-Admin-API-Key", auto_error=False)


def get_settings(request: Request) -> Settings:
    """app.state.settings에서 Settings 인스턴스를 반환한다.

    lifespan에서 생성된 단일 인스턴스를 사용하므로
    hot-reload 시 model_version 변경이 모든 라우터에 즉시 반영된다.
    """
    return request.app.state.settings


async def require_admin_key(
    request: Request,
    api_key: str | None = Security(_api_key_header),
) -> None:
    """Admin 엔드포인트 API key 검증. 빈 문자열이면 인증 스킵 (개발 모드)."""
    settings = request.app.state.settings
    if not settings.admin_api_key:
        return
    if api_key != settings.admin_api_key:
        raise HTTPException(403, "Invalid or missing admin API key")


def get_engine(request: Request) -> BaseEngine:
    """lifespan에서 로드한 추천 엔진을 반환."""
    return request.app.state.engine


def get_redis(request: Request):
    """lifespan에서 연결한 Redis 클라이언트를 반환."""
    return request.app.state.redis


async def get_db_session(request: Request) -> AsyncGenerator[AsyncSession]:
    """요청 스코프 DB 세션. DB 미설정 시 None."""
    session_factory = getattr(request.app.state, "db_session_factory", None)
    if session_factory is None:
        yield None
        return
    async with session_factory() as session:
        yield session
