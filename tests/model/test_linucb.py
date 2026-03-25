"""LinUCB 단위 테스트 — batch_fit, predict 안전성 검증."""

from __future__ import annotations

import inspect

import numpy as np

from model.training.linucb import LinUCB


class TestLinUCBBatchFit:

    def test_batch_fit_no_n_passes_param(self):
        """batch_fit 시그니처에 n_passes 없음."""
        sig = inspect.signature(LinUCB.batch_fit)
        assert "n_passes" not in sig.parameters

    def test_batch_fit_updates_matrices(self):
        """batch_fit 후 학습된 arm의 A가 변경됨."""
        model = LinUCB(n_arms=3, context_dim=4, alpha=1.0)
        arms = np.array([0, 1, 0])
        contexts = np.random.default_rng(42).standard_normal((3, 4))
        rewards = np.array([1.0, 0.5, 0.8])
        model.batch_fit(arms, contexts, rewards)
        # arm 0, 1은 학습됨
        assert not np.allclose(model.A[0], np.eye(4))
        assert not np.allclose(model.A[1], np.eye(4))
        # arm 2는 미학습 → identity 유지
        assert np.allclose(model.A[2], np.eye(4))


class TestLinUCBPredictSafety:

    def test_predict_no_nan(self):
        """batch_fit 후 predict에 NaN 없음."""
        model = LinUCB(n_arms=3, context_dim=4, alpha=1.0)
        rng = np.random.default_rng(42)
        arms = np.array([0, 1, 2])
        contexts = rng.standard_normal((3, 4))
        rewards = np.array([1.0, 0.5, 0.8])
        model.batch_fit(arms, contexts, rewards)
        scores = model.predict(contexts[0])
        assert not np.any(np.isnan(scores))
