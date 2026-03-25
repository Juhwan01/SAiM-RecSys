"""배치 재학습 파이프라인 — 원본 + 피드백 데이터 머지 → 학습 → 평가 → 배포.

기존 model/training/pipeline.py의 train_and_evaluate, save_artifacts를 재활용한다.
MLflow 활성 시 실험 추적 + 아티팩트 로깅을 자동으로 수행한다.
"""

from __future__ import annotations

import json
import logging
import os
import tempfile
import time
from contextlib import nullcontext
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from model.training.features import build_user_feature_matrix
from model.training.pipeline import save_artifacts, train_and_evaluate
from model.training.rewards import extract_exercise_rewards, compute_composite_reward
from model.shared.utils import load_catalogs
from api.notifications import send_slack_sync
from worker.model_registry import (
    _use_mlflow,
    load_versions,
    register_version,
    save_model_version,
)

logger = logging.getLogger(__name__)


def _get_slack_url() -> str:
    """환경변수에서 Slack Webhook URL을 읽는다."""
    import os
    return os.environ.get("MOOBEAN_SLACK_WEBHOOK_URL", "")


def _generate_version_name() -> str:
    """현재 시각 기반 버전명 생성."""
    now = datetime.now(timezone.utc)
    seq = len(load_versions("model/artifacts").get("history", [])) + 1
    return f"v{seq}_{now.strftime('%Y%m%d')}"


def _load_original_training_data(
    data_dir: str = "data",
) -> tuple[pd.DataFrame, np.ndarray, list[str], dict[str, int], dict[int, set[str]]]:
    """원본 학습 데이터 로드 (sessions_rulebased.json 기반)."""
    sessions_path = Path(data_dir) / "sessions_gate3.json"
    users_path = Path(data_dir) / "moobean_final_users.csv"
    ba_path = Path(data_dir) / "user_ba_features.csv"
    catalog_path = Path(data_dir) / "exercise_catalog.json"

    with open(sessions_path, encoding="utf-8") as f:
        sessions_data = json.load(f)

    users_df = pd.read_csv(users_path)
    ba_df = pd.read_csv(ba_path)

    with open(catalog_path, encoding="utf-8") as f:
        catalog = json.load(f)

    exercise_name_to_id = {e["name"]: e["id"] for e in catalog}
    exercise_ids = sorted({e["id"] for e in catalog})
    exercise_id_to_idx = {eid: i for i, eid in enumerate(exercise_ids)}

    catalogs = load_catalogs(data_dir)

    rewards_df = extract_exercise_rewards(
        sessions_data, users_df, catalogs["cluster_behavior"], exercise_name_to_id,
    )

    feature_matrix, scaler_hm, scaler_ba, _ = build_user_feature_matrix(users_df, ba_df)

    # test_positives: 유저별 positive exercise 집합
    positive_mask = rewards_df.groupby("user_id")["exercise_id"].apply(set)
    test_positives = positive_mask.to_dict()

    return rewards_df, feature_matrix, exercise_ids, exercise_id_to_idx, test_positives, scaler_hm, scaler_ba


def _feedback_to_rewards_df(feedback_rows: list[dict]) -> pd.DataFrame:
    """DB 피드백 행 → rewards DataFrame 형식으로 변환.

    두 가지 피드백 포맷을 지원한다:
    - 신규 (4-signal): rewards={ex_id: {r_retention, r_rpe, r_complete, r_overload}}
    - 레거시 (scalar): rewards={ex_id: float}

    Args:
        feedback_rows: [{user_id, rewards: {...}, ...}]

    Returns:
        DataFrame with columns: user_id, exercise_id, r_retention, r_rpe, r_complete, r_overload
    """
    from model.training.rewards import SIGNAL_COLS

    rows = []
    for fb in feedback_rows:
        user_id = fb["user_id"]
        for ex_id, reward_data in fb["rewards"].items():
            if isinstance(reward_data, dict):
                rows.append({
                    "user_id": user_id,
                    "exercise_id": ex_id,
                    **{col: reward_data.get(col, 0.0) for col in SIGNAL_COLS},
                })
            else:
                rows.append({
                    "user_id": user_id,
                    "exercise_id": ex_id,
                    "r_retention": float(reward_data),
                    "r_rpe": 0.5,
                    "r_complete": 0.5,
                    "r_overload": 0.5,
                })

    if not rows:
        return pd.DataFrame(columns=["user_id", "exercise_id"] + SIGNAL_COLS)

    return pd.DataFrame(rows)


