# Moobean Exercise Recommender API

Exercise-Level LinUCB 기반 운동 추천 마이크로서비스.

## 아키텍처

```
Client
  │
  ▼
FastAPI (stateless × N)
  ├─ POST /api/v1/recommend   ← 운동 세션 추천
  ├─ POST /api/v1/feedback    ← 유저 피드백 수집
  ├─ POST /api/v1/substitute/candidates ← 대체 운동 후보
  ├─ POST /api/v1/substitute/apply      ← 대체 적용 + 처방 재계산
  ├─ GET  /health, /ready     ← 프로브
  ├─ GET  /metrics            ← Prometheus
  └─ GET  /admin/*            ← 모델 관리
  │
  ├─ Redis (캐시 + pub/sub)
  ├─ PostgreSQL (피드백 저장)
  └─ model/artifacts/ (모델 버전)
```

API 서버는 **stateless** — 수평 확장 가능. 모델은 읽기 전용으로 로드.

## 빠른 시작

### 로컬 (Redis/DB 없이)

```bash
# 의존성 설치
uv sync --extra api

# 서버 시작 (캐시/DB 비활성)
MOOBEAN_REDIS_URL="" MOOBEAN_DATABASE_URL="" \
  uv run uvicorn api.main:app --reload --port 8000
```

### Docker Compose (전체 스택)

```bash
docker compose up --build
# api (8000) + worker + postgres (5432) + redis (6379)
```

### DB 마이그레이션

```bash
# PostgreSQL 실행 후
export MOOBEAN_DATABASE_URL=postgresql+asyncpg://moobean:moobean@localhost:5432/moobean
uv run alembic upgrade head
```

## 환경변수

| 변수 | 기본값 | 설명 |
|------|--------|------|
| `MOOBEAN_ENGINE_TYPE` | `linucb` | 추천 엔진 타입 (팩토리 선택) |
| `MOOBEAN_MODEL_PATH` | `model/artifacts/exercise_bandit_model.pkl` | 모델 파일 경로 |
| `MOOBEAN_CATALOG_DIR` | `data` | 카탈로그 JSON 디렉토리 |
| `MOOBEAN_MODEL_VERSION` | `v2_20260322` | 현재 모델 버전 태그 (v1_20260319는 레거시 55-arm) |
| `MOOBEAN_HOST` | `0.0.0.0` | 서버 바인드 주소 |
| `MOOBEAN_PORT` | `8000` | 서버 포트 |
| `MOOBEAN_INFERENCE_WORKERS` | `4` | 추론 스레드풀 크기 |
| `MOOBEAN_REDIS_URL` | `redis://localhost:6379/0` | Redis 연결 (빈 문자열 = 비활성) |
| `MOOBEAN_CACHE_TTL_SECONDS` | `300` | 추천 캐시 TTL (초) |
| `MOOBEAN_DATABASE_URL` | `` | PostgreSQL 연결 (빈 문자열 = 비활성) |
| `MOOBEAN_DB_POOL_SIZE` | `10` | DB 커넥션 풀 크기 |
| `MOOBEAN_DB_MAX_OVERFLOW` | `20` | DB 커넥션 풀 최대 초과 수 |
| `MOOBEAN_ADMIN_API_KEY` | `` | Admin API key (빈 문자열 = 인증 스킵) |
| `MOOBEAN_SLACK_WEBHOOK_URL` | `` | Slack Webhook URL (빈 문자열 = 알림 비활성) |

`.env` 파일 지원. `.env.example` 참고.

## 보안

### Admin API Key

`/admin/*` 엔드포인트는 `X-Admin-API-Key` 헤더로 보호된다.

```bash
# .env에 설정
MOOBEAN_ADMIN_API_KEY=my-secret-key

# 요청 시
curl -H "X-Admin-API-Key: my-secret-key" http://localhost:8000/admin/versions
```

`MOOBEAN_ADMIN_API_KEY`가 빈 문자열이면 인증을 스킵한다 (개발 모드).

