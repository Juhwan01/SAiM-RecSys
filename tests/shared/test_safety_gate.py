"""부상 안전 게이트 테스트 — hard_block 운동이 추천에 포함되지 않는지 검증.

이 테스트가 실패하면 부상 유저에게 위험 운동이 추천되는 것이므로 CRITICAL.
"""

from __future__ import annotations

import numpy as np
import pytest

from model.shared.utils import get_injury_parts, get_difficulty, parse_cluster_behavior, LEVEL_MATCH
from model.serving.workout_planner import WorkoutPlanner


# ── get_injury_parts 단위 테스트 ──


class TestGetInjuryParts:

    def test_no_injury(self):
        """has_injury=0 → 빈 리스트."""
        assert get_injury_parts({"has_injury": 0, "pain_back": 1}) == []

    def test_back_injury(self):
        parts = get_injury_parts({"has_injury": 1, "pain_back": 1, "pain_knee": 0, "pain_hip": 0})
        assert parts == ["back"]

    def test_multiple_injuries(self):
        parts = get_injury_parts({"has_injury": 1, "pain_back": 1, "pain_knee": 1, "pain_hip": 1})
        assert set(parts) == {"back", "knee", "hip"}

    def test_missing_fields_safe(self):
        """필드 누락 시 안전하게 빈 리스트."""
        assert get_injury_parts({}) == []

    def test_has_injury_without_specific_parts(self):
        """has_injury=1이지만 specific pain 없으면 빈 리스트."""
        parts = get_injury_parts({"has_injury": 1, "pain_back": 0, "pain_knee": 0, "pain_hip": 0})
        assert parts == []


# ── get_difficulty 단위 테스트 ──


class TestGetDifficulty:

    def test_high_difficulty(self):
        assert get_difficulty({"avg_rpe": 7.5, "completion_rate": 0.8}) == "high"

    def test_moderate_rpe(self):
        assert get_difficulty({"avg_rpe": 6.0, "completion_rate": 0.3}) == "moderate"

    def test_moderate_completion(self):
        assert get_difficulty({"avg_rpe": 4.0, "completion_rate": 0.6}) == "moderate"

    def test_low_difficulty(self):
        assert get_difficulty({"avg_rpe": 4.0, "completion_rate": 0.3}) == "low"

    def test_boundary_high(self):
        """rpe=7.0 + cr=0.7 → high (경계값)."""
        assert get_difficulty({"avg_rpe": 7.0, "completion_rate": 0.7}) == "high"

    def test_boundary_moderate(self):
        """rpe=5.5 + cr=0.0 → moderate (경계값)."""
        assert get_difficulty({"avg_rpe": 5.5, "completion_rate": 0.0}) == "moderate"


# ── parse_cluster_behavior ──


class TestParseClusterBehavior:

    def test_numeric_keys(self):
        result = parse_cluster_behavior({"0": {"a": 1}, "1": {"b": 2}})
        assert result == {0: {"a": 1}, 1: {"b": 2}}

    def test_prefixed_keys(self):
        result = parse_cluster_behavior({"C0": {"a": 1}, "cluster_2": {"b": 2}})
        assert result == {0: {"a": 1}, 2: {"b": 2}}

    def test_invalid_key_raises(self):
        with pytest.raises(ValueError, match="Cannot parse"):
            parse_cluster_behavior({"invalid": {"a": 1}})


# ── LEVEL_MATCH ──


class TestLevelMatch:

    def test_all_entries_in_range(self):
        for key, value in LEVEL_MATCH.items():
            assert 0.0 <= value <= 1.0, f"LEVEL_MATCH{key} = {value} out of range"

    def test_exact_match_high(self):
        assert LEVEL_MATCH[("low", "beginner")] == 1.0
        assert LEVEL_MATCH[("moderate", "intermediate")] == 1.0


