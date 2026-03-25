"""SQLAlchemy ORM 모델 — recommendations + feedback 테이블."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    Index,
    Integer,
    String,
    Text,
    ForeignKey,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class Recommendation(Base):
    """추천 요청 로그 — 재학습 시 컨텍스트 복원용."""

    __tablename__ = "recommendations"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4,
    )
    user_id: Mapped[int] = mapped_column(Integer, nullable=False)
    model_version: Mapped[str] = mapped_column(String(50), nullable=False)
    user_context: Mapped[dict] = mapped_column(JSONB, nullable=False)
    ucb_scores: Mapped[dict] = mapped_column(JSONB, nullable=False)
    recommended_exercises: Mapped[list[str]] = mapped_column(
        ARRAY(Text), nullable=False,
    )
    session_date: Mapped[str] = mapped_column(String(10), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
    )

    __table_args__ = (
        Index("idx_rec_user", "user_id"),
        Index("idx_rec_created", "created_at"),
    )


class Feedback(Base):
    """유저 피드백 — 재학습 데이터 소스.

    NOTE: worker/db_client.py에도 동일 스키마가 정의되어 있다 (레이어 분리 목적).
    스키마 변경 시 양쪽 모두 수정할 것.
    """

    __tablename__ = "feedback"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4,
    )
    recommendation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("recommendations.id"),
        nullable=False,
    )
    user_id: Mapped[int] = mapped_column(Integer, nullable=False)
    completed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    perceived_rpe: Mapped[float | None] = mapped_column(Float, nullable=True)
    exercises_completed: Mapped[list[str]] = mapped_column(
        ARRAY(Text), nullable=False,
    )
    exercises_skipped: Mapped[list[str]] = mapped_column(
        ARRAY(Text), nullable=False,
    )
    rewards: Mapped[dict] = mapped_column(JSONB, nullable=False)
    used_in_retrain: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
    )

    __table_args__ = (
        Index("idx_fb_retrain", "used_in_retrain", postgresql_where=(~used_in_retrain)),
        Index("idx_fb_created", "created_at"),
    )