### Rate Limiting

IP 기반 요청 제한 (slowapi):

| 엔드포인트 | 제한 |
|-----------|------|
| `POST /api/v1/recommend` | 60/분 |
| `POST /api/v1/feedback` | 30/분 |
| `POST /api/v1/substitute/*` | 60/분 |
| `/admin/*` | 60/분 |

초과 시 `429 Too Many Requests` 반환.

## API 엔드포인트

### POST /api/v1/recommend

운동 세션 추천. 유저 프로파일 21d 컨텍스트로 LinUCB 추론 후 9단계 세션 조립.

**요청**
```json
{
  "user": {
    "user_id": 42,
    "gender": "M",
    "age": 28,
    "weight_kg": 75.0,
    "body_fat_pct": 18.5,
    "cluster_id": 2,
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
    "effective_volume": 80.0,
    "completion_rate": 0.85,
    "split_pattern": "ppl"
  },
  "session_number": 1,
  "session_date": "2026-03-20",
  "seed": 42
}
```

**유저 컨텍스트 필드**

| 필드 | 타입 | 범위 | 설명 |
|------|------|------|------|
| `user_id` | int | - | 유저 고유 ID |
| `gender` | "M" \| "F" | - | 성별 |
| `age` | int | 10~100 | 나이 |
| `weight_kg` | float | 30~200 | 체중 (kg) |
| `body_fat_pct` | float | 3~60 | 체지방률 (%) |
| `cluster_id` | int | 0~5 | K-Prototypes 클러스터 ID |
| `goal_weight` | 0 \| 1 | - | 감량 목표 |
| `goal_strength` | 0 \| 1 | - | 근력 목표 |
| `goal_health` | 0 \| 1 | - | 건강 목표 |
| `has_injury` | 0 \| 1 | - | 부상 여부 |
| `pain_back` | 0 \| 1 | - | 허리 통증 |
| `pain_knee` | 0 \| 1 | - | 무릎 통증 |
| `pain_hip` | 0 \| 1 | - | 고관절 통증 |
| `lifestyle_active` | 0 \| 1 | - | 활동적 생활 |
| `weekly_sessions` | float | 0~14 | 주당 세션 수 (기본 3.0) |
| `avg_rpe` | float | 1~10 | 평균 RPE (기본 5.5) |
| `effective_volume` | float | 0~ | 유효 볼륨 (기본 50.0) |
| `completion_rate` | float | 0~1 | 세션 완주율 (기본 0.5) |
| `split_pattern` | string | 아래 참고 | 분할 패턴 (기본 "full_body") |

`split_pattern` 값: `full_body`, `2_split`, `3_split`, `ppl`, `4_split`

**응답**
```json
{
  "request_id": "a1c2b483-...",
  "model_version": "v2_20260322",
  "session": {
    "session_index": 1,
    "date": "2026-03-20",
    "completed": true,
    "exercises": [
      {
        "exercise": "바벨벤치프레스",
        "exercise_id": "EX16",
        "order": 1,
        "sets": [
          {"set_no": 1, "label": "warm_up", "reps": 11, "rpe": 4.7, "rest_sec": 90},
          {"set_no": 2, "label": "working", "reps": 4, "rpe": 8.3, "rest_sec": 180},
          {"set_no": 3, "label": "working", "reps": 6, "rpe": 7.6, "rest_sec": 180},
          {"set_no": 4, "label": "back_off", "reps": 8, "rpe": 7.0, "rest_sec": 120}
        ],
        "rest_sec": 120
      }
    ]
  },
  "ucb_scores_top10": [
    {"exercise_id": "EX38", "score": 0.9583}
  ]
}
```

### POST /api/v1/feedback

세션 완료 후 유저 피드백 수집. DB 필수 (미설정 시 503).

**요청**
```json
{
  "recommendation_id": "a1c2b483-...",
  "user_id": 42,
  "completed": true,
  "perceived_rpe": 7.2,
  "exercises_completed": ["EX16", "EX32", "EX43"],
  "exercises_skipped": ["EX38"]
}
```

