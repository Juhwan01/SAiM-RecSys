"""POST /api/v1/feedback 엔드포인트 테스트."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient

from api.dependencies import get_db_session, get_engine, get_redis
from tests.helpers import FakeEngine, make_settings


class TestFeedbackEndpoint:
    """피드백 API 테스트."""

    async def test_feedback_no_db_returns_503(self, client):
        """DB 미설정 → 503."""
        payload = {
            "recommendation_id": str(uuid4()),
            "user_id": 42,
            "completed": True,
            "perceived_rpe": 7.0,
            "exercises_completed": ["EX01", "EX02"],
            "exercises_skipped": [],
        }
        resp = await client.post("/api/v1/feedback", json=payload)
        assert resp.status_code == 503

    async def test_feedback_empty_exercises_returns_400(self, app, fake_engine):
        """exercises_completed와 exercises_skipped 모두 빈 리스트 → 400."""
        mock_db = AsyncMock()

        async def _mock_db():
            yield mock_db

        app.dependency_overrides[get_engine] = lambda: fake_engine
        app.dependency_overrides[get_redis] = lambda: None
        app.dependency_overrides[get_db_session] = _mock_db
        app.state.settings = make_settings()
        app.state.executor = ThreadPoolExecutor(max_workers=1)
        app.state.engine = fake_engine
        app.state.redis = None

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as ac:
            payload = {
                "recommendation_id": str(uuid4()),
                "user_id": 42,
                "completed": True,
                "exercises_completed": [],
                "exercises_skipped": [],
            }
            resp = await ac.post("/api/v1/feedback", json=payload)
            assert resp.status_code == 400

        app.state.executor.shutdown(wait=False)

    async def test_feedback_success(self, app, fake_engine):
        """정상 피드백 → 200 + rewards 반환."""
        mock_db = AsyncMock()

        async def _mock_db():
            yield mock_db

        app.dependency_overrides[get_engine] = lambda: fake_engine
        app.dependency_overrides[get_redis] = lambda: None
        app.dependency_overrides[get_db_session] = _mock_db
        app.state.settings = make_settings()
        app.state.executor = ThreadPoolExecutor(max_workers=1)
        app.state.engine = fake_engine
        app.state.redis = None

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as ac:
            with patch("api.routes.feedback.repo.save_feedback", new_callable=AsyncMock):
                payload = {
                    "recommendation_id": str(uuid4()),
                    "user_id": 42,
                    "completed": True,
                    "perceived_rpe": 6.5,
                    "exercises_completed": ["EX01", "EX02"],
                    "exercises_skipped": ["EX03"],
                }
                resp = await ac.post("/api/v1/feedback", json=payload)

        app.state.executor.shutdown(wait=False)

        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "accepted"
        assert "rewards_computed" in data

        rewards = data["rewards_computed"]
        assert "EX01" in rewards
        assert "EX02" in rewards
        assert "EX03" in rewards
        assert rewards["EX03"] == 0.0
        assert rewards["EX01"] > 0.0

    async def test_feedback_invalid_rpe(self, client):
        """perceived_rpe 범위 초과 → 422."""
        payload = {
            "recommendation_id": str(uuid4()),
            "user_id": 42,
            "completed": True,
            "perceived_rpe": 15.0,
            "exercises_completed": ["EX01"],
        }
        resp = await client.post("/api/v1/feedback", json=payload)
        assert resp.status_code == 422


class TestRewardCalculator:
    """compute_rewards 단위 테스트."""

    def test_completed_session_reward(self):
        from api.reward_calculator import compute_rewards

        rewards = compute_rewards(
            exercises_completed=["EX01", "EX02"],
            exercises_skipped=[],
            completed=True,
            perceived_rpe=6.5,
        )
        assert len(rewards) == 2
        for v in rewards.values():
            assert 0.0 <= v <= 1.0

    def test_skipped_exercises_get_zero(self):
        from api.reward_calculator import compute_rewards

        rewards = compute_rewards(
            exercises_completed=["EX01"],
            exercises_skipped=["EX02", "EX03"],
            completed=False,
            perceived_rpe=None,
        )
        assert rewards["EX02"] == 0.0
        assert rewards["EX03"] == 0.0
        assert rewards["EX01"] > 0.0

    def test_no_rpe_uses_default(self):
        from api.reward_calculator import compute_rewards

        rewards = compute_rewards(
            exercises_completed=["EX01"],
            exercises_skipped=[],
            completed=True,
            perceived_rpe=None,
        )
        assert rewards["EX01"] > 0.0

    def test_perfect_rpe_match(self):
        from api.reward_calculator import compute_rewards

        rewards = compute_rewards(
            exercises_completed=["EX01"],
            exercises_skipped=[],
            completed=True,
            perceived_rpe=6.5,
            target_rpe=6.5,
        )
        # perfect completion + perfect RPE = max reward
        assert rewards["EX01"] == 1.0

    def test_high_rpe_deviation_lowers_reward(self):
        from api.reward_calculator import compute_rewards

        # RPE 신호 효과를 확인하려면 rpe 가중치를 포함한 weights 사용
        w = [0.5, 0.5, 0.0, 0.0]  # retention + rpe
        r_close = compute_rewards(["EX01"], [], True, perceived_rpe=6.5, target_rpe=6.5, weights=w)
        r_far = compute_rewards(["EX01"], [], True, perceived_rpe=10.0, target_rpe=6.5, weights=w)

        assert r_close["EX01"] > r_far["EX01"]


class TestComputeRewardSignals:
    """compute_reward_signals 4-signal 단위 테스트."""

    def test_completed_exercise_signals(self):
        from api.reward_calculator import compute_reward_signals

        signals = compute_reward_signals(
            exercises_completed=["EX01"],
            exercises_skipped=[],
            completed=True,
            perceived_rpe=6.5,
        )
        s = signals["EX01"]
        assert s["r_retention"] == 1.0
        assert s["r_complete"] == 1.0

    def test_skipped_exercise_signals(self):
        from api.reward_calculator import compute_reward_signals

        signals = compute_reward_signals(
            exercises_completed=[],
            exercises_skipped=["EX01"],
            completed=False,
            perceived_rpe=None,
        )
        s = signals["EX01"]
        assert s["r_retention"] == 0.0
        assert s["r_rpe"] == 0.0
        assert s["r_complete"] == 0.0
        assert s["r_overload"] == 0.0

    def test_rpe_none_gives_neutral(self):
        from api.reward_calculator import compute_reward_signals

        signals = compute_reward_signals(
            exercises_completed=["EX01"],
            exercises_skipped=[],
            completed=True,
            perceived_rpe=None,
        )
        assert signals["EX01"]["r_rpe"] == 0.5

    def test_overload_always_neutral(self):
        from api.reward_calculator import compute_reward_signals

        signals = compute_reward_signals(
            exercises_completed=["EX01"],
            exercises_skipped=[],
            completed=True,
            perceived_rpe=7.0,
        )
        assert signals["EX01"]["r_overload"] == 0.5


class TestComputeRewardsWeights:
    """compute_rewards weights 파라미터 테스트."""

    def test_default_weights_retention_only(self):
        from api.reward_calculator import compute_rewards

        rewards = compute_rewards(
            exercises_completed=["EX01"],
            exercises_skipped=[],
            completed=True,
            perceived_rpe=6.5,
        )
        # weights=None → [1,0,0,0], completed exercise → r_retention=1.0
        assert rewards["EX01"] == 1.0

    def test_equal_weights(self):
        from api.reward_calculator import compute_rewards

        rewards = compute_rewards(
            exercises_completed=["EX01"],
            exercises_skipped=[],
            completed=True,
            perceived_rpe=6.5,
            weights=[0.25, 0.25, 0.25, 0.25],
        )
        # r_retention=1.0, r_rpe=1.0 (perfect match), r_complete=1.0, r_overload=0.5
        # 0.25*(1.0 + 1.0 + 1.0 + 0.5) = 0.875
        assert rewards["EX01"] == 0.875

    def test_rpe_weight_affects_result(self):
        from api.reward_calculator import compute_rewards

        r_no_rpe = compute_rewards(
            ["EX01"], [], True, perceived_rpe=10.0, target_rpe=6.5,
            weights=[1.0, 0.0, 0.0, 0.0],
        )
        r_with_rpe = compute_rewards(
            ["EX01"], [], True, perceived_rpe=10.0, target_rpe=6.5,
            weights=[0.5, 0.5, 0.0, 0.0],
        )
        # RPE 편차가 크므로 rpe weight > 0이면 보상이 낮아짐
        assert r_no_rpe["EX01"] > r_with_rpe["EX01"]
