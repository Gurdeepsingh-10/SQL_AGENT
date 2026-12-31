"""Safe local demo bootstrap (not a package installer).

Run after installing requirements.lock; existing .env and databases are never
overwritten. Creates only a new, disposable target demo database.
"""
import secrets
import sqlite3
from pathlib import Path
from cryptography.fernet import Fernet

ROOT = Path(__file__).resolve().parent


def main():
    target_dir = ROOT / "local-data"
    target_dir.mkdir(exist_ok=True)
    target = target_dir / "demo.db"
    environment = ROOT / ".env"
    if not environment.exists():
        content = (
            f"SECRET_KEY={secrets.token_hex(32)}\n"
            f"CONNECTION_ENCRYPTION_KEY={Fernet.generate_key().decode()}\n"
            "DATABASE_URL=sqlite:///./sql_agent.db\n"
            "AUTH_COOKIE_SECURE=false\n"
            "DEBUG=false\n"
            f'LOCAL_SQLITE_DIRECTORY="{target_dir.as_posix()}"\n'
            "GROQ_API_KEY=\n"
            "GROQ_MODEL=openai/gpt-oss-120b\n"
            "GROQ_FAST_MODEL=openai/gpt-oss-20b\n"
            "GEMINI_API_KEY=\n"
        )
        with environment.open("x", encoding="utf-8") as file:
            file.write(content)
        try:
            environment.chmod(0o600)
        except OSError:
            pass
        print("Created a private local .env with new keys.")
    else:
        print("Existing .env left unchanged. Ensure it permits the local-data directory for the demo.")
    if not target.exists():
        # Create a fresh file exclusively; never run sample SQL on an existing database.
        with target.open("xb"):
            pass
        connection = sqlite3.connect(target)
        try:
            connection.executescript((ROOT / "examples" / "example_schema.sql").read_text(encoding="utf-8"))
            connection.commit()
        except Exception:
            connection.close()
            target.unlink(missing_ok=True)
            raise
        finally:
            connection.close()
        print("Created disposable demo database.")
    print("Build the frontend: cd frontend && npm ci && npm run build")
    print("Start from the repository root: python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --no-access-log")
    print("Register a local account, then add this database URL:")
    print(f"sqlite:///{target.as_posix()}")


if __name__ == "__main__":
    main()