**응답**
```json
{
  "status": "accepted",
  "rewards_computed": {
    "EX16": 0.835,
    "EX32": 0.835,
    "EX43": 0.835,
    "EX38": 0.0
  }
}
```

**Reward 계산 로직**: `0.7 * completion_score + 0.3 * rpe_adherence_score`. Skipped = 0.0.

### POST /api/v1/substitute/candidates

추천된 세션에서 특정 운동의 대체 후보를 유사도 순으로 반환.

**요청**
```json
{
  "user": {
    "user_id": 42,
    "gender": "M",
    "age": 28,
    "weight_kg": 75.0,
    "body_fat_pct": 18.5,
    "cluster_id": 2,
    "goal_strength": 1,
    "has_injury": 0,
    "lifestyle_active": 1,
    "weekly_sessions": 4.0,
    "avg_rpe": 6.5,
    "effective_volume": 80.0,
    "completion_rate": 0.85,
    "split_pattern": "ppl"
  },
  "session": {
    "session_index": 1,
    "date": "2026-03-22",
    "completed": true,
    "exercises": [
      {"exercise": "백스쿼트", "exercise_id": "EX01", "order": 1, "sets": [], "rest_sec": 120},
      {"exercise": "레그프레스", "exercise_id": "EX03", "order": 2, "sets": [], "rest_sec": 90}
    ]
  },
  "exercise_id": "EX01"
}
```

**응답**
```json
{
  "original": {
    "exercise_id": "EX01",
    "name": "백스쿼트",
    "en": "Barbell Back Squat",
    "similarity": 1.0,
    "mechanic": "compound",
    "equipment": "barbell",
    "level": "intermediate"
  },
  "candidates": [
    {
      "exercise_id": "EX02",
      "name": "프론트스쿼트",
      "en": "Barbell Front Squat",
      "similarity": 0.8750,
      "mechanic": "compound",
      "equipment": "barbell",
      "level": "intermediate"
    }
  ]
}
```

### POST /api/v1/substitute/apply

세션 내 운동을 대체하고, 대체 운동의 mechanic에 맞게 세트/렙/RPE를 재계산한 새 세션을 반환.

**요청**
```json
{
  "user": { "..." : "위와 동일" },
  "session": { "..." : "위와 동일" },
  "original_id": "EX01",
  "substitute_id": "EX02"
}
```

**응답**
```json
{
  "session": {
    "session_index": 1,
    "date": "2026-03-22",
    "completed": true,
    "exercises": [
      {
        "exercise": "프론트스쿼트",
        "exercise_id": "EX02",
        "order": 1,
        "sets": [
          {"set_no": 1, "label": "warm_up", "reps": 10, "rpe": 5.2, "rest_sec": 90},
          {"set_no": 2, "label": "working", "reps": 5, "rpe": 8.1, "rest_sec": 180},
          {"set_no": 3, "label": "working", "reps": 5, "rpe": 8.4, "rest_sec": 180},
          {"set_no": 4, "label": "back_off", "reps": 7, "rpe": 6.8, "rest_sec": 120}
        ],
        "rest_sec": 120
      },
      {
        "exercise": "레그프레스",
        "exercise_id": "EX03",
        "order": 2,
        "sets": [{"set_no": 1, "label": "warm_up", "reps": 11, "rpe": 4.9, "rest_sec": 90}],
        "rest_sec": 90
      }
    ]
  }
}
```

운동 순서는 대체 후 compound→isolation, 대근육→소근육 순으로 재정렬된다.

### GET /health

프로세스 생존 확인. LB health check용.

```json
{"status": "ok", "uptime_seconds": 16.4}
```

### GET /ready

모델 로드 완료 확인. k8s readiness probe용.

```json
{"status": "ready", "model_version": "v2_20260322", "n_exercises": 605}
```

### GET /metrics

