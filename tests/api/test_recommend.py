"""POST /api/v1/recommend 엔드포인트 테스트."""

from __future__ import annotations

import pytest


class TestRecommendEndpoint:
    """추천 API 핵심 경로 테스트."""

    async def test_recommend_success(self, client, valid_recommend_payload):
        """정상 요청 → 200 + 유효한 세션 응답."""
        resp = await client.post("/api/v1/recommend", json=valid_recommend_payload)
        assert resp.status_code == 200

        data = resp.json()
        assert "request_id" in data
        assert data["model_version"] == "test_v1"
        assert "session" in data
        assert "ucb_scores_top10" in data

        session = data["session"]
        assert session["session_index"] == 1
        assert session["date"] == "2026-03-22"
        assert len(session["exercises"]) >= 1

    async def test_recommend_session_structure(self, client, valid_recommend_payload):
        """응답 세션이 올바른 구조를 가지는지 검증."""
        resp = await client.post("/api/v1/recommend", json=valid_recommend_payload)
        data = resp.json()

        for ex in data["session"]["exercises"]:
            assert "exercise" in ex
            assert "exercise_id" in ex
            assert "order" in ex
            assert "sets" in ex
            assert "rest_sec" in ex
            assert isinstance(ex["sets"], list)
            assert len(ex["sets"]) >= 1

            for s in ex["sets"]:
                assert "set_no" in s
                assert "label" in s

    async def test_recommend_ucb_scores_top10(self, client, valid_recommend_payload):
        """UCB 점수가 내림차순 정렬되어 최대 10개 반환."""
        resp = await client.post("/api/v1/recommend", json=valid_recommend_payload)
        scores = resp.json()["ucb_scores_top10"]

        assert len(scores) <= 10
        for item in scores:
            assert "exercise_id" in item
            assert "score" in item

        score_values = [s["score"] for s in scores]
        assert score_values == sorted(score_values, reverse=True)

    async def test_recommend_with_seed_reproducibility(self, client, valid_user):
        """동일 seed → 동일 응답 (request_id 제외)."""
        payload = {
            "user": valid_user,
            "session_number": 1,
            "session_date": "2026-03-22",
            "seed": 42,
        }
        resp1 = await client.post("/api/v1/recommend", json=payload)
        resp2 = await client.post("/api/v1/recommend", json=payload)

        d1, d2 = resp1.json(), resp2.json()
        # request_id는 달라야 하지만, session/scores는 같아야 함
        assert d1["session"] == d2["session"]
        assert d1["ucb_scores_top10"] == d2["ucb_scores_top10"]

    async def test_recommend_without_redis_db(self, client, valid_recommend_payload):
        """Redis/DB 없이도 추천은 정상 동작."""
        resp = await client.post("/api/v1/recommend", json=valid_recommend_payload)
        assert resp.status_code == 200

    async def test_recommend_defaults_applied(self, client):
        """최소 필수 필드만 보내도 기본값으로 동작."""
        minimal_payload = {
            "user": {
                "user_id": 1,
                "gender": "F",
                "age": 25,
                "weight_kg": 55.0,
                "body_fat_pct": 22.0,
                "cluster_id": 1,
            }
        }
        resp = await client.post("/api/v1/recommend", json=minimal_payload)
        assert resp.status_code == 200


class TestRecommendValidation:
    """요청 유효성 검사 테스트."""

    async def test_missing_required_fields(self, client):
        """필수 필드 누락 → 422."""
        resp = await client.post("/api/v1/recommend", json={"user": {}})
        assert resp.status_code == 422

    async def test_invalid_gender(self, client):
        """잘못된 gender 값 → 422."""
        payload = {
            "user": {
                "user_id": 1,
                "gender": "X",
                "age": 30,
                "weight_kg": 70.0,
                "body_fat_pct": 15.0,
                "cluster_id": 0,
            }
        }
        resp = await client.post("/api/v1/recommend", json=payload)
        assert resp.status_code == 422

    async def test_age_out_of_range(self, client):
        """age 범위 초과 → 422."""
        payload = {
            "user": {
                "user_id": 1,
                "gender": "M",
                "age": 5,
                "weight_kg": 70.0,
                "body_fat_pct": 15.0,
                "cluster_id": 0,
            }
        }
        resp = await client.post("/api/v1/recommend", json=payload)
        assert resp.status_code == 422

    async def test_invalid_session_date_format(self, client, valid_user):
        """잘못된 날짜 형식 → 422."""
        payload = {
            "user": valid_user,
            "session_date": "March 22 2026",
        }
        resp = await client.post("/api/v1/recommend", json=payload)
        assert resp.status_code == 422

    async def test_session_number_zero(self, client, valid_user):
        """session_number=0 → 422."""
        payload = {
            "user": valid_user,
            "session_number": 0,
        }
        resp = await client.post("/api/v1/recommend", json=payload)
        assert resp.status_code == 422

    async def test_invalid_split_pattern(self, client, valid_user):
        """존재하지 않는 split_pattern → 422."""
        user = {**valid_user, "split_pattern": "5_split"}
        payload = {"user": user}
        resp = await client.post("/api/v1/recommend", json=payload)
        assert resp.status_code == 422

    async def test_cluster_id_out_of_range(self, client, valid_user):
        """cluster_id > 5 → 422."""
        user = {**valid_user, "cluster_id": 10}
        payload = {"user": user}
        resp = await client.post("/api/v1/recommend", json=payload)
        assert resp.status_code == 422
