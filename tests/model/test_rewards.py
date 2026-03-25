"""rewards.py 단위 테스트 — r_overload 3-stage 검증."""

from __future__ import annotations

import numpy as np
import pandas as pd

from model.training.rewards import extract_exercise_rewards


def _make_sessions_data(
    uid: int,
    cluster_id: int,
    exercise_name: str,
    intensities_per_session: list[str],
) -> dict:
    """최소 세션 데이터를 생성한다.

    Args:
        intensities_per_session: 세션별 최고 intensity label 리스트.
    """
    sessions = []
    for i, intensity in enumerate(intensities_per_session):
        sessions.append({
            "session_index": i + 1,
            "completed": True,
            "exercises": [
                {
                    "exercise": exercise_name,
                    "sets": [{"rpe": 6.5, "intensity": intensity}],
                },
            ],
        })
    return {
        str(uid): {
            "user_id": uid,
            "cluster_id": cluster_id,
            "sessions": sessions,
        },
    }


def _cluster_behavior():
    return {
        0: {
            "rpe_range": {"target": [5.5, 7.5]},
            "exercises_per_session": {"min": 4, "max": 6},
        },
    }


def _users_df():
    return pd.DataFrame([{"user_id": 1, "cluster_id": 0}])


def _name_to_id():
    return {"TestExercise": "EX01"}


class TestOverloadSignal:

    def test_progressive_overload(self):
        """late_max > early_max → r_overload=1.0."""
        sessions_data = _make_sessions_data(
            uid=1, cluster_id=0, exercise_name="TestExercise",
            intensities_per_session=["low", "low", "moderate", "working", "working"],
        )
        df = extract_exercise_rewards(
            sessions_data, _users_df(), _cluster_behavior(), _name_to_id(),
        )
        row = df[df["exercise_id"] == "EX01"].iloc[0]
        assert row["r_overload"] == 1.0

    def test_plateau(self):
        """late_max == early_max → r_overload=0.5."""
        sessions_data = _make_sessions_data(
            uid=1, cluster_id=0, exercise_name="TestExercise",
            intensities_per_session=["working", "working", "working", "working"],
        )
        df = extract_exercise_rewards(
            sessions_data, _users_df(), _cluster_behavior(), _name_to_id(),
        )
        row = df[df["exercise_id"] == "EX01"].iloc[0]
        assert row["r_overload"] == 0.5

    def test_regression(self):
        """late_max < early_max → r_overload=0.2."""
        sessions_data = _make_sessions_data(
            uid=1, cluster_id=0, exercise_name="TestExercise",
            intensities_per_session=["working", "high", "moderate", "low"],
        )
        df = extract_exercise_rewards(
            sessions_data, _users_df(), _cluster_behavior(), _name_to_id(),
        )
        row = df[df["exercise_id"] == "EX01"].iloc[0]
        assert row["r_overload"] == 0.2

    def test_insufficient_history(self):
        """< 3 sessions → r_overload=0.5."""
        sessions_data = _make_sessions_data(
            uid=1, cluster_id=0, exercise_name="TestExercise",
            intensities_per_session=["working", "working"],
        )
        df = extract_exercise_rewards(
            sessions_data, _users_df(), _cluster_behavior(), _name_to_id(),
        )
        row = df[df["exercise_id"] == "EX01"].iloc[0]
        assert row["r_overload"] == 0.5