Prometheus exposition format. 자동 계측 메트릭:
- `http_requests_total{handler, method, status}`
- `http_request_duration_seconds{handler}`
- `http_request_size_bytes{handler}`
- `http_response_size_bytes{handler}`

### 커스텀 Prometheus 메트릭

`/metrics` 엔드포인트에서 자동 계측 메트릭과 함께 수집된다:

| 메트릭 | 타입 | 설명 |
|--------|------|------|
| `moobean_recommend_total` | Counter | 추천 요청 수 |
| `moobean_recommend_latency_seconds` | Histogram | 추천 추론 latency |
| `moobean_cache_hit_total` | Counter | Redis 캐시 히트 수 |
| `moobean_feedback_total` | Counter | 피드백 제출 수 |
| `moobean_reward_value` | Histogram | reward 값 분포 |
| `moobean_model_version_info` | Gauge | 현재 모델 버전 (라벨) |
| `moobean_session_completed_total` | Counter | 세션 완료 피드백 수 |
| `moobean_session_feedback_total` | Counter | 전체 피드백 세션 수 |
| `moobean_exercises_accepted_total` | Counter | 유저가 완료한 운동 수 |
| `moobean_exercises_offered_total` | Counter | 제안된 전체 운동 수 (완료 + 스킵) |
| `moobean_rpe_deviation` | Histogram | RPE 편차 분포 (목표 대비) |
| `moobean_substitute_apply_total` | Counter | 운동 대체 적용 수 |

## 에러 처리

### Redis 장애
- 캐시 읽기/쓰기 실패 시 `(ConnectionError, TimeoutError, OSError)` 캐치
- warning 로그 후 캐시 없이 계속 동작 (graceful degradation)

### DB 저장 실패
- 추천 로그 저장 실패: 로그만 남기고 응답은 정상 반환
- 피드백 저장 실패: `500` 반환 + `logger.exception`

### Hot-Reload 실패
- 롤백 후 엔진 로드 실패 시: versions.json은 갱신되었지만 엔진 미교체 상태 → `500` 반환
- Redis publish 실패 시: `skipped` 상태 반환 + warning 로그

### GET /admin/versions

등록된 모델 버전 목록.

```json
{
  "current": "v2_20260322",
  "active_model_version": "v2_20260322",
  "history": [
    {"version": "v2_20260322", "created_at": "2026-03-22T...", "metrics": {"hit5": 0.5659}, "n_arms": 605, "source": "catalog_expansion_55_to_605"},
    {"version": "v1_20260319", "created_at": "2026-03-18T...", "metrics": {"hit5": 0.8892}, "n_arms": 55, "source": "initial"}
  ]
}
```

### POST /admin/rollback

특정 버전으로 모델 롤백. Hot-reload 실행.

```json
// 요청
{"version": "v1_20260319"}

// 응답
{"status": "rolled_back", "current": "v1_20260319"}
```

### POST /admin/retrain-now

수동 재학습 트리거. Redis pub/sub으로 워커에 메시지 발행.

```json
{"status": "triggered", "message": "Retrain message published to Redis"}
```

### GET /admin/model-health

모델 운영 상태 요약.

```json
{
  "model_version": "v2_20260322",
  "last_retrain": "2026-03-22T12:44:00Z",
  "metrics": {"hit5": 0.5659, "ndcg5": 0.1276},
  "total_versions": 2
}
```

### GET /admin/online-metrics

온라인 메트릭 대시보드. Prometheus 카운터 기반 비즈니스 KPI 비율 계산.

```json
{
  "session_completion_rate": 0.78,
  "exercise_acceptance_rate": 0.91,
  "avg_rpe_deviation": 1.2,
  "avg_reward": 0.65,
  "substitute_usage_rate": 0.08,
  "feedback_coverage_rate": 0.45,
  "sample_counts": {
    "total_feedbacks": 156,
    "total_recommendations": 347,
    "total_substitutions": 28,
    "rpe_samples": 120
  }
}
```

