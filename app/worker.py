"""Run with python -m app.worker on a separate process or container."""
import time
from app.main import app  # register all metadata models before initializing DB
from app.config import settings
from app.database import SessionLocal, init_db
from app.core.jobs import schedule_due, run_one
from app.core.connection_manager import connection_manager
from app.utils.logger import logger


def main():
    if not settings.ENABLE_BACKGROUND_JOBS:
        raise SystemExit("Background jobs are disabled")
    init_db()
    try:
        while True:
            try:
                with SessionLocal() as db:
                    schedule_due(db)
                    worked = run_one(db)
                if not worked:
                    time.sleep(2)
            except Exception as exc:
                logger.warning("Background worker cycle failed (%s)", type(exc).__name__)
                time.sleep(5)
    except KeyboardInterrupt:
        pass
    finally:
        connection_manager.close_all_connections()


if __name__ == "__main__":
    main()
