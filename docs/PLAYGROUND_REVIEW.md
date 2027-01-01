# Assistant-first review checkpoint

This branch deliberately makes the AI playground the main workspace. It restores the
legacy off-white/charcoal, Chakra Petch and Space Mono look (fonts bundled locally),
with a dark theme toggle; the original legacy application is still at /legacy.
The SQL editor remains an advanced tool. No deployment or merge is included.

## Run locally (PowerShell)

From the existing clone, stop the running API with Ctrl+C. Check `git status`;
preserve your own local code edits and .env. Pull the revival branch using fast-forward only.

```powershell
cd D:\Programming\test\SQL_AGENT_V2
git switch revival/production-v2
git pull --ff-only origin revival/production-v2
cd frontend
npm ci
npm run build
cd ..
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --no-access-log
```

If starting a fresh clone, install requirements.lock and run setup.py first.
Open http://127.0.0.1:8000. Existing .env and database metadata are not overwritten;
the new assistant_turns table is created on startup.

## Review checklist

1. Sign in, connect the disposable local example file, and open Playground.
2. Set up AI through AI settings. Shared AI is ready when the operator supplies
   a valid key and model; otherwise choose My own API key, obtain a Groq key from
   https://console.groq.com/keys, paste it into the password input, save it, and
   select the personal provider. Model IDs are configurable (Groq defaults to
   openai/gpt-oss-120b and openai/gpt-oss-20b; provider availability can change).
   Gemini needs an operator-configured supported GEMINI_MODEL. Do not paste
   credentials into chat, commit keys, or assume free quotas are unlimited.
3. Allow AI processing and ask “What tables are available?”, followed by
   “Show the first 10 records in [table]” and “Sort those by [column]”.
   A connection has one persistent conversation with recent context. Previous
   row values aren't stored in conversation history. Questions and proposed SQL
   are retained in owner-scoped metadata (may include sensitive literals).
   New chat clears the displayed conversation, not the separate historical logs
   or write audit. Dashboard assistant counters refer to the current conversation.
4. Switch the database: the conversation should change independently. Browse
   schema explorer, open the visualizer, then Dashboard. Dashboard shows actual
   request success/failure, average response time, proposals, database connectivity,
   visible table/column counts, and committed changes. It does not claim server
   capacity, token costs or exact total database row counts.
5. Click Analyze results after a successful data query, or select a table in
   Analytics. Profile returned rows, visualize numeric/categorical data, export
   Excel/CSV, save and run reports. The sampling cap is 500 rows; reports aren't
   full-table audits.

## Approved changes (disposable SQLite demo or authorized PostgreSQL only)

Default: read-only. For a local disposable demo only, set in the private .env:

```dotenv
ENABLE_SQL_MUTATIONS=true
WRITE_SQLITE_DIRECTORY="D:/Programming/test/SQL_AGENT_V2/local-data"
```

Restart the server. Open advanced Database change permissions (shield) and
configure the same disposable SQLite connection URL as the write target.
For PostgreSQL use a separate least-privilege role for the *same* database.
Regular users may insert and perform filtered updates. A trusted operator can
grant admin permission using the verified local user's ID with
`python -m app.manage grant-admin --user-id ID`; administrators can prepare
supported DELETE, CREATE/ALTER/DROP TABLE, CREATE/DROP INDEX, and PostgreSQL TRUNCATE.
The AI can draft but cannot approve or execute its own writes. Review the exact
SQL, explicitly confirm, and the server consumes a two-minute one-time token.
Results above 1,000 affected DML rows roll back.

Supported TCL: one explicit BEGIN; up to five INSERT/UPDATE/DELETE changes;
COMMIT; plan, approved and run atomically. Any failed statement rolls back the
whole plan. Open transaction sessions, standalone COMMIT/ROLLBACK/SAVEPOINT,
GRANT/REVOKE, arbitrary procedures, unrestricted SQL scripts, and non-transactional
dialect writes are intentionally blocked. This is not universal SQL support.
AI output quality requires real-model testing; a model must not invent data
when field values are missing.

## OAuth

The Google/GitHub OAuth endpoints already exist. Create OAuth apps in the
account that owns the project. Google: Web application OAuth client, configure
the consent screen, and use the exact authorized redirect URI
http://localhost:8000/auth/google/callback. GitHub: OAuth App, homepage
http://localhost:8000 and callback http://localhost:8000/auth/github/callback.
Use localhost consistently for local OAuth. In private .env, set:

```dotenv
GOOGLE_CLIENT_ID=
GOOGLE_CLIENT_SECRET=
GOOGLE_REDIRECT_URI=http://localhost:8000/auth/google/callback
GITHUB_CLIENT_ID=
GITHUB_CLIENT_SECRET=
GITHUB_REDIRECT_URI=http://localhost:8000/auth/github/callback
```

Restart and open http://localhost:8000. The buttons appear when credentials
are configured. For deployment, register the exact HTTPS callback URLs instead,
use secure cookies, and set secrets via the hosting provider. Do not send the
client secrets in chat or commit .env. Live provider logins need testing.
