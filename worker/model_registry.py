"""모델 버전 관리 — 듀얼 모드 (MLflow / 파일 기반).

MOOBEAN_MLFLOW_TRACKING_URI가 설정되면 MLflow Model Registry 사용,
미설정이면 기존 파일 기반 (versions.json) 방식으로 동작.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


logger = logging.getLogger(__name__)

VERSIONS_FILE = "versions.json"
MODEL_FILENAME = "exercise_bandit_model.pkl"
METRICS_FILENAME = "exercise_bandit_metrics.json"
MLFLOW_MODEL_NAME = "moobean-exercise-bandit"


# ── 모드 판별 ──────────────────────────────────────────────────────


def _use_mlflow() -> bool:
    """MLflow 사용 여부 판단."""
    return bool(os.environ.get("MOOBEAN_MLFLOW_TRACKING_URI", ""))


def _get_mlflow_client():
    """MLflow 클라이언트 반환 (lazy import)."""
    import mlflow
    from mlflow.tracking import MlflowClient

    mlflow.set_tracking_uri(os.environ["MOOBEAN_MLFLOW_TRACKING_URI"])
    return MlflowClient()


# ── 파일 기반 (기존) ───────────────────────────────────────────────


def _versions_path(artifacts_dir: str) -> Path:
    return Path(artifacts_dir) / VERSIONS_FILE


def _load_versions_file(artifacts_dir: str) -> dict[str, Any]:
    """versions.json 로드. 없으면 빈 구조 반환."""
    path = _versions_path(artifacts_dir)
    if not path.exists():
        return {"current": None, "history": []}
    return json.loads(path.read_text(encoding="utf-8"))


def _save_versions_file(artifacts_dir: str, versions: dict[str, Any]) -> None:
    """versions.json 저장."""
    path = _versions_path(artifacts_dir)
    path.write_text(json.dumps(versions, indent=2, ensure_ascii=False), encoding="utf-8")


# ── MLflow 기반 ────────────────────────────────────────────────────


def _load_versions_mlflow() -> dict[str, Any]:
    """MLflow Model Registry에서 버전 정보 로드."""
    client = _get_mlflow_client()

    try:
        versions_list = client.search_model_versions(f"name='{MLFLOW_MODEL_NAME}'")
    except Exception:
        logger.warning("MLflow model '%s' not found, returning empty", MLFLOW_MODEL_NAME)
        return {"current": None, "history": []}

    # production alias가 가리키는 버전이 current
    current = None
    try:
        prod_version = client.get_model_version_by_alias(MLFLOW_MODEL_NAME, "production")
        current = prod_version.tags.get("version_name", f"v{prod_version.version}")
    except Exception:
        pass

    history = []
    for mv in sorted(versions_list, key=lambda v: int(v.version)):
        history.append({
            "version": mv.tags.get("version_name", f"v{mv.version}"),
            "created_at": mv.tags.get("created_at", ""),
            "metrics": json.loads(mv.tags.get("metrics", "{}")),
            "source": mv.tags.get("source", "unknown"),
            "mlflow_version": mv.version,
        })

    return {"current": current, "history": history}


def _register_version_mlflow(
    run_id: str,
    version_name: str,
    metrics: dict[str, float],
    source: str = "retrain",
) -> dict[str, Any]:
    """MLflow에 모델 등록 + production alias 설정."""
    import mlflow

    client = _get_mlflow_client()

    # 등록된 모델이 없으면 생성
    try:
        client.get_registered_model(MLFLOW_MODEL_NAME)
    except Exception:
        client.create_registered_model(
            MLFLOW_MODEL_NAME,
            description="Moobean Exercise LinUCB Recommendation Model",
        )

    # run의 아티팩트를 모델로 등록
    result = mlflow.register_model(
        model_uri=f"runs:/{run_id}/model",
        name=MLFLOW_MODEL_NAME,
    )

    # 메타데이터 태그
    client.set_model_version_tag(MLFLOW_MODEL_NAME, result.version, "version_name", version_name)
    client.set_model_version_tag(MLFLOW_MODEL_NAME, result.version, "metrics", json.dumps(metrics))
    client.set_model_version_tag(MLFLOW_MODEL_NAME, result.version, "source", source)
    client.set_model_version_tag(
        MLFLOW_MODEL_NAME, result.version, "created_at",
        datetime.now(timezone.utc).isoformat(),
    )

    # production alias 설정
    client.set_registered_model_alias(MLFLOW_MODEL_NAME, "production", result.version)

    logger.info("MLflow: registered %s as version %s (production)", version_name, result.version)
    return _load_versions_mlflow()


def _get_version_model_path_mlflow(version_name: str) -> str:
    """MLflow에서 아티팩트 다운로드 후 로컬 경로 반환."""
    import mlflow

    client = _get_mlflow_client()

    # version_name으로 MLflow 버전 번호 찾기
    versions_list = client.search_model_versions(f"name='{MLFLOW_MODEL_NAME}'")
    target_mv = None
    for mv in versions_list:
        if mv.tags.get("version_name") == version_name:
            target_mv = mv
            break

    if target_mv is None:
        raise ValueError(f"MLflow version not found for {version_name}")

    # 아티팩트 다운로드 → 로컬 경로
    local_dir = mlflow.artifacts.download_artifacts(
        artifact_uri=f"models:/{MLFLOW_MODEL_NAME}/{target_mv.version}",
    )
    local_model_path = Path(local_dir) / MODEL_FILENAME
    if local_model_path.exists():
        return str(local_model_path)

    # model/ 서브디렉토리에 있을 수 있음
    alt_path = Path(local_dir) / "model" / MODEL_FILENAME
    if alt_path.exists():
        return str(alt_path)

    raise FileNotFoundError(f"Model file not found in downloaded artifacts: {local_dir}")


def _rollback_mlflow(target_version: str) -> dict[str, Any]:
    """MLflow production alias를 대상 버전으로 변경."""
    client = _get_mlflow_client()

    versions_list = client.search_model_versions(f"name='{MLFLOW_MODEL_NAME}'")
    target_mv = None
    for mv in versions_list:
        if mv.tags.get("version_name") == target_version:
            target_mv = mv
            break

    if target_mv is None:
        raise ValueError(f"MLflow version not found for {target_version}")

    client.set_registered_model_alias(MLFLOW_MODEL_NAME, "production", target_mv.version)
    logger.info("MLflow: rolled back to %s (version %s)", target_version, target_mv.version)
    return _load_versions_mlflow()


# ── 공개 API (듀얼 모드) ──────────────────────────────────────────


def load_versions(artifacts_dir: str) -> dict[str, Any]:
    """버전 정보 로드. MLflow 활성 시 레지스트리, 아니면 versions.json."""
    if _use_mlflow():
        return _load_versions_mlflow()
    return _load_versions_file(artifacts_dir)


def save_versions(artifacts_dir: str, versions: dict[str, Any]) -> None:
    """versions.json 저장 (파일 모드 전용, MLflow 모드에서는 no-op)."""
    if _use_mlflow():
        return
    _save_versions_file(artifacts_dir, versions)


def register_version(
    artifacts_dir: str,
    version_name: str,
    metrics: dict[str, float],
    source: str = "retrain",
    *,
    run_id: str | None = None,
) -> dict[str, Any]:
    """새 버전 등록.

    MLflow 모드: run_id 필수, MLflow Model Registry에 등록.
    파일 모드: versions.json에 추가.
    """
    if _use_mlflow():
        if run_id is None:
            raise ValueError("run_id is required for MLflow mode")
        return _register_version_mlflow(run_id, version_name, metrics, source)

    versions = _load_versions_file(artifacts_dir)
    entry = {
        "version": version_name,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "metrics": metrics,
        "source": source,
    }
    versions["history"].append(entry)
    versions["current"] = version_name
    _save_versions_file(artifacts_dir, versions)
    return versions


def save_model_version(
    artifacts_dir: str,
    version_name: str,
    model_pkl_path: str,
    metrics_json_path: str,
    retrain_meta: dict[str, Any] | None = None,
) -> Path:
    """모델 파일을 버전 디렉토리로 복사 (파일 모드).

    MLflow 모드에서는 retrain.py가 mlflow.log_artifacts()로 직접 저장하므로,
    이 함수는 파일 모드에서만 실제 복사를 수행한다.
    """
    version_dir = Path(artifacts_dir) / version_name
    version_dir.mkdir(parents=True, exist_ok=True)

    shutil.copy2(model_pkl_path, version_dir / MODEL_FILENAME)
    shutil.copy2(metrics_json_path, version_dir / METRICS_FILENAME)

    if retrain_meta is not None:
        meta_path = version_dir / "retrain_meta.json"
        meta_path.write_text(json.dumps(retrain_meta, indent=2, ensure_ascii=False), encoding="utf-8")

    return version_dir


def get_version_model_path(artifacts_dir: str, version_name: str) -> str:
    """특정 버전의 모델 .pkl 경로 반환.

    MLflow 모드: 아티팩트 다운로드 후 로컬 경로 반환.
    파일 모드: 디렉토리 기반 경로 조합.
    """
    if _use_mlflow():
        return _get_version_model_path_mlflow(version_name)
    return str(Path(artifacts_dir) / version_name / MODEL_FILENAME)


def rollback(artifacts_dir: str, target_version: str) -> dict[str, Any]:
    """특정 버전으로 롤백.

    MLflow 모드: production alias 변경.
    파일 모드: versions.json의 current 변경.
    """
    if _use_mlflow():
        return _rollback_mlflow(target_version)

    versions = _load_versions_file(artifacts_dir)

    version_names = [h["version"] for h in versions["history"]]
    if target_version not in version_names:
        raise ValueError(f"Version {target_version} not found in history")

    model_path = Path(artifacts_dir) / target_version / MODEL_FILENAME
    if not model_path.exists():
        raise FileNotFoundError(f"Model file not found: {model_path}")

    versions["current"] = target_version
    _save_versions_file(artifacts_dir, versions)
    return versions