def run_retrain(
    feedback_rows: list[dict],
    data_dir: str = "data",
    artifacts_dir: str = "model/artifacts",
    quality_threshold: float = 0.02,
    best_weights: list[float] | None = None,
    best_alpha: float = 0.5,
) -> dict[str, Any]:
    """배치 재학습 실행.

    Args:
        feedback_rows: DB에서 가져온 미사용 피드백 ({user_id, rewards, ...}).
        data_dir: 데이터 디렉토리.
        artifacts_dir: 모델 아티팩트 디렉토리.
        quality_threshold: 현재 모델 대비 최소 허용 성능 하락폭.
        best_weights: reward 가중치 [w_ret, w_rpe, w_comp, w_ovl].
        best_alpha: LinUCB alpha.

    Returns:
        재학습 결과 {status, version, metrics, ...}.
    """
    if best_weights is None:
        best_weights = [0.25, 0.25, 0.25, 0.25]

    start_time = time.time()
    version_name = _generate_version_name()

    logger.info("Retrain started: %s, feedback_count=%d", version_name, len(feedback_rows))

    # MLflow 실험 추적 (활성 시에만)
    use_mlflow = _use_mlflow()
    if use_mlflow:
        import mlflow

        mlflow.set_tracking_uri(os.environ["MOOBEAN_MLFLOW_TRACKING_URI"])
        exp_name = os.environ.get("MOOBEAN_MLFLOW_EXPERIMENT_NAME", "moobean-exercise-bandit")
        mlflow.set_experiment(exp_name)
        run_context = mlflow.start_run(run_name=version_name)
    else:
        run_context = nullcontext()

    with run_context as run:
        # 1. 원본 데이터 로드
        (
            original_rewards_df, feature_matrix, exercise_ids,
            exercise_id_to_idx, test_positives, scaler_hm, scaler_ba,
        ) = _load_original_training_data(data_dir)

        # 2. 현재 모델 성능 확인
        versions = load_versions(artifacts_dir)
        current_hit5 = 0.0
        if versions["current"] and versions["history"]:
            current_entry = next(
                (h for h in versions["history"] if h["version"] == versions["current"]),
                None,
            )
            if current_entry:
                current_hit5 = current_entry.get("metrics", {}).get("hit5", 0.0)

        # 3. 피드백 → 원본 데이터 머지
        if feedback_rows:
            feedback_rewards_df = _feedback_to_rewards_df(feedback_rows)
            feedback_rewards_df = feedback_rewards_df[
                feedback_rewards_df["exercise_id"].isin(exercise_id_to_idx)
            ]
            if not feedback_rewards_df.empty:
                combined_rewards_df = pd.concat(
                    [original_rewards_df, feedback_rewards_df],
                    ignore_index=True,
                )
                logger.info("Merged %d feedback rewards into training data", len(feedback_rewards_df))
            else:
                combined_rewards_df = original_rewards_df
        else:
            combined_rewards_df = original_rewards_df

        # MLflow: 파라미터 로깅
        if use_mlflow:
            mlflow.log_params({
                "alpha": best_alpha,
                "weights": str(best_weights),
                "quality_threshold": quality_threshold,
                "batch_mode": "single_pass",
                "feedback_count": len(feedback_rows),
                "previous_version": versions.get("current", "none"),
                "previous_hit5": current_hit5,
            })

        # 4. 학습 (원본 + 피드백 머지 데이터)
        hit5, new_model = train_and_evaluate(
            combined_rewards_df, feature_matrix, exercise_ids,
            exercise_id_to_idx, test_positives,
            weights=best_weights, alpha=best_alpha, k=5,
        )

        elapsed = round(time.time() - start_time, 1)
        metrics = {"hit5": round(hit5, 4), "feedback_count": len(feedback_rows)}

        # MLflow: 메트릭 로깅
        if use_mlflow:
            mlflow.log_metrics({
                "hit5": round(hit5, 4),
                "elapsed_seconds": elapsed,
            })

        # 5. Quality Gate
        if hit5 < current_hit5 - quality_threshold:
            logger.warning(
                "Quality gate FAILED: new=%.4f < current=%.4f - %.4f",
                hit5, current_hit5, quality_threshold,
            )
            if use_mlflow:
                mlflow.set_tag("status", "rejected")
            send_slack_sync(
                _get_slack_url(),
                f"Quality Gate 실패: Hit@5={hit5:.4f} < 임계값 {current_hit5 - quality_threshold:.4f} (현재 {current_hit5:.4f})",
                level="warning",
            )
            return {
                "status": "rejected",
                "version": version_name,
                "reason": f"hit5={hit5:.4f} < threshold={current_hit5 - quality_threshold:.4f}",
                "metrics": metrics,
                "elapsed_seconds": elapsed,
            }

        # 6. 모델 저장
        with tempfile.TemporaryDirectory() as tmp_dir:
            save_artifacts(
                new_model, metrics, scaler_hm, scaler_ba,
                exercise_ids, exercise_id_to_idx, best_weights,
                output_dir=tmp_dir,
            )

            # MLflow: 아티팩트 로깅
            if use_mlflow:
                mlflow.log_artifacts(tmp_dir, artifact_path="model")
                mlflow.set_tag("status", "deployed")

            # 파일 모드: 버전 디렉토리로 복사
            if not use_mlflow:
                save_model_version(
                    artifacts_dir, version_name,
                    model_pkl_path=str(Path(tmp_dir) / "exercise_bandit_model.pkl"),
                    metrics_json_path=str(Path(tmp_dir) / "exercise_bandit_metrics.json"),
                    retrain_meta={
                        "weights": best_weights,
                        "alpha": best_alpha,
                        "feedback_count": len(feedback_rows),
                        "elapsed_seconds": elapsed,
                        "previous_version": versions.get("current"),
                        "previous_hit5": current_hit5,
                    },
                )

        # 7. 레지스트리 갱신
        run_id = run.info.run_id if run is not None else None
        register_version(artifacts_dir, version_name, metrics, source="retrain", run_id=run_id)

        logger.info(
            "Retrain SUCCESS: %s, hit5=%.4f, elapsed=%.1fs",
            version_name, hit5, elapsed,
        )
        send_slack_sync(
            _get_slack_url(),
            f"재학습 성공: {version_name} (Hit@5={hit5:.4f}, {elapsed}s, 피드백 {len(feedback_rows)}건)",
            level="info",
        )

        return {
            "status": "deployed",
            "version": version_name,
            "previous_version": versions.get("current"),
            "metrics": metrics,
            "elapsed_seconds": elapsed,
        }