class TestLevelMatchExpert:

    def test_low_expert(self):
        assert LEVEL_MATCH[("low", "expert")] == 0.2

    def test_moderate_expert(self):
        assert LEVEL_MATCH[("moderate", "expert")] == 0.5

    def test_high_expert(self):
        assert LEVEL_MATCH[("high", "expert")] == 0.9

    def test_all_combinations_defined(self):
        for d in ("low", "moderate", "high"):
            for lvl in ("beginner", "intermediate", "expert"):
                assert (d, lvl) in LEVEL_MATCH


# ── WorkoutPlanner 부상 안전 통합 테스트 ──


@pytest.fixture
def safety_catalog():
    """부상 테스트용 카탈로그 — 위험 운동과 안전 운동 포함."""
    return [
        {
            "id": "DANGER_BACK", "name": "데드리프트", "en": "Deadlift",
            "category": "strength", "muscle_group": "back",
            "primary_muscles": ["erector_spinae", "glutes"],
            "equipment": "barbell", "level": "intermediate",
            "mechanic": "compound", "force": "pull",
        },
        {
            "id": "DANGER_KNEE", "name": "딥스쿼트", "en": "Deep Squat",
            "category": "strength", "muscle_group": "legs",
            "primary_muscles": ["quadriceps"],
            "equipment": "barbell", "level": "intermediate",
            "mechanic": "compound", "force": "push",
        },
        {
            "id": "SAFE_BACK", "name": "시티드로우", "en": "Seated Row",
            "category": "strength", "muscle_group": "back",
            "primary_muscles": ["lats"],
            "equipment": "machine", "level": "beginner",
            "mechanic": "compound", "force": "pull",
        },
        {
            "id": "SAFE_LEGS", "name": "레그익스텐션", "en": "Leg Extension",
            "category": "strength", "muscle_group": "legs",
            "primary_muscles": ["quadriceps"],
            "equipment": "machine", "level": "beginner",
            "mechanic": "isolation", "force": "push",
        },
        {
            "id": "SAFE_CORE", "name": "플랭크", "en": "Plank",
            "category": "strength", "muscle_group": "core",
            "primary_muscles": ["abdominals"],
            "equipment": "body_only", "level": "beginner",
            "mechanic": "isolation", "force": "push",
        },
    ]


@pytest.fixture
def safety_injury_rules():
    return {
        "hard_block": {
            "back": ["데드리프트"],
            "knee": ["딥스쿼트"],
            "hip": [],
        }
    }


@pytest.fixture
def safety_planner(safety_catalog, safety_injury_rules):
    return WorkoutPlanner(
        exercise_catalog=safety_catalog,
        injury_rules=safety_injury_rules,
        cluster_behavior={0: {"avoided_categories": [], "preferred_equipment": []}},
    )


