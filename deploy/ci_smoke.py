"""Smoke test for disposable local Docker Compose staging only."""
import json
import time
from urllib.request import Request, urlopen


def call(path, body=None, token=None):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    response = urlopen(Request("http://127.0.0.1:8080" + path,
                               data=json.dumps(body).encode() if body is not None else None,
                               headers=headers), timeout=20)
    with response:
        return json.loads(response.read())


def main():
    assert call("/health")["status"] == "healthy"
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
