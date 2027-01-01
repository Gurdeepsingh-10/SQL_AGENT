# SQL Agent 2.0

An assistant-first database workspace for people who do not know SQL. Ask questions, explore and visualize your data, review proposed changes, and collaborate in shared playgrounds. Python/FastAPI backend and React workspace retain the legacy visual theme. An optional CodeMirror editor is available for advanced users.

## Run locally (Python 3.12 and Node 22+)

```sh
python -m venv .venv
# Windows PowerShell: .venv\Scripts\Activate.ps1
# macOS/Linux: source .venv/bin/activate
python -m pip install -r requirements.lock
cp .env.example .env
```

Windows: use `Copy-Item .env.example .env` instead of `cp` if needed. Generate unique secrets:

```sh
python -c "import secrets; print(secrets.token_hex(32))"
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

Set those outputs as `SECRET_KEY` and `CONNECTION_ENCRYPTION_KEY` in the private .env file.
For local HTTP testing set `DATABASE_URL=sqlite:///./sql_agent.db` and `AUTH_COOKIE_SECURE=false`. **Keep AUTH_COOKIE_SECURE=true for HTTPS production.** Set your Groq or Gemini credentials and exact model IDs if you want the AI Copilot. Personal encrypted keys and an operator-configured local OpenAI-compatible endpoint are supported. Do not commit .env. Manual SQL does not require an LLM.

```sh
cd frontend
npm ci
npm run build
cd ..
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --no-access-log
```

Open http://127.0.0.1:8000 for the assistant-first React workspace with the legacy visual theme (or /legacy for the original UI). API documentation: /docs. See [the Playground review guide](docs/PLAYGROUND_REVIEW.md).

For a quick disposable local database instead of manually creating one, run `python setup.py` after installing dependencies and before building the frontend. It creates a new `.env` only if absent, and a separate local demo database without overwriting existing files.

## Target database rules

- Use a dedicated **read-only** database account. PostgreSQL must support certificate verification with a trusted public certificate. Only port 5432 is permitted by default; configure TARGET_POSTGRES_PORTS for other trusted TCP ports.
- Public-host-only network policy is the default. Private networks are opt-in for trusted self-hosting. Do not enable private targets for a public deployment.
- For a local SQLite target, create a separate directory containing only authorized read-only database files and set LOCAL_SQLITE_DIRECTORY to its absolute path. The application's own metadata database is refused.
- The normal editor is read-only; the default AI Playground can draft data and schema changes but cannot execute them without independent approval. Separate SQL mutation credentials and a two-minute single-use approval workflow are available only if ENABLE_SQL_MUTATIONS=true. Regular users can insert and perform filtered updates; admin roles are required for supported destructive and DDL statements. Database-side least privilege is essential. Explicit short atomic data-change transactions are supported; unrestricted scripts and administrative SQL remain blocked.
- MySQL/MariaDB is opt-in via ENABLE_MYSQL_TARGETS and TLS-verified pinned sockets. DuckDB requires LOCAL_DUCKDB_DIRECTORY and uses a read-only connection with external access disabled.
- The explorer pages the default schema in batches of up to 100 tables and searches table names across its full catalog. Query results are capped at 500 rows; the visualizer and AI schema context remain bounded.

## Tests

```sh
python -m pytest -q
```

Tests use temporary SQLite databases, dummy keys, and blocked network access. No test is intended to reach a live provider or database.

## OAuth, roles and AI providers

Register separate OAuth apps with Google and GitHub; set the corresponding CLIENT_ID, CLIENT_SECRET
and REDIRECT_URI variables to the exact callback URLs:
- /auth/google/callback
- /auth/github/callback

Google/GitHub buttons appear only when configured. The React app uses revocable HttpOnly cookies
and a session-bound CSRF token. Linking an existing account by email is deliberately refused.
The legacy API still supports bearer tokens. Admin roles may only be assigned by a trusted local operator
using an existing verified account ID:

```sh
python -m app.manage grant-admin --user-id 1
python -m app.manage revoke-admin --user-id 1
```

Groq is preferred by default, Gemini is the configured fallback. Use LLM_ROUTING_MODE=round_robin
only when you authorize sending data to both providers and want to balance requests. The Copilot
requires explicit consent to send prompt and schema metadata to externally configured providers.
Free-tier quotas are provider-dependent; there is no unlimited-use guarantee.

## CLI and monitoring

```sh
python -m app.cli connections
python -m app.cli schema 1
python -m app.cli query 1 --sql "SELECT 1"
python -m app.cli explain 1 --file query.sql
python -m app.cli export-saved 1 --directory ./queries
```

The CLI prompts for credentials without storing them. Exported saved-query versions can be reviewed and committed to your own Git repository; export never overwrites existing different content. Review exported SQL for sensitive values before sharing. For automation, use a short-lived bearer
token in SQL_AGENT_API_TOKEN. /metrics is available to an administrator with a bearer token
or an authenticated browser session. An operator-provisioned METRICS_SCRAPE_TOKEN authorizes only the metrics endpoint. The staging Compose stack scrapes each API replica separately.

The built workspace includes a PWA manifest and an offline fallback page. It does not cache
database data or query responses.

## Deployment

Dockerfile builds and serves the React assets on the API origin. See [deploy/README.md](deploy/README.md) for the local multi-replica Compose stack, Redis, worker and Prometheus. Configure the required secrets and persistent application database before starting a container. See [the release checklist and supported capabilities](docs/RELEASE.md) before deploying publicly. Use HTTPS, a trusted reverse proxy and network-level egress policy; do not enable private targets. Real Google/GitHub OAuth, LLM providers, and your own database accounts need operator acceptance tests with credentials. The GitHub CI stack separately exercises disposable infrastructure and database fixtures.