class TestSafetyGateIntegration:
    """부상 유저에게 위험 운동이 절대 추천되지 않는지 통합 검증."""

    def test_back_injury_excludes_deadlift(self, safety_planner):
        """허리 부상 → 데드리프트 제외."""
        user = {
            "user_id": 1, "gender": "M", "age": 40, "weight_kg": 80,
            "body_fat_pct": 25, "cluster_id": 0,
            "has_injury": 1, "pain_back": 1, "pain_knee": 0, "pain_hip": 0,
            "goal_strength": 1, "goal_weight": 0, "goal_health": 0,
            "lifestyle_active": 1,
            "weekly_sessions": 3, "avg_rpe": 6.0, "effective_volume": 40,
            "completion_rate": 0.7, "split_pattern": "full_body",
        }
        scores = {
            "DANGER_BACK": 10.0,  # 최고 점수를 줘도 제외되어야 함
            "SAFE_BACK": 5.0,
            "SAFE_LEGS": 4.0,
            "SAFE_CORE": 3.0,
            "DANGER_KNEE": 2.0,
        }
        rng = np.random.default_rng(42)
        session = safety_planner.build_session(user, scores, 1, "2026-03-22", rng=rng)

        exercise_ids = [e["exercise_id"] for e in session["exercises"]]
        assert "DANGER_BACK" not in exercise_ids, "허리 부상 유저에게 데드리프트가 추천됨!"

    def test_knee_injury_excludes_deep_squat(self, safety_planner):
        """무릎 부상 → 딥스쿼트 제외."""
        user = {
            "user_id": 2, "gender": "F", "age": 50, "weight_kg": 60,
            "body_fat_pct": 30, "cluster_id": 0,
            "has_injury": 1, "pain_back": 0, "pain_knee": 1, "pain_hip": 0,
            "goal_strength": 0, "goal_weight": 1, "goal_health": 0,
            "lifestyle_active": 0,
            "weekly_sessions": 2, "avg_rpe": 5.0, "effective_volume": 20,
            "completion_rate": 0.6, "split_pattern": "full_body",
        }
        scores = {
            "DANGER_KNEE": 10.0,
            "SAFE_BACK": 5.0,
            "SAFE_LEGS": 4.0,
            "SAFE_CORE": 3.0,
            "DANGER_BACK": 2.0,
        }
        rng = np.random.default_rng(42)
        session = safety_planner.build_session(user, scores, 1, "2026-03-22", rng=rng)

        exercise_ids = [e["exercise_id"] for e in session["exercises"]]
        assert "DANGER_KNEE" not in exercise_ids, "무릎 부상 유저에게 딥스쿼트가 추천됨!"

    def test_no_injury_allows_all(self, safety_planner):
        """부상 없는 유저 → 모든 운동 접근 가능."""
        user = {
            "user_id": 3, "gender": "M", "age": 25, "weight_kg": 75,
            "body_fat_pct": 15, "cluster_id": 0,
            "has_injury": 0, "pain_back": 0, "pain_knee": 0, "pain_hip": 0,
            "goal_strength": 1, "goal_weight": 0, "goal_health": 0,
            "lifestyle_active": 1,
            "weekly_sessions": 5, "avg_rpe": 7.5, "effective_volume": 80,
            "completion_rate": 0.9, "split_pattern": "full_body",
        }
        scores = {
            "DANGER_BACK": 10.0,
            "DANGER_KNEE": 9.0,
            "SAFE_BACK": 5.0,
            "SAFE_LEGS": 4.0,
            "SAFE_CORE": 3.0,
        }
        rng = np.random.default_rng(42)
        session = safety_planner.build_session(user, scores, 1, "2026-03-22", rng=rng)

        exercise_ids = [e["exercise_id"] for e in session["exercises"]]
        # 부상 없으면 위험 운동도 추천 가능 (점수 높으므로)
        assert len(exercise_ids) >= 1

    def test_multiple_injuries_cumulative_block(self, safety_planner):
        """허리+무릎 동시 부상 → 데드리프트+딥스쿼트 모두 제외."""
        user = {
            "user_id": 4, "gender": "F", "age": 60, "weight_kg": 65,
            "body_fat_pct": 32, "cluster_id": 0,
            "has_injury": 1, "pain_back": 1, "pain_knee": 1, "pain_hip": 0,
            "goal_strength": 0, "goal_weight": 0, "goal_health": 1,
            "lifestyle_active": 0,
            "weekly_sessions": 2, "avg_rpe": 4.0, "effective_volume": 15,
            "completion_rate": 0.5, "split_pattern": "full_body",
        }
        scores = {
            "DANGER_BACK": 10.0,
            "DANGER_KNEE": 9.0,
            "SAFE_BACK": 5.0,
            "SAFE_LEGS": 4.0,
            "SAFE_CORE": 3.0,
        }
        rng = np.random.default_rng(42)
        session = safety_planner.build_session(user, scores, 1, "2026-03-22", rng=rng)

        exercise_ids = [e["exercise_id"] for e in session["exercises"]]
        assert "DANGER_BACK" not in exercise_ids
        assert "DANGER_KNEE" not in exercise_ids
        assert len(exercise_ids) >= 1  # 안전한 운동은 포함