| 필드 | 설명 |
|------|------|
| `session_completion_rate` | 세션 완료율 (completed=true / 전체 피드백) |
| `exercise_acceptance_rate` | 운동 수용률 (완료 운동수 / 전체 운동수) — CTR 등가 |
| `avg_rpe_deviation` | 평균 RPE 편차 (목표 RPE 대비) |
| `avg_reward` | 평균 밴딧 보상 값 |
| `substitute_usage_rate` | 대체 사용률 (대체 적용수 / 추천수) |
| `feedback_coverage_rate` | 피드백 커버리지 (피드백수 / 추천수) |

데이터 없으면 비율 값은 `null` 반환.

### GET /admin/performance-trend

피드백 DB 기반 성능 시계열 트렌드. 일별/주별 메트릭 집계 + 모델 버전별 비교 + 알림.

**쿼리 파라미터**

| 파라미터 | 기본값 | 범위 | 설명 |
|----------|--------|------|------|
| `days` | 30 | 1~90 | 조회 기간 (일) |
| `bucket` | `day` | `day`, `week` | 집계 단위 |

**응답**
```json
{
  "period": {"start": "2026-02-21", "end": "2026-03-23", "bucket": "day"},
  "trend": [
    {
      "date": "2026-03-23",
      "feedback_count": 45,
      "session_completion_rate": 0.82,
      "exercise_acceptance_rate": 0.89,
      "avg_rpe_deviation": 1.1
    }
  ],
  "by_model_version": {
    "v2_20260322": {"feedback_count": 83, "session_completion_rate": 0.79}
  },
  "alerts": []
}
```

**알림 규칙** (`alerts` 필드):
- `"completion_declining"`: 최근 7일 세션 완료율이 이전 7일 대비 10%+ 하락
- `"no_recent_feedback"`: 최근 7일 피드백 0건

DB 필수. 미설정 시 `503`.

## 디렉토리 구조

```
api/
├── main.py              # 앱 팩토리 + lifespan (모델/Redis/DB/Prometheus 초기화)
├── config.py            # pydantic-settings (MOOBEAN_ prefix 환경변수)
├── engine_factory.py    # 엔진 팩토리 (engine_type 기반 BaseEngine 생성)
├── schemas.py           # Pydantic v2 요청/응답 스키마
├── dependencies.py      # FastAPI Depends (엔진, Redis, DB 세션, Admin 인증)
├── model_loader.py      # Hot-reload (async, asyncio.Lock + run_in_executor)
├── rate_limit.py        # slowapi Rate Limiting
├── reward_calculator.py # 피드백 → 운동별 reward 계산
├── monitoring.py        # Prometheus 커스텀 메트릭 정의
├── logging_config.py    # structlog JSON 로깅
├── middleware.py        # X-Request-ID 미들웨어
├── db/
│   ├── models.py        # SQLAlchemy ORM (recommendations + feedback)
│   ├── session.py       # async engine + session factory
│   └── repository.py    # CRUD (save/query/mark_used)
└── routes/
    ├── recommend.py     # POST /api/v1/recommend
    ├── feedback.py      # POST /api/v1/feedback
    ├── substitute.py    # POST /api/v1/substitute/candidates, /apply
    ├── health.py        # GET /health, /ready
    ├── admin.py         # /admin/versions, /rollback, /retrain-now
    └── metrics.py       # /admin/model-health, /admin/online-metrics

worker/
├── db_client.py         # Worker 전용 비동기 DB 클라이언트 (api 의존성 제거)
├── model_registry.py    # 파일 기반 모델 버저닝 (versions.json)
└── retrain.py           # 배치 재학습 파이프라인 (Redis 구독 + Quality Gate + 자동 롤백)
```

## Graceful Degradation

| 컴포넌트 | 미설정/장애 시 동작 |
|----------|-------------------|
| Redis | 캐시 없이 동작 (매 요청 추론) |
| PostgreSQL | 추천은 정상, 피드백은 503 |
| Worker | 재학습 안 됨, 기존 모델 유지 |

## 모델 버전 관리

