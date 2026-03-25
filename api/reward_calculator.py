"""세션 피드백 → 운동별 reward 계산.

학습 파이프라인(model/training/rewards.py)의 4-signal 구조와 동일한 신호를 생성한다.
재학습 시 best_weights(현재 retention-only [1,0,0,0])로 가중합하여 최종 보상을 산출.
"""

from __future__ import annotations


def compute_reward_signals(
    exercises_completed: list[str],
    exercises_skipped: list[str],
    completed: bool,
    perceived_rpe: float | None,
    target_rpe: float = 6.5,
) -> dict[str, dict[str, float]]:
    """피드백에서 운동별 4-signal 보상을 계산한다.

    학습 파이프라인과 동일한 신호 구조:
        r_retention: 완료 운동 = 1.0, 스킵 = 0.0
        r_rpe: RPE 적합도 (target 대비 편차 기반)
        r_complete: 세션 완료 = 1.0, 미완료 = 0.5
        r_overload: 단일 세션에서 측정 불가 → 중립 0.5

    Args:
        exercises_completed: 완료한 운동 ID 목록.
        exercises_skipped: 건너뛴 운동 ID 목록.
        completed: 세션 전체 완료 여부.
        perceived_rpe: 유저가 보고한 RPE (None이면 RPE 항 중립).
        target_rpe: 클러스터 RPE 목표치.

    Returns:
        {exercise_id: {r_retention, r_rpe, r_complete, r_overload}} 매핑.
    """
    r_complete = 1.0 if completed else 0.5

    r_rpe = 0.5
    if perceived_rpe is not None:
        deviation = abs(perceived_rpe - target_rpe)
        rpe_half = 2.0
        r_rpe = max(0.0, 1.0 - max(0, deviation - rpe_half) / rpe_half)

    r_overload = 0.5  # 단일 세션 피드백으로는 측정 불가

    signals: dict[str, dict[str, float]] = {}
    for ex_id in exercises_completed:
        signals[ex_id] = {
            "r_retention": 1.0,
            "r_rpe": round(r_rpe, 4),
            "r_complete": round(r_complete, 4),
            "r_overload": r_overload,
        }
    for ex_id in exercises_skipped:
        signals[ex_id] = {
            "r_retention": 0.0,
            "r_rpe": 0.0,
            "r_complete": 0.0,
            "r_overload": 0.0,
        }

    return signals


def compute_rewards(
    exercises_completed: list[str],
    exercises_skipped: list[str],
    completed: bool,
    perceived_rpe: float | None,
    target_rpe: float = 6.5,
    weights: list[float] | None = None,
) -> dict[str, float]:
    """피드백에서 운동별 최종 보상을 계산한다 (하위 호환).

    Args:
        exercises_completed: 완료한 운동 ID 목록.
        exercises_skipped: 건너뛴 운동 ID 목록.
        completed: 세션 전체 완료 여부.
        perceived_rpe: 유저가 보고한 RPE.
        target_rpe: 클러스터 RPE 목표치.
        weights: [w_retention, w_rpe, w_complete, w_overload] (None이면 retention-only).

    Returns:
        {exercise_id: reward} 매핑. 0.0~1.0 범위.
    """
    if weights is None:
        weights = [1.0, 0.0, 0.0, 0.0]

    signals = compute_reward_signals(
        exercises_completed, exercises_skipped,
        completed, perceived_rpe, target_rpe,
    )

    signal_keys = ["r_retention", "r_rpe", "r_complete", "r_overload"]
    rewards: dict[str, float] = {}
    for ex_id, sigs in signals.items():
        reward = sum(w * sigs[k] for w, k in zip(weights, signal_keys))
        rewards[ex_id] = round(reward, 4)

    return rewards
