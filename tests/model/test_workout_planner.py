"""WorkoutPlanner 단위 테스트 — 세션 조립 로직 검증."""

from __future__ import annotations

import json

import numpy as np
import pytest

from model.serving.workout_planner import (
    SET_PRESCRIPTION,
    WorkoutPlanner,
    _resolve_age_group,
    _resolve_goal,
)


# ── 최소 카탈로그 fixtures ──


@pytest.fixture
def mini_catalog():
    """테스트용 최소 운동 카탈로그."""
    return [
        {
            "id": "EX01", "name": "백스쿼트", "en": "Barbell Back Squat",
            "category": "strength", "muscle_group": "legs",
            "primary_muscles": ["quadriceps", "glutes"],
            "equipment": "barbell", "level": "intermediate",
            "mechanic": "compound", "force": "push",
        },
        {
            "id": "EX02", "name": "레그프레스", "en": "Leg Press",
            "category": "strength", "muscle_group": "legs",
            "primary_muscles": ["quadriceps"],
            "equipment": "machine", "level": "beginner",
            "mechanic": "compound", "force": "push",
        },
        {
            "id": "EX03", "name": "레그컬", "en": "Leg Curl",
            "category": "strength", "muscle_group": "legs",
            "primary_muscles": ["hamstrings"],
            "equipment": "machine", "level": "beginner",
            "mechanic": "isolation", "force": "pull",
        },
        {
            "id": "EX04", "name": "벤치프레스", "en": "Bench Press",
            "category": "strength", "muscle_group": "chest",
            "primary_muscles": ["chest", "triceps"],
            "equipment": "barbell", "level": "intermediate",
            "mechanic": "compound", "force": "push",
        },
        {
            "id": "EX05", "name": "풀업", "en": "Pull Up",
            "category": "strength", "muscle_group": "back",
            "primary_muscles": ["lats", "biceps"],
            "equipment": "body_only", "level": "intermediate",
            "mechanic": "compound", "force": "pull",
        },
        {
            "id": "EX06", "name": "플랭크", "en": "Plank",
            "category": "strength", "muscle_group": "core",
            "primary_muscles": ["abdominals"],
            "equipment": "body_only", "level": "beginner",
            "mechanic": "isolation", "force": "push",
        },
        {
            "id": "EX07", "name": "트레드밀", "en": "Treadmill Run",
            "category": "cardio", "muscle_group": "cardio",
            "primary_muscles": ["full_body"],
            "equipment": "machine", "level": "beginner",
            "mechanic": "compound", "force": "push",
        },
    ]


@pytest.fixture
def mini_injury_rules():
    return {
        "hard_block": {
            "back": ["백스쿼트", "데드리프트"],
            "knee": ["백스쿼트", "레그프레스"],
            "hip": [],
        }
    }


@pytest.fixture
def mini_cluster_behavior():
    return {
        0: {"avoided_categories": [], "preferred_equipment": ["body_only"]},
        2: {"avoided_categories": [], "preferred_equipment": ["barbell", "machine"]},
        4: {"avoided_categories": ["plyometrics"], "preferred_equipment": ["machine"]},
    }


@pytest.fixture
def planner(mini_catalog, mini_injury_rules, mini_cluster_behavior):
    return WorkoutPlanner(
        exercise_catalog=mini_catalog,
        injury_rules=mini_injury_rules,
        cluster_behavior=mini_cluster_behavior,
    )


# ── Goal / Age Resolution ──


class TestGoalResolution:

    def test_strength_goal(self):
        assert _resolve_goal({"goal_strength": 1, "goal_weight": 0, "goal_health": 0}) == "strength"

    def test_weight_loss_goal(self):
        assert _resolve_goal({"goal_strength": 0, "goal_weight": 1, "goal_health": 0}) == "weight_loss"

    def test_health_goal(self):
        assert _resolve_goal({"goal_strength": 0, "goal_weight": 0, "goal_health": 1}) == "health"

    def test_default_health(self):
        assert _resolve_goal({"goal_strength": 0, "goal_weight": 0, "goal_health": 0}) == "health"

    def test_strength_priority(self):
        """strength > weight_loss > health 우선순위."""
        assert _resolve_goal({"goal_strength": 1, "goal_weight": 1, "goal_health": 1}) == "strength"


