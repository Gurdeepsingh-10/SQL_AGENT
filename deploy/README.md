# Local multi-replica staging

This compose file creates a disposable PostgreSQL metadata database (TLS with an ephemeral self-signed staging certificate; public deployments require a trusted CA), Redis coordination, two API replicas, an nginx local gateway, a durable read-only query worker and Prometheus. No external database credentials are needed for the infrastructure itself. The stack is not a public production deployment; both exposed ports bind to loopback. Docker runtime is unavailable in the local execution environment; the GitHub CI smoke validates the disposable Compose stack and browser flow.

1. Create a private root `.env` from `.env.example`. Generate distinct random URL-safe hex values (32 bytes each) for SECRET_KEY, POSTGRES_PASSWORD, REDIS_PASSWORD and METRICS_SCRAPE_TOKEN. Generate a Fernet encryption key for CONNECTION_ENCRYPTION_KEY. Never commit these.
2. Write the exact METRICS_SCRAPE_TOKEN to `deploy/metrics.token` (no extra content). Set file permissions allowing the Prometheus container to read it while restricting unrelated users.
3. For local HTTP testing only use AUTH_COOKIE_SECURE=false. For external HTTPS staging/production require TLS termination, trusted forwarding, AUTH_COOKIE_SECURE=true, precise ALLOWED_ORIGINS and OAuth callbacks.
4. Run `docker compose config --quiet` and `docker compose up --build -d`. Browse http://localhost:8080 and Prometheus at http://localhost:9090. Use `docker compose ps` and `docker compose logs worker` to verify health. The compose network subnet may need adjustment on hosts with conflicting networks; update the trusted nginx IP together with the subnet.
5. Test authentication, target database TLS, read-only query execution, jobs, failover and Prometheus targets before exposing any service. Use disposable test databases. Writes remain disabled in this compose template.
6. Back up the metadata database and encryption key separately. Never run `docker compose down -v` on data you want to preserve.
7. The app startup records the additive v2 metadata baseline under a PostgreSQL advisory lock, refuses unknown revisions and incompatible missing-column layouts, and does not destructively alter existing tables. Future non-additive schema revisions need explicit migrations and restore plans.

The default Redis cache contains only short-lived schema metadata, and shares auth attempt limits across replicas; query results and raw prompts are never cached. Background jobs retain only bounded summaries, not raw output. Running jobs with an expired lease become unknown, not automatically retried.

For internet-facing production, add infrastructure-level network/egress restrictions, TLS, deployment and rollback automation, resource budgets, secret management and restore testing. Do not expose Postgres, Redis, or the APIs directly.

### Maintenance and monitoring

The metadata backup sidecar in Compose creates a daily PostgreSQL custom-format archive in the private `metadata_backups` volume (14-day retention, initial backup on startup). It does not touch external database connections. Check `docker compose logs backup` for completed/failed events. CI validates a fresh backup by restoring it to an isolated metadata database and checking fixture records. Repeat restoration in your deployment environment, keep encrypted offsite copies, and store the connection encryption key safely separately. For local SQLite metadata run `python -m app.backup backups/metadata-YYYYMMDD.db` with a new filename; schedule outside the application with Task Scheduler/cron.

Prometheus query: `sql_agent:http_p95_latency_seconds:5m` (seconds, per request area across replicas). Wait for enough traffic and samples to show values. Set `OTEL_EXPORTER_OTLP_ENDPOINT` on the API process only to enable exporting bounded HTTP spans to your trusted OTLP HTTP collector. No query strings, SQL, prompts or credentials are recorded in the custom span attributes. The default is disabled.

The staging topology is not a production release system: terminate HTTPS at a trusted gateway, keep secure cookies enabled, configure monitoring and encrypted offsite backups, and establish a tested rollback procedure before deployment.

### Health-gated release rollback

For this local/staging topology, publish the candidate and known-good application images to a trusted registry first. Use immutable digest references. Back up metadata and confirm both images understand the metadata schema before running:

```sh
python deploy/rollout.py --candidate registry.example/sql-agent@sha256:<candidate-digest> --previous registry.example/sql-agent@sha256:<previous-digest>
```

The command pulls both images before changing services, then recreates the application services without building or deleting volumes. It waits for service readiness and checks health through nginx. A failed candidate triggers automatic recreation with the previous image; exit 1 indicates the rollback succeeded, exit 2 means preflight or rollback failed. A successful release exits 0. This is not a zero-downtime strategy, does not roll back database data, and does not automatically trigger public deployment. Test it with your own immutable images in staging first. Keep the selected image digest in your deployment configuration after a successful rollout.
