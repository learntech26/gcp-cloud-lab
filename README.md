# QueueLess on Google Cloud

QueueLess shows live and predicted wait times for places with real queues (walk-in clinics, ServiceOntario, passport offices, consulates) from crowd reports and photos of 'Now serving' boards, plus an opt-in virtual queue for businesses.

This repo is a **Google Cloud learning lab**: the application is complete and ready to run,
and the infrastructure is yours to build, starting from the code build and image push to **Artifact Registry**.

- **Plan:** [docs/PLAN.md](docs/PLAN.md). Read it first; Phase 1 is "code build → Artifact Registry".
- **App:** `app/backend` (Python FastAPI: API, worker and jobs in one image) and `app/web` (static SPA on nginx).
- **Infra (you):** `infra/`, `.github/workflows/`, `deploy/`.

## Run it locally (no cloud needed)
```bash
docker compose up --build
# Web:      http://localhost:8080
# API docs: http://localhost:8081/api/docs
```
Local mode uses PostgreSQL, Redis (also used as the queue) and the local filesystem.
AI steps fall back to simple heuristics, so everything works without cloud credentials.
Set `CLOUD_PROVIDER=gcp` and the variables in the plan's *Image contract* to use real Google Cloud services.

## Images to build
| Image | Context | Dockerfile |
|---|---|---|
| `queueless-backend` | `app/backend` | `app/backend/Dockerfile` |
| `queueless-web` | `app/web` | `app/web/Dockerfile` |

Build for `linux/amd64` (your runners and nodes), pass `--build-arg GIT_SHA=<commit>`,
tag with the commit SHA, and deploy by **digest**.

## Layout
```
app/
  backend/      FastAPI app, worker, scheduled jobs, Dockerfile
  web/          SPA + nginx template, Dockerfile
docs/PLAN.md    the step-by-step lab plan
infra/          ← you: Terraform, native IaC, code-based IaC, bootstrap
deploy/         ← you: Helm chart
.github/        ← you: workflows (build → scan → push → deploy)
```
