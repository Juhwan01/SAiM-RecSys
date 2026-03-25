"""Feature Parity 테스트 — training과 serving이 동일한 피처 벡터를 생성하는지 검증.

이 테스트가 실패하면 모델이 완전히 다른 입력으로 추론하는 것이므로 CRITICAL.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from model.training.features import (
    BA_CONT_COLS,
    FEATURE_COLS,
    HM_BIN_COLS,
    HM_CONT_COLS,
    SPLIT_COLS,
    SPLIT_MAP,
    build_user_context,
    build_user_feature_matrix,
)


@pytest.fixture
def sample_user_dict():
    """테스트용 단일 유저 dict."""
    return {
        "user_id": 0,
        "gender": "M",
        "age": 30,
        "weight_kg": 75.0,
        "body_fat_pct": 18.0,
        "goal_weight": 0,
        "goal_strength": 1,
        "goal_health": 0,
        "has_injury": 0,
        "pain_back": 0,
        "pain_knee": 0,
        "pain_hip": 0,
        "lifestyle_active": 1,
        "weekly_sessions": 4.0,
        "avg_rpe": 6.5,
        "effective_volume": 60.0,
        "completion_rate": 0.85,
        "split_pattern": "ppl",
    }


@pytest.fixture
def sample_dfs(sample_user_dict):
    """build_user_feature_matrix에 넣을 DataFrame pair."""
    user_df = pd.DataFrame([{
        "user_id": sample_user_dict["user_id"],
        "gender": sample_user_dict["gender"],
        "age": sample_user_dict["age"],
        "weight_kg": sample_user_dict["weight_kg"],
        "body_fat_pct": sample_user_dict["body_fat_pct"],
        **{k: sample_user_dict[k] for k in HM_BIN_COLS},
    }])
    ba_df = pd.DataFrame([{
        "user_id": sample_user_dict["user_id"],
        "split_pattern": sample_user_dict["split_pattern"],
        "weekly_sessions": sample_user_dict["weekly_sessions"],
        "avg_rpe": sample_user_dict["avg_rpe"],
        "effective_volume": sample_user_dict["effective_volume"],
        "completion_rate": sample_user_dict["completion_rate"],
    }])
    return user_df, ba_df


class TestFeatureDimension:
    """피처 차원 검증."""

    def test_feature_cols_count(self):
        """FEATURE_COLS가 정확히 21개."""
        assert len(FEATURE_COLS) == 21

    def test_feature_matrix_shape(self, sample_dfs):
        """build_user_feature_matrix 출력이 (N, 21)."""
        user_df, ba_df = sample_dfs
        matrix, _, _, cols = build_user_feature_matrix(user_df, ba_df)
        assert matrix.shape == (1, 21)
        assert len(cols) == 21

    def test_context_vector_shape(self, sample_user_dict, sample_dfs):
        """build_user_context 출력이 (21,)."""
        user_df, ba_df = sample_dfs
        _, scaler_hm, scaler_ba, _ = build_user_feature_matrix(user_df, ba_df)

        ctx = build_user_context(
            sample_user_dict,
            scaler_hm_mean=scaler_hm.mean_,
            scaler_hm_scale=scaler_hm.scale_,
            scaler_ba_mean=scaler_ba.mean_,
            scaler_ba_scale=scaler_ba.scale_,
        )
        assert ctx.shape == (21,)


class TestFeatureParity:
    """training build_user_feature_matrix와 serving build_user_context 출력 일치."""

    def test_same_user_same_vector(self, sample_user_dict, sample_dfs):
        """동일 유저 → training/serving 벡터가 동일."""
        user_df, ba_df = sample_dfs
        matrix, scaler_hm, scaler_ba, _ = build_user_feature_matrix(user_df, ba_df)

        training_vector = matrix[0].astype(np.float64)

        serving_vector = build_user_context(
            sample_user_dict,
            scaler_hm_mean=scaler_hm.mean_,
            scaler_hm_scale=scaler_hm.scale_,
            scaler_ba_mean=scaler_ba.mean_,
            scaler_ba_scale=scaler_ba.scale_,
        )

        np.testing.assert_allclose(
            training_vector,
            serving_vector,
            atol=1e-6,
            err_msg="Training과 Serving 피처 벡터 불일치 — 모델 추론 결과가 무효화됩니다",
        )


class TestGenderEncoding:
    """Gender 인코딩 검증."""

    def test_male_encoded_as_1(self):
        dummy_scalers = np.zeros(3), np.ones(3), np.zeros(4), np.ones(4)
        ctx = build_user_context({"gender": "M"}, *dummy_scalers)
        assert ctx[0] == 1.0

    def test_female_encoded_as_0(self):
        dummy_scalers = np.zeros(3), np.ones(3), np.zeros(4), np.ones(4)
        ctx = build_user_context({"gender": "F"}, *dummy_scalers)
        assert ctx[0] == 0.0

    def test_missing_gender_defaults_female(self):
        dummy_scalers = np.zeros(3), np.ones(3), np.zeros(4), np.ones(4)
        ctx = build_user_context({}, *dummy_scalers)
        assert ctx[0] == 0.0


class TestSplitPatternOneHot:
    """Split pattern one-hot 인코딩 검증."""

    def test_all_patterns_produce_single_hot(self):
        """각 split_pattern이 정확히 하나의 1을 생성."""
        dummy_scalers = np.zeros(3), np.ones(3), np.zeros(4), np.ones(4)
        for pattern in ["full_body", "2_split", "3_split", "ppl", "4_split"]:
            ctx = build_user_context({"split_pattern": pattern}, *dummy_scalers)
            split_vec = ctx[-5:]
            assert split_vec.sum() == 1.0, f"split_pattern={pattern} → sum={split_vec.sum()}"

    def test_unknown_pattern_all_zeros(self):
        """알 수 없는 split_pattern → all zeros (fallback)."""
        dummy_scalers = np.zeros(3), np.ones(3), np.zeros(4), np.ones(4)
        ctx = build_user_context({"split_pattern": "unknown"}, *dummy_scalers)
        split_vec = ctx[-5:]
        assert split_vec.sum() == 0.0

    def test_ppl_correct_index(self):
        """ppl → SPLIT_COLS에서 올바른 인덱스에 1."""
        dummy_scalers = np.zeros(3), np.ones(3), np.zeros(4), np.ones(4)
        ctx = build_user_context({"split_pattern": "ppl"}, *dummy_scalers)
        split_vec = ctx[-5:]
        expected_idx = SPLIT_COLS.index("split_ppl")
        assert split_vec[expected_idx] == 1.0


class TestLog1pTransform:
    """effective_volume log1p 변환 검증."""

    def test_log1p_applied(self):
        """effective_volume에 log1p가 적용되는지 확인."""
        dummy_scalers = np.zeros(3), np.ones(3), np.zeros(4), np.ones(4)
        ev = 100.0
        ctx = build_user_context(
            {"effective_volume": ev},
            *dummy_scalers,
        )
        # BA continuous: [weekly_sessions, avg_rpe, effective_volume, completion_rate]
        # 위치: gender(1) + hm_cont(3) + hm_bin(8) + ba_cont(4) + split(5) = 21
        # ba_cont 시작: 1+3+8 = 12, effective_volume은 index 14
        ba_start = 1 + 3 + 8  # = 12
        ev_idx = ba_start + 2  # effective_volume은 BA_CONT_COLS[2]

        # scaler mean=0, scale=1 이므로 scaled = raw - 0 / 1 = raw
        expected = np.log1p(ev)
        assert abs(ctx[ev_idx] - expected) < 1e-6