class TestAgeResolution:

    def test_young(self):
        assert _resolve_age_group({"age": 25}) == "young"

    def test_young_boundary(self):
        assert _resolve_age_group({"age": 39}) == "young"

    def test_middle(self):
        assert _resolve_age_group({"age": 45}) == "middle"

    def test_middle_boundary(self):
        assert _resolve_age_group({"age": 59}) == "middle"

    def test_senior(self):
        assert _resolve_age_group({"age": 65}) == "senior"

    def test_senior_boundary(self):
        assert _resolve_age_group({"age": 60}) == "senior"


# ── SET_PRESCRIPTION 룰 테이블 ──


class TestSetPrescription:

    def test_all_goals_have_compound_and_isolation(self):
        """모든 goal에 compound/isolation 처방이 존재."""
        for goal in ["strength", "weight_loss", "health"]:
            assert "compound" in SET_PRESCRIPTION[goal]
            assert "isolation" in SET_PRESCRIPTION[goal]

    def test_prescription_has_required_fields(self):
        """각 처방에 label, reps, rpe, rest 필드 포함."""
        for goal, mechanics in SET_PRESCRIPTION.items():
            for mechanic, sets in mechanics.items():
                for s in sets:
                    assert "label" in s, f"Missing label in {goal}/{mechanic}"
                    assert "reps" in s, f"Missing reps in {goal}/{mechanic}"
                    assert "rpe" in s, f"Missing rpe in {goal}/{mechanic}"
                    assert "rest" in s, f"Missing rest in {goal}/{mechanic}"

    def test_rpe_within_acsm_range(self):
        """모든 RPE가 ACSM 권장 범위 (1.0~10.0) 이내."""
        for goal, mechanics in SET_PRESCRIPTION.items():
            for mechanic, sets in mechanics.items():
                for s in sets:
                    lo, hi = s["rpe"]
                    assert 1.0 <= lo <= 10.0, f"RPE low out of range: {lo} in {goal}/{mechanic}"
                    assert 1.0 <= hi <= 10.0, f"RPE high out of range: {hi} in {goal}/{mechanic}"
                    assert lo <= hi, f"RPE range inverted: {lo} > {hi} in {goal}/{mechanic}"


# ── build_sets_for_exercise ──


class TestBuildSetsForExercise:

    def test_returns_sets_and_rest(self, planner, mini_catalog):
        """세트 리스트 + rest_sec 반환."""
        exercise = mini_catalog[0]  # 백스쿼트, compound
        rng = np.random.default_rng(42)
        sets, rest_sec = WorkoutPlanner.build_sets_for_exercise(
            exercise=exercise,
            goal="strength",
            age_band="young",
            injury_parts=[],
            soft_warn={},
            rng=rng,
        )
        assert isinstance(sets, list)
        assert len(sets) >= 1
        assert isinstance(rest_sec, int)
        assert rest_sec > 0

    def test_senior_rpe_capped(self, planner, mini_catalog):
        """senior → RPE ≤ 7.0."""
        exercise = mini_catalog[0]
        rng = np.random.default_rng(42)
        sets, _ = WorkoutPlanner.build_sets_for_exercise(
            exercise=exercise,
            goal="strength",
            age_band="senior",
            injury_parts=[],
            soft_warn={},
            rng=rng,
        )
        for s in sets:
            if s.get("rpe") is not None:
                assert s["rpe"] <= 7.0, f"Senior RPE exceeded 7.0: {s['rpe']}"

    def test_middle_rpe_capped(self, planner, mini_catalog):
        """middle → RPE ≤ 8.5."""
        exercise = mini_catalog[0]
        rng = np.random.default_rng(42)
        sets, _ = WorkoutPlanner.build_sets_for_exercise(
            exercise=exercise,
            goal="strength",
            age_band="middle",
            injury_parts=[],
            soft_warn={},
            rng=rng,
        )
        for s in sets:
            if s.get("rpe") is not None:
                assert s["rpe"] <= 8.5, f"Middle RPE exceeded 8.5: {s['rpe']}"

    def test_isolation_different_from_compound(self, planner, mini_catalog):
        """compound vs isolation이 다른 처방을 받는지 검증."""
        rng = np.random.default_rng(42)
        compound = mini_catalog[0]  # 백스쿼트
        isolation = mini_catalog[2]  # 레그컬

        sets_c, _ = WorkoutPlanner.build_sets_for_exercise(
            exercise=compound, goal="strength", age_band="young",
            injury_parts=[], soft_warn={}, rng=rng,
        )
        rng2 = np.random.default_rng(42)
        sets_i, _ = WorkoutPlanner.build_sets_for_exercise(
            exercise=isolation, goal="strength", age_band="young",
            injury_parts=[], soft_warn={}, rng=rng2,
        )
        # isolation은 보통 더 높은 렙 수
        assert sets_c != sets_i


