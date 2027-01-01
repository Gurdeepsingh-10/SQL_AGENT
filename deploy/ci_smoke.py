"""Smoke test for disposable local Docker Compose staging only."""
import json
import time
import statistics
import subprocess
from concurrent.futures import ThreadPoolExecutor
from urllib.request import Request, urlopen
from urllib.error import HTTPError


def call(path, body=None, token=None, method=None):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    response = urlopen(Request("http://127.0.0.1:8080" + path,
                               data=json.dumps(body).encode() if body is not None else None,
                               headers=headers, method=method), timeout=20)
    with response:
        return json.loads(response.read())


def reject(status, *args, **kwargs):
    try:
        call(*args, **kwargs)
    except HTTPError as exc:
        assert exc.code == status, f"Expected HTTP {status}, got {exc.code}"
    else:
        raise AssertionError(f"Expected HTTP {status}")


def postgres_target(token):
    connection = call("/connections/add", {"connection_name":"Disposable TLS PostgreSQL",
                       "connection_url":"postgresql://ci_reader:ci-reader-fixture@target-db:5432/ci_target"}, token)
    cid=connection["id"]
    work=f"/workspace/{cid}"
    mutation=f"/mutations/{cid}"
    catalog=call(work+"/schema",token=token)
    assert catalog["dialect"]=="postgresql" and any(t["name"]=="items" for t in catalog["tables"])
    sql="SELECT amount FROM items WHERE id=1"
    assert call(work+"/query",{"sql":sql},token)["data"]==[{"amount":10}]
    # Manual editor must never mutate, even with global approved writes enabled.
    assert not call(work+"/query",{"sql":"UPDATE items SET amount=4 WHERE id=1"},token)["success"]
    reject(422,mutation+"/credentials",{"connection_url":"postgresql://ci_reader:ci-reader-fixture@target-db:5432/ci_target"},token,method="PUT")
    assert call(mutation+"/credentials",{"connection_url":"postgresql://ci_writer:ci-writer-fixture@target-db:5432/ci_target"},token,method="PUT")["configured"]
    reject(403,mutation+"/preview",{"sql":"DELETE FROM items WHERE id=1"},token)
    approval=call(mutation+"/preview",{"sql":"UPDATE items SET amount=11 WHERE id=1"},token)
    assert call(mutation+"/execute",{"token":approval["token"]},token)["affected_rows"]==1
    reject(409,mutation+"/execute",{"token":approval["token"]},token)
    assert call(work+"/query",{"sql":sql},token)["data"]==[{"amount":11}]
    approval=call(mutation+"/preview",{"sql":"BEGIN; UPDATE items SET amount=99 WHERE id=1; INSERT INTO items (id, category, amount) VALUES (1, 'duplicate', 1); COMMIT;"},token)
    reject(422,mutation+"/execute",{"token":approval["token"]},token)
    assert call(work+"/query",{"sql":sql},token)["data"]==[{"amount":11}]
    print("Disposable TLS PostgreSQL read-only, role checks, single-use write and rollback passed")


def main():
    assert call("/health")["status"] == "healthy"
    def measure(_):
        started = time.perf_counter()
        assert call("/health")["status"] == "healthy"
        return (time.perf_counter() - started) * 1000
    with ThreadPoolExecutor(max_workers=6) as pool:
        durations = []
        # The gateway permits 10 requests/s with a bounded burst. Pace six
        # concurrent requests per second; this is latency, not a flood test.
        for batch in range(10):
            durations.extend(pool.map(measure, range(batch * 6, (batch + 1) * 6)))
            time.sleep(1)
    print("Disposable Compose health-request p95: %.2f ms (60 requests, 6 workers, 6 requests/s)" %
          statistics.quantiles(durations, n=100, method="inclusive")[94])
    account = {"username": "smoketest", "email": "smoke@example.com", "password": "disposable-smoke-password"}
    call("/auth/register", account)
    token = call("/auth/login", {"email": account["email"], "password": account["password"]})["access_token"]
    for _ in range(4):
        assert call("/auth/me", token=token)["username"] == "smoketest"
    key = call("/api-keys", {"label": "smoke", "expires_days": 1}, token=token)["token"]
    assert call("/connections/list", token=key) == []
    connection = call("/connections/add", {"connection_name": "Disposable CI DB",
                       "connection_url": "sqlite:////ci-data/demo.db"}, token=token)
    cid = connection["id"]
    result = call(f"/workspace/{cid}/query", {"sql": "SELECT * FROM items"}, token=key)
    assert result["success"] and result["row_count"] == 2
    job = call(f"/jobs/{cid}", {"sql": "SELECT * FROM items"}, token=token)
    for _ in range(10):
        jobs = call(f"/jobs/{cid}", token=token)["jobs"]
        if any(j["id"] == job["id"] and j["status"] == "succeeded" for j in jobs):
            break
        time.sleep(2)
    else:
        raise RuntimeError("Durable worker did not finish the disposable read-only query")
    time.sleep(2)  # Let the gateway's per-peer request budget replenish.
    postgres_target(token)
    subprocess.run(["docker","compose","-f","compose.yaml","-f","deploy/compose.ci.yaml","exec","-T","backup","sh","/ci-restore-drill.sh"],check=True)
    # Verify both API replicas are scraped, including the dedicated scrape token.
    for _ in range(20):
        with urlopen("http://127.0.0.1:9090/api/v1/targets", timeout=10) as response:
            targets = json.load(response)["data"]["activeTargets"]
        if len(targets) == 2 and all(t["health"] == "up" for t in targets):
            print("Compose authentication, shared metadata, service key and both Prometheus targets work")
            return
        time.sleep(3)
    raise RuntimeError("Both Prometheus scrape targets did not become healthy")


if __name__ == "__main__":
    main()
