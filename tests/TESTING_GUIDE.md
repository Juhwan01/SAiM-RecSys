# 테스트 가이드

> moobean-pipeline 테스트 실행 방법, 구조, 새 테스트 추가 가이드.

---

## 빠른 시작

```bash
# 의존성 설치 (최초 1회)
uv sync --extra api --extra test

# 전체 테스트 실행
uv run pytest

# 레이어별 실행
uv run pytest tests/api/      # API 엔드포인트 (48 tests)
uv run pytest tests/model/    # 모델 로직 (31 tests)
uv run pytest tests/shared/   # 유틸리티 + 안전 게이트 (20 tests)

# 단일 파일 실행
uv run pytest tests/api/test_recommend.py -v

# 특정 테스트 클래스/함수
uv run pytest tests/shared/test_safety_gate.py::TestSafetyGateIntegration -v
uv run pytest tests/model/test_feature_parity.py::TestFeatureParity::test_same_user_same_vector -v
```

---

## 디렉토리 구조

```
tests/
├── conftest.py                        # 공통 fixtures (app, client, sample payloads)
├── helpers.py                         # 재사용 헬퍼 (FakeEngine, make_settings)
├── api/                               # 서빙 레이어 테스트 (HTTP 엔드포인트)
│   ├── test_recommend.py              #   POST /api/v1/recommend (13 tests)
│   ├── test_feedback.py               #   POST /api/v1/feedback + reward 계산 (9 tests)
│   ├── test_online_metrics.py         #   온라인 메트릭 계측 + 대시보드 (7 tests)
│   ├── test_performance_trend.py     #   성능 트렌드 + 알림 규칙 (7 tests)
│   └── test_notifications.py         #   Slack 알림 모듈 (12 tests)
├── model/                             # 모델 로직 테스트 (HTTP 없이 단위)
│   ├── test_workout_planner.py        #   세션 조립, 처방 룰, RPE 캡 (20 tests)
│   └── test_feature_parity.py         #   training↔serving 피처 벡터 일치 (11 tests)
└── shared/                            # 유틸리티 + 안전 게이트
    └── test_safety_gate.py            #   부상 차단, difficulty, cluster 파싱 (20 tests)
```

### 레이어 분류 기준

| 레이어 | 기준 | 의존성 |
|--------|------|--------|
| `api/` | HTTP 요청/응답이 관여 | httpx AsyncClient, FastAPI DI |
| `model/` | 모델 로직만 (HTTP 없음) | numpy, pandas, WorkoutPlanner |
| `shared/` | 공통 유틸리티 | 순수 Python (외부 의존성 최소) |

---

## 핵심 Fixtures (conftest.py)

| Fixture | 타입 | 설명 |
|---------|------|------|
| `app` | FastAPI | `create_app()` 인스턴스 (테스트마다 DI 초기화) |
| `fake_engine` | FakeEngine | BaseEngine 프로토콜 충족, 실제 모델 불필요 |
| `client` | AsyncClient | 엔진/Redis/DB 모두 모킹된 HTTP 클라이언트 |
| `valid_user` | dict | 정상 유저 payload (30대 남성, 근력 목표) |
| `injured_user` | dict | 부상 유저 payload (55세 여성, 허리+무릎) |
| `valid_recommend_payload` | dict | 완전한 추천 요청 body |

### helpers.py

| 이름 | 용도 |
|------|------|
| `FakeEngine` | 실제 모델 없이 BaseEngine 프로토콜 충족하는 스텁 |
| `make_settings(**overrides)` | 테스트용 Settings 인스턴스 생성 (기본값 + 오버라이드) |

---

## 새 테스트 추가 가이드

### 1. API 엔드포인트 테스트

```python
# tests/api/test_substitute.py
class TestSubstituteEndpoint:

    async def test_candidates_success(self, client, valid_user):
        """정상 대체 후보 요청."""
        payload = {
            "user": valid_user,
            "session": {...},
            "exercise_id": "EX01",
        }
        resp = await client.post("/api/v1/substitute/candidates", json=payload)
        assert resp.status_code == 200
```

- `client` fixture 사용 (Redis/DB 모킹됨)
- `async def` — pytest-asyncio가 자동 처리 (`asyncio_mode = "auto"`)
- Pydantic 검증은 422 반환 확인

### 2. 모델 로직 테스트

```python
# tests/model/test_substitutor.py
from model.serving.exercise_substitutor import ExerciseSubstitutor

class TestSubstitutor:

    def test_find_candidates(self, mini_catalog, mini_injury_rules):
        substitutor = ExerciseSubstitutor(mini_catalog, mini_injury_rules)
        candidates = substitutor.find_candidates("EX01", [], user, cluster_beh)
        assert len(candidates) <= 5
```

- HTTP 없이 직접 호출
- fixture로 최소 카탈로그 주입

### 3. DB가 필요한 테스트

```python
from unittest.mock import AsyncMock, patch

async def test_with_db(self, app, fake_engine):
    mock_db = AsyncMock()

    async def _mock_db():
        yield mock_db

    app.dependency_overrides[get_db_session] = _mock_db

    with patch("api.routes.feedback.repo.save_feedback", new_callable=AsyncMock):
        resp = await client.post(...)
```

- `AsyncMock`으로 DB 세션 모킹
- `patch`로 repository 함수 대체

---

## 테스트 분류 (P0~P2)

| 우선순위 | 테스트 | 이유 |
|---------|--------|------|
| **P0** | test_recommend, test_feedback | 핵심 비즈니스 API |
| **P0** | test_feature_parity | 불일치 = 모델 추론 무효화 |
| **P0** | test_safety_gate | 안전 위반 = 법적 리스크 |
| **P1** | test_workout_planner | 세션 품질 직결 |
| **P2** | test_substitute (추후) | 대체 운동 품질 |
| **P1** | test_online_metrics | 온라인 메트릭 대시보드 |
| **P2** | test_admin (추후) | 관리자 기능 |

---

## 설정

`pyproject.toml`에 정의:

```toml
[tool.pytest.ini_options]
asyncio_mode = "auto"
testpaths = ["tests"]

[project.optional-dependencies]
test = [
    "pytest>=8.0",
    "pytest-asyncio>=0.24",
    "httpx>=0.27",
]
```
