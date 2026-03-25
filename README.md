<div align="center">

<img src="https://capsule-render.vercel.app/api?type=waving&color=gradient&customColorList=24,30&height=120&section=header&text=SAiM%20RecSys&fontSize=42&fontColor=ffffff&animation=fadeIn&fontAlignY=38" width="100%" />

<br>

<h3>Personalized Workout Recommendation Engine</h3>

<p><strong>605 Exercises x 6 Personas — LinUCB Contextual Bandit + Full MLOps Pipeline</strong></p>

<p>
  <img src="https://img.shields.io/badge/Python-3.11~3.13-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python">
  <img src="https://img.shields.io/badge/FastAPI-0.115+-009688?style=flat-square&logo=fastapi&logoColor=white" alt="FastAPI">
  <img src="https://img.shields.io/badge/Tests-123%20passed-brightgreen?style=flat-square&logo=pytest&logoColor=white" alt="Tests">
  <img src="https://img.shields.io/badge/Docker-Ready-2496ED?style=flat-square&logo=docker&logoColor=white" alt="Docker">
  <img src="https://img.shields.io/badge/Model-LinUCB-blueviolet?style=flat-square" alt="LinUCB">
  <img src="https://img.shields.io/badge/License-MIT-yellow?style=flat-square" alt="License">
</p>

<p>
  <a href="#-key-results">Results</a> &nbsp;|&nbsp;
  <a href="#-architecture">Architecture</a> &nbsp;|&nbsp;
  <a href="#-quick-start">Quick Start</a> &nbsp;|&nbsp;
  <a href="#-api-endpoints">API</a> &nbsp;|&nbsp;
  <a href="docs/01_성능결과_보고서_외부용.md">Docs</a>
</p>

</div>

---

> KNHANES(국민건강영양조사) 통계 기반 합성 유저 생성 → K-Prototypes 클러스터링 → Exercise-Level LinUCB 학습 → FastAPI 서빙까지의 **풀스택 추천 파이프라인**

<br>

## Key Results

<table>
<tr>
<td width="50%">

### Model Performance

| Metric | Value |
|:-------|------:|
| **Hit@5** | **56.6%** &nbsp; <sub>CI [53.5%, 59.9%]</sub> |
| **Hit@10** | **70.6%** &nbsp; <sub>CI [67.6%, 73.1%]</sub> |
| **vs Random** | **11.7x** &nbsp; <sub>(Random 4.9%)</sub> |
| NDCG@5 | 0.128 |
| Coverage@10 | 48.6% (294/605) |

</td>
<td width="50%">

### Safety & Quality

| Check | Status |
|:------|:------:|
| Injury hard_block violations | **0** |
| ACSM/NSCA guideline compliance | **Pass** |
| Age-specific RPE cap (senior ≤ 7.0) | **Pass** |
| Feature parity (train = serve) | **Pass** |
| Bootstrap 95% CI | **1,000 iter** |

</td>
</tr>
</table>

<br>

## Architecture

<p align="center">
  <img src="docs/moobean_architecture.png" alt="System Architecture" width="800">
</p>

