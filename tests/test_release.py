import subprocess
from pathlib import Path
import importlib.util

import pytest
from sqlalchemy import create_engine, inspect, select
from app.database import upgrade_metadata, schema_revisions, SCHEMA_REVISION, Base
from app.cli import export_saved


def test_additive_metadata_baseline_preserves_data(tmp_path):
    from app.models.user import User
    engine = create_engine(f"sqlite:///{(tmp_path / 'legacy.db').as_posix()}")
    with engine.begin() as db:
        User.__table__.create(db)
        db.execute(User.__table__.insert().values(email="legacy@example.com", username="legacy",
                                                  hashed_password="legacy-hash"))
        upgrade_metadata(db)
        upgrade_metadata(db)
        assert db.execute(select(schema_revisions.c.revision)).scalars().all() == [SCHEMA_REVISION]
        assert db.execute(select(User.__table__.c.username)).scalar_one() == "legacy"
        assert set(Base.metadata.tables) <= set(inspect(db).get_table_names())
        db.execute(schema_revisions.insert().values(revision="future"))
        with pytest.raises(RuntimeError, match="Unsupported metadata"):
            upgrade_metadata(db)
    engine.dispose()


def test_unknown_legacy_layout_is_not_silently_changed(tmp_path):
    engine = create_engine(f"sqlite:///{(tmp_path / 'broken.db').as_posix()}")
    with engine.begin() as db:
        db.exec_driver_sql("CREATE TABLE users (id INTEGER PRIMARY KEY)")
        with pytest.raises(RuntimeError, match="Incompatible"):
            upgrade_metadata(db)
        assert inspect(db).get_table_names() == ["users"]
    engine.dispose()


def test_git_export_never_overwrites(tmp_path):
    data = [{"id": 4, "version": 2, "name": "../secret", "sql": "SELECT 1;"}]
    assert export_saved(data, tmp_path) == 1
    assert export_saved(data, tmp_path) == 0
    assert (tmp_path / "query-4-v2.sql").read_text() == "SELECT 1;\n"
    data[0]["sql"] = "SELECT 2;"
    with pytest.raises(ValueError, match="overwrite"):
        export_saved(data, tmp_path)


def test_rollout_health_gate_restores_previous_image():
    path = Path(__file__).resolve().parents[1] / "deploy" / "rollout.py"
    spec = importlib.util.spec_from_file_location("rollout", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    candidate = "example/sqlagent@sha256:" + "a" * 64
    previous = "example/sqlagent@sha256:" + "b" * 64
    images = []
    def runner(args, **kwargs):
        if "up" in args:
            images.append(kwargs["env"]["SQL_AGENT_IMAGE"])
            if images[-1] == candidate:
                raise subprocess.CalledProcessError(1, args)
    assert module.rollout(candidate, previous, runner=runner) == 1
    assert images == [candidate, previous]
    with pytest.raises(ValueError):
        module.rollout("example:latest", previous, runner=runner)
