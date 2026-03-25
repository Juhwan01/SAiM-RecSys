"""ExerciseReRanker 단위 테스트 — blend_scores 수치 안전성 검증."""

from __future__ import annotations

import math

from model.serving.exercise_reranking import ExerciseReRanker


class TestBlendScores:

    def test_all_equal_scores_no_nan(self):
        """모든 model_scores 동일 → NaN 없이 반환."""
        reranker = ExerciseReRanker([], {"hard_block": {}, "soft_warn": {}}, {})
        model_scores = {"EX01": 5.0, "EX02": 5.0, "EX03": 5.0}
        rerank_scores = {"EX01": 0.8, "EX02": 0.6, "EX03": 0.4}
        result = reranker.blend_scores(model_scores, rerank_scores)
        assert all(not math.isnan(v) for v in result.values())

    def test_inf_scores_preserved(self):
        """-inf 점수는 블렌딩 후에도 -inf 유지."""
        reranker = ExerciseReRanker([], {"hard_block": {}, "soft_warn": {}}, {})
        model_scores = {"EX01": 5.0, "EX02": float("-inf")}
        rerank_scores = {"EX01": 0.8, "EX02": 0.5}
        result = reranker.blend_scores(model_scores, rerank_scores)
        assert result["EX02"] == float("-inf")
