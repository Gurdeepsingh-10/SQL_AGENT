# Local multi-replica staging

This compose file creates a disposable PostgreSQL metadata database (TLS with an ephemeral self-signed staging certificate; public deployments require a trusted CA), Redis coordination, two API replicas, an nginx local gateway, a durable read-only query worker and Prometheus. No external database credentials are needed for the infrastructure itself. The stack is not a public production deployment; both exposed ports bind to loopback. Docker runtime is unavailable in the local execution environment; the GitHub CI smoke validates the disposable Compose stack and browser flow.

1. Create a private root `.env` from `.env.example`. Generate distinct random URL-safe hex values (32 bytes each) for SECRET_KEY, POSTGRES_PASSWORD, REDIS_PASSWORD and METRICS_SCRAPE_TOKEN. Generate a Fernet encryption key for CONNECTION_ENCRYPTION_KEY. Never commit these.
2. Write the exact METRICS_SCRAPE_TOKEN to `deploy/metrics.token` (no extra content). Set file permissions allowing the Prometheus container to read it while restricting unrelated users.
3. For local HTTP testing only use AUTH_COOKIE_SECURE=false. For external HTTPS staging/production require TLS termination, trusted forwarding, AUTH_COOKIE_SECURE=true, precise ALLOWED_ORIGINS and OAuth callbacks.
4. Run `docker compose config --quiet` and `docker compose up --build -d`. Browse http://localhost:8080 and Prometheus at http://localhost:9090. Use `docker compose ps` and `docker compose logs worker` to verify health. The compose network subnet may need adjustment on hosts with conflicting networks; update the trusted nginx IP together with the subnet.
5. Test authentication, target database TLS, read-only query execution, jobs, failover and Prometheus targets before exposing any service. Use disposable test databases. Writes remain disabled in this compose template.
6. Back up the metadata database and encryption key separately. Never run `docker compose down -v` on data you want to preserve.
7. The app startup creates additive metadata tables under a PostgreSQL advisory lock. This does not replace a full versioned schema-upgrade/rollback migration process for future changes.

The default Redis cache contains only short-lived schema metadata, and shares auth attempt limits across replicas; query results and raw prompts are never cached. Background jobs retain only bounded summaries, not raw output. Running jobs with an expired lease become unknown, not automatically retried.

For internet-facing production, add infrastructure-level network/egress restrictions, TLS, deployment and rollback automation, resource budgets, secret management and restore testing. Do not expose Postgres, Redis, or the APIs directly.
