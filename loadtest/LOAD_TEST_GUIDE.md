# Moobean 부하 테스트 가이드

## 개요

Locust 기반 부하 테스트로 API 성능 기준선을 측정하고, 배포 환경에서의 한계를 파악한다.

## 트래픽 산정 근거

### 유저 규모 → 동시 접속 계산

| 항목 | 수치 | 근거 |
|------|------|------|
| MAU (목표) | 10,000+ | 사업 계획 |
| DAU/MAU 비율 | 25% | 피트니스 앱 업계 평균 20~30% |
| **DAU** | **2,500** | 10,000 × 0.25 |
| 피크 동시접속 비율 | 15% | 업계 평균 PCU/DAU = 10~20% |
| **피크 동시접속** | **375** | 2,500 × 0.15 |
| 안전 마진 (2x) | **750** | 피크의 2배 |

### 요청 패턴 추정

피트니스 앱은 세션 시작 시 추천 1회 → 운동 중 대체 0~2회 → 완료 후 피드백 1회.

| 엔드포인트 | 세션당 호출 | 비중 |
|-----------|-----------|------|
| `POST /recommend` | 1 | 높음 |
| `POST /substitute/candidates` | 0~2 | 중간 |
| `POST /feedback` | 1 | 중간 |
| `GET /health`, `/ready` | 인프라 | 낮음 |

## 테스트 프로파일 4종

### 1. Smoke Test (연기 테스트)

**목적**: 시스템이 기본적으로 동작하는지 확인

```bash
uv run locust -f loadtest/locustfile.py --host http://localhost:8000 \
  --headless -u 5 -r 1 -t 30s
```

| 항목 | 값 |
|------|-----|
| 유저 수 | 5 |
| Ramp-up | 1/sec |
| 시간 | 30초 |
| 통과 기준 | 에러율 0%, P95 < 500ms |

### 2. Load Test (부하 테스트)

**목적**: 예상 피크 트래픽에서 성능 측정

```bash
uv run locust -f loadtest/locustfile.py --host http://localhost:8000 \
  --headless -u 100 -r 10 -t 120s --csv loadtest/results/load
```

| 항목 | 값 |
|------|-----|
| 유저 수 | 100 |
| Ramp-up | 10/sec |
| 시간 | 2분 |
| 통과 기준 | 에러율 < 1%, P95 < 1s, P99 < 2s |

### 3. Stress Test (스트레스 테스트)

**목적**: 시스템 한계점(breakpoint) 발견

```bash
uv run locust -f loadtest/locustfile.py --host http://localhost:8000 \
  --headless -u 500 -r 20 -t 180s --csv loadtest/results/stress
```

| 항목 | 값 |
|------|-----|
| 유저 수 | 500 |
| Ramp-up | 20/sec |
| 시간 | 3분 |
| 관찰 항목 | P95가 급등하는 유저 수, 첫 에러 발생 시점 |

### 4. Spike Test (스파이크 테스트)

**목적**: 갑작스런 트래픽 급증 대응 능력

```bash
uv run locust -f loadtest/locustfile.py --host http://localhost:8000 \
  --headless -u 300 -r 300 -t 60s --csv loadtest/results/spike
```

| 항목 | 값 |
|------|-----|
| 유저 수 | 300 |
| Ramp-up | 300/sec (즉시 전체) |
| 시간 | 1분 |
| 관찰 항목 | 초기 에러율, 안정화까지 걸리는 시간 |

## 실행 방법

### 사전 준비

```bash
# 의존성 설치
uv sync --extra api --extra loadtest

# API 서버 실행 (로컬, Redis/DB 없이)
MOOBEAN_REDIS_URL="" MOOBEAN_DATABASE_URL="" \
  uv run uvicorn api.main:app --port 8000

# 또는 Docker Compose 전체 스택
docker compose up -d
```

### 웹 UI 모드 (개발/탐색)

```bash
uv run locust -f loadtest/locustfile.py --host http://localhost:8000
# 브라우저: http://localhost:8089
```

웹 UI에서 유저 수와 ramp-up을 조절하며 실시간 그래프 확인 가능.

### Headless 모드 (CI/자동화)

```bash
uv run locust -f loadtest/locustfile.py --host http://localhost:8000 \
  --headless -u 100 -r 10 -t 120s --csv loadtest/results/ci
```

`--csv` 옵션으로 결과를 CSV 파일로 저장 (GitHub Actions 아티팩트로 보관 가능).

### 프로덕션 대상

```bash
uv run locust -f loadtest/locustfile.py --host https://api.moobean.example.com \
  --headless -u 100 -r 10 -t 120s
```

`--host`만 변경하면 동일한 시나리오를 프로덕션에서 실행.

## SLO (Service Level Objectives)

| 메트릭 | 목표 | 임계값 (경고) | 임계값 (위험) |
|--------|------|-------------|-------------|
| P50 Latency | < 100ms | 200ms | 500ms |
| P95 Latency | < 500ms | 1s | 2s |
| P99 Latency | < 1s | 2s | 5s |
| Error Rate | 0% | 1% | 5% |
| Throughput | > 50 rps | 30 rps | 10 rps |

## 결과 해석

### CSV 출력 파일

| 파일 | 내용 |
|------|------|
| `*_stats.csv` | 엔드포인트별 RPS, 평균/P50/P95/P99 latency |
| `*_stats_history.csv` | 시간별 메트릭 변화 |
| `*_failures.csv` | 실패한 요청 상세 |

### 주요 관찰 포인트

1. **P95가 급등하는 유저 수** → 시스템 포화 지점
2. **`/recommend` vs `/feedback` 응답 시간 차이** → 모델 추론이 병목인지 DB 쓰기가 병목인지
3. **Rate limit (429) 비율** → slowapi 설정이 적절한지
4. **메모리 사용량** → 모델이 메모리에 상주하므로 누수 여부 확인

## 디렉토리 구조

```
loadtest/
├── LOAD_TEST_GUIDE.md      # 이 문서
├── locustfile.py            # Locust 테스트 시나리오
└── results/                 # CSV 결과 (Git 미추적)
    ├── load_stats.csv
    ├── stress_stats.csv
    └── ...
```

## 태그별 실행

특정 시나리오만 실행하려면 `--tags` 사용:

```bash
# 추천 엔드포인트만
uv run locust -f loadtest/locustfile.py --host http://localhost:8000 \
  --headless -u 50 -r 5 -t 60s --tags recommend

# 헬스 체크 제외
uv run locust -f loadtest/locustfile.py --host http://localhost:8000 \
  --headless -u 50 -r 5 -t 60s --exclude-tags health
```
