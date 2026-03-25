"""POST /api/v1/substitute — 운동 대체 후보 조회 + 적용."""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, Request
import numpy as np

from api.dependencies import get_engine
from api.monitoring import SUBSTITUTE_APPLY_TOTAL
from api.rate_limit import limiter
from api.schemas import (
    CandidateItem,
    Session,
    SubstituteApplyRequest,
    SubstituteApplyResponse,
    SubstituteCandidateRequest,
    SubstituteCandidateResponse,
)
from model.serving.engine_base import BaseEngine
from model.serving.exercise_substitutor import ExerciseSubstitutor
from model.serving.workout_planner import WorkoutPlanner, _resolve_goal, _resolve_age_group

router = APIRouter(prefix="/api/v1", tags=["substitute"])

logger = logging.getLogger(__name__)


def _get_substitutor(engine: BaseEngine) -> ExerciseSubstitutor:
    """엔진에서 카탈로그를 꺼내 ExerciseSubstitutor를 생성한다."""
    return ExerciseSubstitutor(
        exercise_catalog=engine.exercise_catalog,
        injury_rules=engine.injury_rules,
    )


@router.post("/substitute/candidates", response_model=SubstituteCandidateResponse)
@limiter.limit("60/minute")
async def substitute_candidates(
    request: Request,
    body: SubstituteCandidateRequest,
    engine: BaseEngine = Depends(get_engine),
) -> SubstituteCandidateResponse:
    """대체 운동 후보 목록을 유사도 순으로 반환한다."""
    sub = _get_substitutor(engine)

    exercise_by_id = {e["id"]: e for e in engine.exercise_catalog}
    original = exercise_by_id.get(body.exercise_id)
    if original is None:
        raise HTTPException(404, f"Exercise {body.exercise_id} not found")

    session_ids = [ex.exercise_id for ex in body.session.exercises]
    user_dict = body.user.model_dump()
    cluster_id = int(user_dict.get("cluster_id", 0))
    cb = engine.cluster_behavior.get(cluster_id, {})

    candidates = sub.find_candidates(
        exercise_id=body.exercise_id,
        session_exercise_ids=session_ids,
        user=user_dict,
        cluster_behavior=cb,
    )

    original_item = CandidateItem(
        exercise_id=original["id"],
        name=original["name"],
        en=original.get("en", ""),
        similarity=1.0,
        mechanic=original.get("mechanic", "isolation"),
        equipment=original.get("equipment", ""),
        level=original.get("level", "beginner"),
    )

    return SubstituteCandidateResponse(
        original=original_item,
        candidates=[CandidateItem(**c) for c in candidates],
    )


@router.post("/substitute/apply", response_model=SubstituteApplyResponse)
@limiter.limit("60/minute")
async def substitute_apply(
    request: Request,
    body: SubstituteApplyRequest,
    engine: BaseEngine = Depends(get_engine),
) -> SubstituteApplyResponse:
    """세션 내 운동을 대체하고 세트/렙을 재계산한 새 세션을 반환한다."""
    exercise_by_id = {e["id"]: e for e in engine.exercise_catalog}
    substitute = exercise_by_id.get(body.substitute_id)
    if substitute is None:
        raise HTTPException(404, f"Substitute exercise {body.substitute_id} not found")

    # 원본 운동이 세션에 있는지 확인
    original_idx = None
    for i, ex in enumerate(body.session.exercises):
        if ex.exercise_id == body.original_id:
            original_idx = i
            break

    if original_idx is None:
        raise HTTPException(400, f"Exercise {body.original_id} not found in session")

    user_dict = body.user.model_dump()
    goal = _resolve_goal(user_dict)
    age_band = _resolve_age_group(user_dict)

    from model.shared.utils import get_injury_parts
    injury_parts = set(get_injury_parts(user_dict))

    rng = np.random.default_rng()

    sets_out, rest_sec = WorkoutPlanner.build_sets_for_exercise(
        exercise=substitute,
        goal=goal,
        age_band=age_band,
        injury_parts=injury_parts,
        soft_warn=engine.planner.soft_warn,
        rng=rng,
    )

    # 세션 복제 (불변성)
    exercises = list(body.session.exercises)
    from api.schemas import SessionExercise, ExerciseSet

    new_exercise = SessionExercise(
        exercise=substitute["name"],
        exercise_id=substitute["id"],
        order=exercises[original_idx].order,
        sets=[ExerciseSet(**s) for s in sets_out],
        rest_sec=rest_sec,
    )
    exercises[original_idx] = new_exercise

    # 순서 재정렬 (compound→isolation, 대근육→소근육)
    exercises_with_catalog = []
    for ex in exercises:
        cat = exercise_by_id.get(ex.exercise_id, {})
        exercises_with_catalog.append((ex, cat))

    exercises_with_catalog.sort(
        key=lambda pair: WorkoutPlanner._exercise_order_key(pair[1])
    )

    reordered = [
        ex.model_copy(update={"order": idx})
        for idx, (ex, _) in enumerate(exercises_with_catalog, start=1)
    ]

    new_session = Session(
        session_index=body.session.session_index,
        date=body.session.date,
        completed=body.session.completed,
        exercises=reordered,
    )

    SUBSTITUTE_APPLY_TOTAL.inc()
    return SubstituteApplyResponse(session=new_session)
