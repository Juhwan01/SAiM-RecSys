"""Pydantic v2 요청/응답 스키마."""

from __future__ import annotations

from typing import Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, Field


# ── 요청 ──


class UserContext(BaseModel):
    """21d 유저 컨텍스트 — ExerciseBanditEngine이 기대하는 필드 그대로."""

    user_id: int
    gender: Literal["M", "F"]
    age: int = Field(ge=10, le=100)
    weight_kg: float = Field(ge=30, le=200)
    body_fat_pct: float = Field(ge=3, le=60)
    cluster_id: int = Field(ge=0, le=5)

    # HM binary
    goal_weight: Literal[0, 1] = 0
    goal_strength: Literal[0, 1] = 0
    goal_health: Literal[0, 1] = 0
    has_injury: Literal[0, 1] = 0
    pain_back: Literal[0, 1] = 0
    pain_knee: Literal[0, 1] = 0
    pain_hip: Literal[0, 1] = 0
    lifestyle_active: Literal[0, 1] = 0

    # BA continuous
    weekly_sessions: float = Field(ge=0, le=14, default=3.0)
    avg_rpe: float = Field(ge=1, le=10, default=5.5)
    effective_volume: float = Field(ge=0, default=50.0)
    completion_rate: float = Field(ge=0, le=1, default=0.5)

    # Split pattern
    split_pattern: Literal[
        "full_body", "2_split", "3_split", "ppl", "4_split"
    ] = "full_body"


class RecommendRequest(BaseModel):
    """POST /api/v1/recommend 요청."""

    user: UserContext
    session_number: int = Field(ge=1, default=1)
    session_date: str = Field(
        pattern=r"^\d{4}-\d{2}-\d{2}$",
        default="2026-01-05",
    )
    seed: int | None = None


# ── 응답 ──


class ExerciseSet(BaseModel):
    """세트 하나."""

    set_no: int
    label: str
    reps: int | None = None
    rpe: float | None = None
    rest_sec: int | None = None
    duration_min: int | None = None


class SessionExercise(BaseModel):
    """세션 내 운동 하나."""

    exercise: str
    exercise_id: str
    order: int
    sets: list[ExerciseSet]
    rest_sec: int


class Session(BaseModel):
    """완전한 운동 세션."""

    session_index: int
    date: str
    completed: bool
    exercises: list[SessionExercise]


class UCBScoreItem(BaseModel):
    """UCB 점수 상위 항목 (디버그/투명성)."""

    exercise_id: str
    score: float


class RecommendResponse(BaseModel):
    """POST /api/v1/recommend 응답."""

    request_id: UUID = Field(default_factory=uuid4)
    model_version: str
    session: Session
    ucb_scores_top10: list[UCBScoreItem]


# ── 운동 대체 ──


class SubstituteCandidateRequest(BaseModel):
    """POST /api/v1/substitute/candidates 요청."""

    user: UserContext
    session: Session
    exercise_id: str


class CandidateItem(BaseModel):
    """대체 후보 운동 하나."""

    exercise_id: str
    name: str
    en: str = ""
    similarity: float
    mechanic: str
    equipment: str
    level: str


class SubstituteCandidateResponse(BaseModel):
    """POST /api/v1/substitute/candidates 응답."""

    original: CandidateItem
    candidates: list[CandidateItem]


class SubstituteApplyRequest(BaseModel):
    """POST /api/v1/substitute/apply 요청."""

    user: UserContext
    session: Session
    original_id: str
    substitute_id: str


class SubstituteApplyResponse(BaseModel):
    """POST /api/v1/substitute/apply 응답."""

    session: Session
