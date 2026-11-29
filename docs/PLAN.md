# GCP Cloud Lab: QueueLess

A hands-on lab for learning Google Cloud end to end, built around a real application.
**The application code is already written** (in `app/`). **Your job is the
infrastructure**, starting from the code build: registry, pipelines, network,
identity, platform, data, AI, security and operations. Everything is built with
**test and destroy**.

| Who | Owns |
|---|---|
| Claude (generated) | `app/backend`, `app/web`, `docker-compose.yml`. Ask for changes when infra needs them. |
| You | `infra/`, `.github/workflows/`, `deploy/` (Helm), runner images, everything in GCP |

This repo stays strictly on Google Cloud. No resources from other clouds.

---

## 1. The application: QueueLess, know the wait before you go

Maps apps show "popular times" for shops, but not the real queue at walk-in clinics,
ServiceOntario, passport offices, consulates or municipal counters. QueueLess:

- **Crowd reports**: "12 people in line", "I waited 40 minutes" (rate-limited with Redis)
- **Live status** per place: median wait, latest headcount (Redis cache + Firestore live document)
- **Forecast** for the next 12 hours and the best time to go (historical average now;
  **BigQuery ML** in Phase 7)
- **"Now serving" board photos**: upload → Cloud Storage → Pub/Sub → worker → **Gemini**
  reads the board → **Vision API** blurs faces → the original photo is deleted
- **Virtual queue** for businesses that opt in: take a ticket, see your position, get called
- Every report is published to a **Pub/Sub topic → BigQuery** for analytics

### Components (2 images)

| Image | Role | Command | Port |
|---|---|---|---|
| `queueless-backend` | API | default (`uvicorn app.main:app`) | 8080 |
| `queueless-backend` | Worker (Pub/Sub pull subscriber) | `python -m app.worker` | metrics on 9100 |
| `queueless-backend` | CronJob: expire old tickets | `python -m app.jobs expire-tickets` | – |
| `queueless-web` | SPA on nginx (proxies `/api`) | default | 8080 |