def _fetch_feedback_sync(db_url: str) -> list[dict]:
    """Sync wrapper: DB에서 미사용 피드백 조회."""
    from worker.db_client import fetch_feedback_sync

    return fetch_feedback_sync(db_url)


def _check_api_health(api_url: str = "http://api:8000") -> bool:
    """배포 후 API 헬스 체크."""
    import urllib.request

    try:
        resp = urllib.request.urlopen(f"{api_url}/ready", timeout=5)
        return resp.status == 200
    except Exception:
        return False


def main():
    """Redis pub/sub 구독 루프 — 'moobean:retrain' 메시지 대기."""
    import os
    import redis as sync_redis

    redis_url = os.environ.get("MOOBEAN_REDIS_URL", "redis://localhost:6379/0")
    db_url = os.environ.get("MOOBEAN_DATABASE_URL", "")
    # asyncpg → psycopg2 동기 드라이버 변환 (DB 조회용)
    sync_db_url = db_url.replace("+asyncpg", "") if db_url else ""

    if not redis_url:
        logger.error("MOOBEAN_REDIS_URL not set, worker cannot start")
        return

    r = sync_redis.from_url(redis_url, decode_responses=True)
    pubsub = r.pubsub()
    pubsub.subscribe("moobean:retrain")

    logger.info("Worker started, subscribing to moobean:retrain")

    for message in pubsub.listen():
        if message["type"] != "message":
            continue

        logger.info("Retrain triggered: %s", message["data"])
        try:
            feedback_rows = _fetch_feedback_sync(db_url)
            result = run_retrain(feedback_rows=feedback_rows)
            logger.info("Retrain result: %s", result)

            if result["status"] == "deployed":
                # API 인스턴스에 모델 교체 알림
                r.publish("moobean:model-reload", result["version"])

                # 자동 롤백: 3분 후 헬스 체크
                logger.info("Post-deployment monitoring: waiting 180s...")
                time.sleep(180)

                if _check_api_health():
                    logger.info("Post-deployment health check PASSED for %s", result["version"])
                else:
                    previous = result.get("previous_version")
                    if previous:
                        logger.warning(
                            "Post-deployment health check FAILED, rolling back to %s",
                            previous,
                        )
                        from worker.model_registry import rollback as do_rollback
                        do_rollback("model/artifacts", previous)
                        r.publish("moobean:model-reload", previous)
                        send_slack_sync(
                            _get_slack_url(),
                            f"자동 롤백: {result['version']} → {previous} (헬스 체크 실패)",
                            level="warning",
                        )
                    else:
                        logger.error("Health check failed but no previous version to rollback to")

        except Exception as exc:
            logger.exception("Retrain failed")
            send_slack_sync(
                _get_slack_url(),
                f"재학습 실패: {exc!r}"[:200],
                level="error",
            )


if __name__ == "__main__":
    main()
