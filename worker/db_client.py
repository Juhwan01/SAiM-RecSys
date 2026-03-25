"""Worker 전용 DB 클라이언트 — api/ 코드에 의존하지 않는다.

NOTE: _Feedback 클래스는 api/db/models.py의 Feedback과 동일한 스키마를
의도적으로 중복 정의한다. Worker ↔ API 레이어 간 결합을 제거하기 위함이며,
테이블 스키마 변경 시 양쪽 모두 수정해야 한다.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from typing import Any

from sqlalchemy import Boolean, DateTime, Float, Integer, String, Text, ForeignKey, Index, select, update
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

logger = logging.getLogger(__name__)


class _Base(DeclarativeBase):
    pass


class _Feedback(_Base):
    """피드백 테이블 매핑 (worker 전용, api.db.models와 동일 스키마)."""

    __tablename__ = "feedback"
    __table_args__ = {"extend_existing": True}

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    recommendation_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    user_id: Mapped[int] = mapped_column(Integer, nullable=False)
    completed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    perceived_rpe: Mapped[float | None] = mapped_column(Float, nullable=True)
    exercises_completed: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False)
    exercises_skipped: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False)
    rewards: Mapped[dict] = mapped_column(JSONB, nullable=False)
    used_in_retrain: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


def fetch_feedback_sync(db_url: str) -> list[dict]:
    """동기 wrapper: DB에서 미사용 피드백을 조회하고 used 마킹한다."""
    if not db_url:
        return []

    async def _fetch() -> list[dict]:
        engine = create_async_engine(db_url, echo=False)
        factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
        try:
            async with factory() as session:
                stmt = (
                    select(_Feedback)
                    .where(_Feedback.used_in_retrain.is_(False))
                    .order_by(_Feedback.id)
                    .limit(10000)
                )
                result = await session.execute(stmt)
                rows = list(result.scalars().all())

                if rows:
                    stmt_update = (
                        update(_Feedback)
                        .where(_Feedback.id.in_([r.id for r in rows]))
                        .values(used_in_retrain=True)
                    )
                    await session.execute(stmt_update)
                    await session.commit()

                return [{"user_id": r.user_id, "rewards": r.rewards} for r in rows]
        finally:
            await engine.dispose()

    return asyncio.run(_fetch())
