# SQL Agent 2.0 — revival branch

Python/FastAPI backend, React/CodeMirror workspace, natural-language SQL agent, encrypted database connections, manual SQL editor, schema explorer, query plan, history and versioned saved queries.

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
For local testing set `DATABASE_URL=sqlite:///./sql_agent.db`. To use the legacy AI workflow, configure your own Groq credentials and models. Do not commit .env. Manual SQL does not require an LLM.

```sh
cd frontend
npm ci
npm run build
cd ..
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Open http://127.0.0.1:8000 for the new React workspace (or /legacy for the original UI). API documentation: /docs.

## Target database rules

- Use a dedicated **read-only** database account. PostgreSQL must support certificate verification with a trusted public certificate. Only port 5432 is permitted by default; configure TARGET_POSTGRES_PORTS for other trusted TCP ports.
- Public-host-only network policy is the default. Private networks are opt-in for trusted self-hosting. Do not enable private targets for a public deployment.
- For a local SQLite target, create a separate directory containing only authorized read-only database files and set LOCAL_SQLITE_DIRECTORY to its absolute path. The application's own metadata database is refused.
- SQL writes, batch execution, administrative SQL, unknown functions and unknown dialects are intentionally disabled until transaction-bound authorization and a secure confirmation workflow exist.
- Schema browsing is currently limited to the first 100 tables of the default schema. Query results are capped at 500 rows.

## Tests

```sh
python -m pytest -q
```

Tests use temporary SQLite databases, dummy keys, and blocked network access. No test is intended to reach a live provider or database.

## Deployment

Dockerfile builds and serves the React assets on the API origin. Configure the required secrets and persistent application database before starting a container. Do not merge or deploy without staging and live PostgreSQL validation. OAuth, RBAC, mutations, multi-provider routing and remaining production controls are tracked in docs/REVIVAL.md.