```
model/artifacts/
├── versions.json          ← 버전 레지스트리
├── v1_20260319/
│   ├── exercise_bandit_model.pkl
│   ├── exercise_bandit_metrics.json
│   └── retrain_meta.json
└── v2_20260326/
    └── ...
```

- `worker/model_registry.py`가 버전 등록/조회/롤백 관리
- 재학습 시 Quality Gate: 새 모델 Hit@5 >= (현재 - 0.02) 충족해야 배포
- 실패 시 기존 모델 유지, 로그만 남김

## 재학습 파이프라인

Worker는 Redis `moobean:retrain` 채널을 구독하며 대기한다.

```
1. Redis pub/sub "moobean:retrain" 메시지 수신
2. PostgreSQL에서 미사용 피드백 로드 (used_in_retrain=false)
3. 원본 학습 데이터 (sessions_rulebased.json) + 피드백 rewards 머지
4. LinUCB batch_fit() + evaluate_topk()
5. Quality Gate: Hit@5 >= (현재 - 0.02) 확인
6. PASS → 새 버전 저장 + Redis "moobean:model-reload" 발행
7. API 인스턴스가 pub/sub으로 수신 → hot_reload() 자동 실행
8. 피드백 used_in_retrain = true 마킹
9. 3분 후 API /ready 헬스 체크 → 실패 시 자동 롤백
```

### 자동 롤백

배포 후 3분간 API 헬스를 모니터링한다. `/ready` 응답 실패 시:
1. Worker가 이전 버전으로 `rollback()` 실행
2. Redis `moobean:model-reload`로 이전 버전 알림
3. API 인스턴스가 자동으로 이전 모델 복원

### DB Retry

`save_recommendation`, `save_feedback`에 tenacity 기반 자동 재시도 적용:
- 최대 3회 시도, exponential backoff (0.5s~5s)
- `OperationalError`만 재시도 (일시적 DB 연결 실패)

### 캐시 무효화

캐시 키에 `model_version`이 포함되어 있어, 모델 교체 시 자동으로 새 키 생성.
기존 캐시는 TTL(5분) 만료로 자연 소멸.

## 테스트

```bash
uv sync --extra api --extra test

uv run pytest tests/api/ -v          # API 엔드포인트 테스트 (55 tests)
uv run pytest tests/model/ -v        # 모델 로직 테스트 (44 tests)
uv run pytest tests/shared/ -v       # 유틸 + 안전 게이트 (24 tests)
uv run pytest -v                     # 전체 (123 tests)
```

| 테스트 | 대상 | 검증 내용 |
|--------|------|---------|
| `tests/api/test_recommend.py` | `/recommend` | 정상 응답, 입력 검증, seed 재현성 |
| `tests/api/test_feedback.py` | `/feedback` | DB 없음 503, reward 계산, RPE 검증 |
| `tests/api/test_online_metrics.py` | 온라인 메트릭 | 카운터 증가, 대시보드 응답 구조 |
| `tests/api/test_performance_trend.py` | 성능 트렌드 | DB 집계, 쿼리 파라미터, 알림 규칙 |
| `tests/api/test_notifications.py` | Slack 알림 | 전송 로직, 중복 필터, 에러 안전성 |
| `tests/model/test_workout_planner.py` | WorkoutPlanner | 세트 처방, RPE 연령 캡, 세션 조립 |
| `tests/model/test_feature_parity.py` | Feature 21d | training↔serving 벡터 일치 검증 |
| `tests/shared/test_safety_gate.py` | Safety Gate | 부상 hard_block, difficulty, cluster 파싱 |

상세: `tests/TESTING_GUIDE.md` 참조.

## 클라우드 배포

### AWS

```
ALB → ECS Fargate (API × N) → RDS PostgreSQL + ElastiCache Redis + S3 (모델)
```

### GCP

```
Cloud LB → Cloud Run (API) → Cloud SQL + Memorystore + GCS (모델)
```

상세 설정은 `docker-compose.yml`과 `.env.example` 참고.