> **Note**: Core ML engine (`model/`, `pipeline/`, `data/`) is maintained in a [private submodule](https://github.com/Juhwan01/SAiM-RecSys-core). This repository contains the serving layer, infrastructure, and documentation.

<br>

## Recommendation Example

> **Cluster 4** — 중년 남성 벌크 근육형 (age 58, body_fat 32%, has_injury: knee)

```
Session #1 — Upper Body (Strength)
───────────────────────────────────────────────────
 #  Exercise              Sets          RPE   Rest
 1  Bench Press           8x1 -> 5x2   7.5   180s    <- compound first
 2  Incline Dumbbell      10x1 -> 8x2  7.0   120s
 3  Cable Fly             12x1 -> 10x2 6.5    60s    <- isolation
 4  Lateral Raise         12x2         6.0    60s
 5  Treadmill Walk        15min        4.0     -     <- cardio (goal_weight)

 >> Barbell Squat -- hard_block (knee injury)
 >> RPE cap: <= 8.5 (middle age group, 40-59)
```

<br>

## User Segments (K=6)

| Cluster | Persona | Age | Body Fat | Injury | n |
|:-------:|:--------|----:|---------:|:------:|--:|
| 0 | Low-muscle female dieter | 37.8 | 26.9% | 5% | 128 |
| 1 | Young skinny-fat female | 26.5 | 19.5% | 0% | 134 |
| 2 | Young low-fat strength type | 29.6 | 34.1% | 1% | 186 |
| 3 | Middle-age male maintenance | 30.9 | 23.6% | 0% | 213 |
| 4 | Middle-age male bulk | 58.1 | 32.1% | 31% | 159 |
| 5 | Middle-age female fat-loss | 61.4 | 20.2% | 27% | 182 |

<br>

## Quick Start

### Local API Server

```bash
uv sync --extra api

# No Redis/DB required (cache/feedback disabled, recommendation only)
MOOBEAN_REDIS_URL="" MOOBEAN_DATABASE_URL="" \
  uv run uvicorn api.main:app --reload --port 8000

# -> Swagger UI: http://localhost:8000/docs
```

### Full Stack (Docker Compose)

```bash
docker compose up --build
# api:8000 + worker + postgres:5432 + redis:6379
# + mlflow:5000 + prometheus:9090 + grafana:3000
```

### Tests

```bash
uv sync --extra api --extra test
uv run pytest                   # 123 tests total
uv run pytest tests/api/        # API endpoints (55)
uv run pytest tests/model/      # Model logic (44)
uv run pytest tests/shared/     # Utils + safety gate (24)
```

<br>

## API Endpoints

| Method | Path | Description |
|:-------|:-----|:------------|
| `POST` | `/api/v1/recommend` | User context -> complete workout session |
| `POST` | `/api/v1/feedback` | Session feedback (4-signal rewards) |
| `POST` | `/api/v1/substitute/candidates` | Substitute exercise candidates (Jaccard) |
| `POST` | `/api/v1/substitute/apply` | Apply substitution + re-prescribe sets/reps |
| `GET` | `/health` | Health/readiness probe |
| `GET` | `/admin/online-metrics` | Online metrics (SCR, EAR, RPE-D) |
| `POST` | `/admin/rollback` | Model rollback + hot-reload |

> Full spec: [`api/API_GUIDE.md`](api/API_GUIDE.md)

<br>

## Tech Stack

<table>
<tr>
<td><strong>Serving</strong></td>
<td>
  <img src="https://img.shields.io/badge/FastAPI-009688?style=flat-square&logo=fastapi&logoColor=white">
  <img src="https://img.shields.io/badge/Redis-DC382D?style=flat-square&logo=redis&logoColor=white">
  <img src="https://img.shields.io/badge/PostgreSQL-4169E1?style=flat-square&logo=postgresql&logoColor=white">
  <img src="https://img.shields.io/badge/Pydantic-E92063?style=flat-square&logo=pydantic&logoColor=white">
</td>
</tr>
<tr>
<td><strong>MLOps</strong></td>
<td>
  <img src="https://img.shields.io/badge/MLflow-0194E2?style=flat-square&logo=mlflow&logoColor=white">
  <img src="https://img.shields.io/badge/Docker-2496ED?style=flat-square&logo=docker&logoColor=white">
  <img src="https://img.shields.io/badge/GitHub_Actions-2088FF?style=flat-square&logo=github-actions&logoColor=white">
  <img src="https://img.shields.io/badge/Alembic-6BA81E?style=flat-square">
</td>
</tr>
<tr>
<td><strong>Monitoring</strong></td>
<td>
  <img src="https://img.shields.io/badge/Prometheus-E6522C?style=flat-square&logo=prometheus&logoColor=white">
  <img src="https://img.shields.io/badge/Grafana-F46800?style=flat-square&logo=grafana&logoColor=white">
  <img src="https://img.shields.io/badge/Slack-4A154B?style=flat-square&logo=slack&logoColor=white">
</td>
</tr>
<tr>
<td><strong>Testing</strong></td>
<td>
  <img src="https://img.shields.io/badge/pytest-0A9EDC?style=flat-square&logo=pytest&logoColor=white">
  <img src="https://img.shields.io/badge/Locust-008000?style=flat-square">
  123 tests | 6 personas x 4 load scenarios
</td>
</tr>
</table>

<br>

## Project Structure

```
SAiM-RecSys/
├── api/                     FastAPI serving layer (stateless)
│   ├── routes/              Endpoints (recommend, feedback, substitute, admin)
│   ├── db/                  PostgreSQL ORM + async CRUD
│   └── API_GUIDE.md         Full REST API specification
│
├── core/                    [Private Submodule] ML engine
│   ├── model/               LinUCB training + serving + artifacts
│   ├── pipeline/            Data generation pipeline (12 stages)
│   └── data/                Shared datasets (CSV, JSON, 605 exercises)
│
├── worker/                  Batch retrain worker (Redis pub/sub)
├── tests/                   pytest 123 tests (api / model / shared)
├── monitoring/              Prometheus + Grafana (14-panel dashboard)
├── loadtest/                Locust load testing (6 personas x 4 scenarios)
├── docs/                    Documentation (6 reports)
├── docker-compose.yml       Full stack (7 services)
└── Dockerfile
```

<br>

## Documentation

| Document | Content |
|:---------|:--------|
| [Performance Report](docs/01_성능결과_보고서_외부용.md) | Model metrics + per-segment examples |
| [Data Lineage](docs/02_데이터_리니지_내부용.md) | Source -> artifact data tracking |
| [Academic References](docs/03_파이프라인_학술근거.md) | Component-level citations (10+ papers) |
| [Methodology Validation](docs/04_방법론_타당성_검증.md) | Methodology review + FAQ |
| [Exercise Prescription](docs/05_운동처방_근거자료.md) | ACSM/NSCA evidence for set/rep/RPE |
| [Engine Interface](docs/06_엔진_인터페이스_가이드.md) | How to add a new recommendation engine |

<br>

## References

- Li, L. et al. (2010). [A Contextual-Bandit Approach to Personalized News Recommendation](https://arxiv.org/abs/1003.0146). *WWW 2010*
- Xu, L. et al. (2019). [Modeling Tabular Data using Conditional GAN](https://arxiv.org/abs/1907.00503). *NeurIPS 2019*
- Ratamess, N. A. et al. (2009). [ACSM Position Stand: Progression Models in Resistance Training](https://pubmed.ncbi.nlm.nih.gov/19204579/). *MSSE*
- Fragala, M. S. et al. (2019). [Resistance Training for Older Adults: Position Statement from NSCA](https://pubmed.ncbi.nlm.nih.gov/31343601/). *JSCR*

---

<div align="center">

<sub>Built with FastAPI + LinUCB + Docker | Licensed under MIT</sub>

<img src="https://capsule-render.vercel.app/api?type=waving&color=gradient&customColorList=24,30&height=80&section=footer" width="100%" />

</div>
