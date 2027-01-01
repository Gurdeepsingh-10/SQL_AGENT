from datetime import timedelta
from sqlalchemy import create_engine, text
from app.config import settings
from app.core.jobs import schedule_due, run_one
from app.core.sessions import utc_now
from app.database import get_db
from app.models.jobs import ScheduledQuery
from tests.test_workspace import register


def test_durable_queue_worker_and_schedule(client, tmp_path, monkeypatch):
    folder = tmp_path / "dbs"
    folder.mkdir()
    path = folder / "data.db"
    engine = create_engine(f"sqlite:///{path}")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE items(id INT)"))
        conn.execute(text("INSERT INTO items VALUES (1),(2)"))
    engine.dispose()
    monkeypatch.setattr(settings, "LOCAL_SQLITE_DIRECTORY", str(folder))
    owner = register(client, "jobowner")
    other = register(client, "jobother")
    connection = client.post("/connections/add", headers=owner, json={"connection_name": "Test", "connection_url": f"sqlite:///{path}"}).json()
    base = "/jobs/" + str(connection["id"])
    q = {"sql": "SELECT * FROM items", "max_rows": 1}
    assert client.post(base, headers=owner, json=q).status_code == 409
    monkeypatch.setattr(settings, "ENABLE_BACKGROUND_JOBS", True)
    assert client.post(base, headers=other, json=q).status_code == 404
    assert client.post(base, headers=owner, json={"sql": "DELETE FROM items"}).status_code == 422
    assert client.post(base, headers=owner, json=q).status_code == 202
    schedule = client.post(base + "/schedules", headers=owner, json={**q, "name": "Periodic", "interval_minutes": 5})
    assert schedule.status_code == 201, schedule.text
    generator = client.app.dependency_overrides[get_db]()
    db = next(generator)
    assert run_one(db)
    assert not run_one(db)
    row = db.get(ScheduledQuery, schedule.json()["id"])
    row.next_run = utc_now() - timedelta(minutes=1)
    db.commit()
    assert schedule_due(db) == 1
    assert schedule_due(db) == 0
    assert run_one(db)
    generator.close()
    jobs = client.get(base, headers=owner).json()["jobs"]
    assert all(j["status"] == "succeeded" and j["row_count"] == 1 for j in jobs)
    assert not any("data" in j for j in jobs)
    assert client.put(base + "/schedules/" + str(schedule.json()["id"]), headers=owner, json={"enabled": False}).status_code == 200
    job = client.post(base, headers=owner, json=q).json()
    assert client.delete(base + "/" + str(job["id"]), headers=owner).status_code == 204
    assert client.delete("/connections/" + str(connection["id"]), headers=owner).status_code == 204