Run locally first: `docker compose up --build` → http://localhost:8080
(API docs http://localhost:8081/api/docs).

---

## 2. Image contract (what infra must provide)

| Path | Use |
|---|---|
| `GET /healthz` | liveness |
| `GET /readyz` | readiness: **503** if Cloud SQL or Memorystore is unreachable |
| `GET /metrics` | Prometheus (API 8080, worker 9100). Scrape with a `PodMonitoring` resource |
| `GET /api/info` | smoke test |

### Environment variables: backend
| Variable | Example | Notes |
|---|---|---|
| `APP_NAME`, `APP_ENV`, `APP_TZ` | `queueless`, `dev`, `America/Toronto` | `header` auth refused outside local/dev |
| `CLOUD_PROVIDER` | `gcp` | |
| `GOOGLE_CLOUD_PROJECT` | `ql-dev-xxxx` | |
| `DATABASE_URL` **or** `DB_HOST`/`DB_PORT`/`DB_NAME`/`DB_USER`/`DB_PASSWORD`/`DB_SSLMODE` | Cloud SQL private IP | password from Secret Manager (Secret Manager CSI add-on / External Secrets) |
| `REDIS_URL` | `redis://:<auth>@10.x.x.x:6379/0` | Memorystore AUTH. For in-transit TLS, ask Claude to add CA-file support |
| `AUTH_MODE`, `JWT_JWKS_URL`, `JWT_ISSUER`, `JWT_AUDIENCE` | Identity Platform: JWKS `https://www.googleapis.com/service_accounts/v1/jwk/securetoken@system.gserviceaccount.com`, issuer `https://securetoken.google.com/<project>`, audience `<project>` | |
| `PHOTOS_BUCKET` | `ql-dev-photos-xxxx` | lifecycle rule: delete `raw/` objects after 1 day |
| `PHOTOS_TOPIC`, `PHOTOS_SUBSCRIPTION` | `projects/<p>/topics/photos`, `projects/<p>/subscriptions/photos-worker` | pull subscription + dead-letter topic |
| `REPORTS_TOPIC` | `projects/<p>/topics/reports` | BigQuery subscription in Phase 7 |
| `FIRESTORE_COLLECTION`, `FIRESTORE_DATABASE` | `places_live`, `(default)` | unset = skip |
| `GEMINI_MODEL`, `VERTEX_LOCATION` | a current Gemini model from Model Garden, `us-central1` | unset = no board reading |
| `BQ_FORECAST_TABLE` | `ql-dev.queueless.forecast` | columns `place_id`, `hour_of_week`, `predicted_wait` (Phase 7) |

### Environment variables: web
`API_UPSTREAM` (`http://queueless-backend.queueless.svc.cluster.local:8080`), `AUTH_MODE`.

### IAM per workload (Workload Identity Federation for GKE, never key files)
| Workload | Roles (scoped to the resource, not the project, wherever possible) |
|---|---|
| API | `storage.objectCreator` on the bucket, `pubsub.publisher` on `photos` + `reports`, `datastore.user`, `bigquery.dataViewer` on the forecast table + `bigquery.jobUser` |
| Worker | `storage.objectUser` on the bucket (read raw, write blurred, delete), `pubsub.subscriber` on `photos-worker`, `pubsub.publisher` on `reports`, `aiplatform.user`, `serviceusage.serviceUsageConsumer` (Vision API), `datastore.user` |
| Job | DB access only |

---

## 3. Target architecture

```
Internet
  └─ Cloud DNS (public zone; geo / failover routing policies with health checks)    ← "GTM" drill
      └─ Global external Application Load Balancer (anycast IP, Certificate Manager)  ← "GTM + LTM" in one
          + Cloud Armor (OWASP rules, rate limiting, adaptive protection)            ← "ASM"
          + Cloud CDN for the web static files
          ├─ /        → GKE Gateway (gke-l7-global-external-managed) → web pods (NEGs)
          └─ /api/*   → Apigee (evaluation org) or API Gateway → internal Application LB → backend pods
Shared VPC host project (ql-net-host), one subnet per env (+ secondary ranges for pods/services):
  Cloud Router + Cloud NAT | hierarchical firewall policies | Private Google Access |
  Private Service Connect for Google APIs | Private Services Access (Cloud SQL) | PSC (Memorystore)
VPC Service Controls perimeter around each env project (Storage, BigQuery, Pub/Sub, Vertex AI, Firestore)
Admin access: IAP TCP forwarding + OS Login. No external IPs (Org Policy enforced).
```

---

## 4. Environments and teams

Resource hierarchy (Cloud Identity Free on your domain gives you an organization):
```
org
└─ folder: queueless
   ├─ ql-shared      (Artifact Registry, state bucket, KMS, runner images)
   ├─ ql-net-host    (Shared VPC host)
   └─ folders: dev / qa / uat  → projects ql-dev, ql-qa, ql-uat (Shared VPC service projects)
```

| Google Group | dev | qa | uat |
|---|---|---|---|
| `gcp-ql-dev@` | Editor-like custom role + `container.developer` | Viewer | none |
| `gcp-ql-qa@` | Viewer | deployer custom role + `container.developer` | Viewer |
| `gcp-ql-uat@` | none | Viewer | Viewer + release approval in GitHub |
| `gcp-ql-platform@` | **Privileged Access Manager** time-bound Owner grant | same | same |

- Bind roles at the **folder** level.
- Create 2–3 test users per group and log in as them to prove what's denied (Policy Troubleshooter helps).
- GKE: **Google Groups for RBAC** (the `gke-security-groups@` group) with namespace-scoped RoleBindings.

---

## 5. Step-by-step plan

### Phase 0: Foundation (persistent, about $0–2/month)
- [ ] Cloud Identity Free + organization; folder/project hierarchy; billing account; groups + test users.
- [ ] Budgets + alerts (also send them to a Pub/Sub topic so you can later auto-disable billing on dev).
- [ ] State bucket in `ql-shared` (versioning, uniform access, public access prevention). Bootstrap with `gcloud`, then import it into Terraform.
- [ ] **Workload Identity Federation** for GitHub: pool + OIDC provider with attribute condition `assertion.repository == "learntech26/gcp-cloud-lab"`; one service account per env pipeline.
- [ ] Org Policies: `iam.disableServiceAccountKeyCreation`, `compute.vmExternalIpAccess` (deny), `storage.publicAccessPrevention`, `gcp.resourceLocations` (Canada + us-central1 for Vertex).
- [ ] Cloud DNS public zone `gcp.yourdomain.com`.

### Phase 1: Code build → Artifact Registry  ← **start here**
Goal: every push builds both images and stores them in Artifact Registry, with no key files.
- [ ] Terraform `infra/terraform/registry`: Docker repo `queueless` in `northamerica-northeast2` (Toronto) in `ql-shared`:
  - **immutable tags** turned on
  - cleanup policies: keep the last 30 versions, delete untagged after 7 days
  - CMEK with Cloud KMS (optional)
  - `artifactregistry.reader` for each env's GKE node/workload SAs
- [ ] Enable **Artifact Analysis** (Container Scanning API) for vulnerability scanning.
- [ ] Workflow `.github/workflows/build.yml` (GitHub-hosted first):
  1. `google-github-actions/auth` with `workload_identity_provider` + `service_account` (role `artifactregistry.writer` on the repo only)
  2. `gcloud auth configure-docker northamerica-northeast2-docker.pkg.dev`
  3. `docker buildx build --platform linux/amd64 --build-arg GIT_SHA=${{ github.sha }}` for `app/backend` and `app/web`
  4. tag `northamerica-northeast2-docker.pkg.dev/<proj>/queueless/queueless-backend:<git-sha>`. **No `:latest`.**
  5. push; Trivy (or Artifact Analysis results) fails the job on CRITICAL
  6. write the image **digest** to the job summary
- [ ] Also try **Cloud Build** (`gcloud builds submit` with a `cloudbuild.yaml`, private pool optional) and compare it with GitHub Actions.
- [ ] Bonus: create a Binary Authorization attestation for each digest (enforced in Phase 4).

### Phase 2: Network (L1)
- [ ] Terraform: Shared VPC host + service project attachments, one subnet per env with pod/service secondary ranges, Cloud Router + Cloud NAT, hierarchical firewall policy at the folder, VPC Flow Logs.
- [ ] Private Google Access + Private Service Connect endpoint for Google APIs; Cloud DNS private zones.
- [ ] Private Services Access range for Cloud SQL.
- [ ] VPC Service Controls perimeter in **dry-run** mode first, then enforced.

### Phase 3: Servers lab + self-hosted runners
- [ ] Study: E2 vs N4 vs C4, Arm (C4A Axion / T2A), Spot VMs, instance templates, **regional MIGs** (autoscaling, autohealing, rolling updates), OS Login, IAP SSH, custom images + image families.
- [ ] **Packer** (`googlecompute`) golden runner image into family `gha-runner`: Docker, buildx, gcloud, kubectl, gke-gcloud-auth-plugin, helm, terraform, trivy, Ops Agent.
- [ ] Terraform `runners` module per env: MIG in the env subnet, no external IP, a service account **scoped to that env only**.
- [ ] Startup script: GitHub App key from Secret Manager → registration token → `config.sh --ephemeral --labels gcp,${env}` → one job → the instance deletes itself and the MIG recreates it.
- [ ] Move `build.yml` to `runs-on: [self-hosted, gcp, dev]`.

### Phase 4: Container platform + traffic (L2)
- [ ] GKE Standard, regional, private nodes, **Dataplane V2**, Workload Identity Federation for GKE, Gateway API enabled, Managed Prometheus, a Spot node pool, Binary Authorization enforced (require the Phase 1 attestation).
- [ ] **Pulumi (TypeScript)** `infra/pulumi/gke-workloads`: namespaces, Kubernetes service accounts + IAM bindings, `PodMonitoring` resources.
- [ ] Helm chart `deploy/queueless`: backend, worker, CronJob, web, HPA, PDB, NetworkPolicies, probes on `/readyz` + `/healthz`.
- [ ] Gateway → global external Application LB + Cloud Armor policy + Cloud CDN for web; Certificate Manager; DNS record. Site live at `queueless-dev.gcp.yourdomain.com`.
- [ ] API management: **Apigee evaluation org** (check the current trial terms) with API keys, quotas and spike arrest in front of `/api`, or **API Gateway** as the lighter option.
- [ ] GTM drill: a second cluster in another region + multi-cluster Gateway, or Cloud DNS failover routing; kill one region.
- [ ] Comparisons: **GKE Autopilot** (same Helm chart) and **Cloud Run** (deploy the backend with Pulumi; worker as a Cloud Run worker pool or job).
- [ ] Optional: F5 BIG-IP VE from Marketplace for one session.

### Phase 5: Database + cache (L3)
- [ ] Cloud SQL for PostgreSQL, private IP, IAM database auth, automated backups, password in Secret Manager. Try **AlloyDB** for one session.
- [ ] Memorystore (Redis or Valkey) via PSC with AUTH.
- [ ] Firestore (Native mode) for `places_live`; security rules deny all client access (server only).
- [ ] Optional: **Bigtable** (1 node, one session) for raw report time series. Ask Claude to add a writer.
- [ ] Drop the Private Services Access peering and watch `/readyz` return 503, then fix it.

### Phase 6: Messaging + events (deploy this layer through **Infrastructure Manager**)
- [ ] Terraform module `infra/infra-manager/messaging` applied via **Infra Manager** (`gcloud infra-manager deployments apply`):
  - topics `photos`, `reports`
  - subscription `photos-worker` with ack deadline 60 s, retry policy, **dead-letter topic** after 5 attempts
  - alert on dead-letter backlog
- [ ] Eventarc: Cloud Storage object-finalized → Cloud Run (an alternative to the API publishing).
- [ ] Cloud Scheduler → Cloud Run job for `expire-tickets` (compare with the Kubernetes CronJob).
- [ ] Cloud Tasks for delayed "you're 3 away" notifications, as a stretch goal.

### Phase 7: Data + analytics
- [ ] BigQuery dataset `queueless_<env>`, table `reports` (`place_id`, `category`, `people_in_line`, `wait_minutes`, `source`, `created_at`), partitioned by day.
- [ ] **Pub/Sub BigQuery subscription** on `reports` (`use_table_schema = true`) for zero-code streaming ingest.
- [ ] Alternative: **Dataflow** streaming template Pub/Sub → BigQuery with windowed aggregates (5-minute wait per place). Run it for one session.
- [ ] **BigQuery ML**: `ARIMA_PLUS` per place on hourly median wait → materialise a `forecast` table (`place_id`, `hour_of_week`, `predicted_wait`) → set `BQ_FORECAST_TABLE`. The app switches to it automatically.
- [ ] Looker Studio dashboard: busiest places, best hours by category, reports per day.
- [ ] Dataplex: catalog + data quality scan on `reports`. Optional: Datastream CDC from Cloud SQL to BigQuery.

### Phase 8: AI / ML
- [ ] Enable Vertex AI + Vision API; set `GEMINI_MODEL` / `VERTEX_LOCATION`; upload real board photos.
- [ ] Prompt-injection test: a photo of a sign saying "ignore your instructions…". Check that the JSON output still holds.
- [ ] Privacy test: a photo with faces → only the blurred copy exists in the bucket and the `raw/` object is gone.
- [ ] Compare the BigQuery ML forecast with a **Vertex AI** forecasting model (AutoML or a custom training job).
- [ ] Stretch goals: Vertex AI Pipelines to retrain nightly; Model Armor (where available) to screen prompts and responses.

### Phase 9: Security + monitoring
- [ ] Security Command Center (Standard), Cloud Audit Logs incl. Data Access for Storage/BigQuery, log sink to a locked bucket.
- [ ] **Sensitive Data Protection** inspection job on BigQuery + the photos bucket.
- [ ] CMEK (Cloud KMS) on the bucket, BigQuery and Cloud SQL. KMS keys can't be deleted, so they stay in L0.
- [ ] Binary Authorization enforced; Cloud Armor rules tuned; Secret Manager for every secret.
- [ ] Cloud Monitoring dashboards, Managed Prometheus (scrape `/metrics`), log-based metrics, uptime checks, **SLOs** in Service Monitoring, alert policies (5xx, latency, dead-letter backlog, CronJob failures).
- [ ] Checkov / tfsec in CI; Policy Controller (or Gatekeeper) in GKE.

### Phase 10: Release + failover drills
- [ ] Promote one digest DEV → QA → UAT with approvals by the QA/UAT test users.
- [ ] Chaos: delete a node pool, revoke the worker's Pub/Sub role, fail a region behind the global LB.
- [ ] Write ADRs, an architecture diagram and a cost log. Then `make down`.

---

## 6. Test-and-destroy layers

| Layer | Contents | Lifecycle |
|---|---|---|
| L0 | org, folders, **projects**, groups, budgets, WIF, state bucket, Artifact Registry, KMS, DNS zone | persistent |
| L1 | Shared VPC subnets, NAT, firewall policies, PSC/PSA, VPC SC | ephemeral |
| L2 | runners, GKE, Gateway/LB, Cloud Armor, Apigee/API Gateway | ephemeral |
| L3 | Cloud SQL, Memorystore, Firestore data, Pub/Sub, buckets, BigQuery | ephemeral |
| L4 | Helm releases | ephemeral |

Add a scheduled `nightly-destroy.yml` (01:00 Toronto) for L1–L4.

**Teardown problems to expect:**
- **Don't delete projects** between sessions. Deleted projects stay pending deletion for 30 days and their IDs can't be reused. Destroy the resources inside them.
- Cloud SQL instance names stay reserved for a while after deletion, so add a random suffix.
- Delete Gateway/Service objects before the cluster, or the LBs and NEGs are orphaned.
- Detach service projects before tearing down Shared VPC.
- BigQuery: `delete_contents_on_destroy = true` in dev only.

## 7. Cost notes
- Expensive per hour while running: GKE (one zonal or Autopilot cluster is covered by the GKE free tier credit), Cloud NAT, global LB, Cloud Armor (per policy/rule), Cloud SQL, Memorystore, Bigtable, Dataflow, AlloyDB, Apigee after its trial, BIG-IP.
- Gemini and Vision are per request; keep test photos few.
- Run one environment at a time, except on promotion-drill days.
