# deploy/ (yours to build)

Helm chart for the app (see docs/PLAN.md, Phase 4):
backend Deployment (+ Service), worker Deployment, CronJob(s), web Deployment (+ Service),
Ingress/Gateway, HPA, PDB, NetworkPolicies, ServiceAccounts bound to cloud identities,
probes on /readyz (readiness) and /healthz (liveness), image referenced by digest.