# ── build_session ──


class TestBuildSession:

    def test_session_structure(self, planner, valid_user):
        """세션이 올바른 구조를 반환."""
        scores = {"EX01": 0.9, "EX02": 0.8, "EX03": 0.7, "EX04": 0.6, "EX05": 0.5, "EX06": 0.4}
        rng = np.random.default_rng(42)
        session = planner.build_session(
            user=valid_user,
            exercise_scores=scores,
            session_number=1,
            session_date="2026-03-22",
            rng=rng,
        )
        assert "session_index" in session
        assert "date" in session
        assert "exercises" in session
        assert session["session_index"] == 1
        assert session["date"] == "2026-03-22"

    def test_session_has_exercises(self, planner, valid_user):
        """세션에 최소 1개 운동 포함."""
        scores = {"EX01": 0.9, "EX02": 0.8, "EX03": 0.7, "EX04": 0.6, "EX05": 0.5}
        rng = np.random.default_rng(42)
        session = planner.build_session(
            user=valid_user,
            exercise_scores=scores,
            session_number=1,
            session_date="2026-03-22",
            rng=rng,
        )
        assert len(session["exercises"]) >= 1


# ── _empty_session ──


class TestEmptySession:

    def test_empty_session_not_completed(self):
        session = WorkoutPlanner._empty_session(1, "2026-03-22")
        assert session["completed"] is False

    def test_empty_session_has_status(self):
        session = WorkoutPlanner._empty_session(1, "2026-03-22")
        assert session["status"] == "no_eligible_exercises"

    def test_empty_session_empty_exercises(self):
        session = WorkoutPlanner._empty_session(1, "2026-03-22")
        assert session["exercises"] == []


# ── Step 6 fallback ──


class TestMuscleBalanceFallback:

    def test_fallback_meets_minimum(self):
        """단일 primary_muscle만 있는 카탈로그에서 fallback으로 min 충족."""
        catalog = [
            {
                "id": f"EX{i:02d}", "name": f"Legs{i}", "en": f"Legs{i}",
                "category": "strength", "muscle_group": "legs",
                "primary_muscles": ["quadriceps"],
                "equipment": "machine", "level": "beginner",
                "mechanic": "compound", "force": "push",
            }
            for i in range(1, 9)
        ]
        injury_rules = {"hard_block": {"back": [], "knee": [], "hip": []}}
        cluster_behavior = {
            0: {
                "avoided_categories": [],
                "preferred_equipment": ["machine"],
                "exercises_per_session": {"min": 4, "max": 6},
            },
        }
        planner = WorkoutPlanner(
            exercise_catalog=catalog,
            injury_rules=injury_rules,
            cluster_behavior=cluster_behavior,
        )
        user = {
            "user_id": 1, "gender": "M", "age": 30, "weight_kg": 75,
            "body_fat_pct": 20, "cluster_id": 0,
            "has_injury": 0, "pain_back": 0, "pain_knee": 0, "pain_hip": 0,
            "goal_strength": 1, "goal_weight": 0, "goal_health": 0,
            "lifestyle_active": 1,
            "weekly_sessions": 4, "avg_rpe": 6.5, "effective_volume": 50,
            "completion_rate": 0.8, "split_pattern": "full_body",
        }
        scores = {f"EX{i:02d}": 1.0 / i for i in range(1, 9)}
        rng = np.random.default_rng(42)
        session = planner.build_session(user, scores, 1, "2026-03-22", rng=rng)

        assert len(session["exercises"]) >= 4
