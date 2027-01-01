import io
from openpyxl import Workbook, load_workbook
from sqlalchemy import create_engine, text
from app.config import settings
from app.core.files import read_file, xlsx_export
from app.core.analytics import profile_result, suggest_chart
from tests.test_workspace import register


def test_file_analysis_and_formula_safe_export():
    result = read_file(b"category,amount\nA,10\nB,20\nA,10\n,\n", "csv")
    profile = profile_result(result)
    assert profile["duplicate_rows"] == 1
    assert profile["columns"][1]["mean"] == 40 / 3
    assert profile["columns"][0]["nulls"] == 1
    assert suggest_chart(result)["kind"] == "bar"
    result = {"columns": ["=header"], "data": [{"=header": "=1+1"}]}
    workbook = load_workbook(io.BytesIO(xlsx_export(result)))
    assert workbook.active["A1"].data_type == "s"
    assert workbook.active["A2"].value == "=1+1"
    assert workbook.active["A2"].data_type == "s"
    workbook = Workbook()
    workbook.active.append(["label", "value"])
    workbook.active.append(["example", 7])
    workbook.active.append(["formula", "=1+2"])
    stream = io.BytesIO()
    workbook.save(stream)
    result = read_file(stream.getvalue(), "xlsx")
    assert result["data"][0] == {"label": "example", "value": 7}
    assert result["data"][1]["value"] is None


def test_analytics_isolation_and_execution(client, tmp_path, monkeypatch):
    data = tmp_path / "analytics"
    data.mkdir()
    path = data / "sales.db"
    engine = create_engine(f"sqlite:///{path}")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE sales (category TEXT, amount INTEGER)"))
        conn.execute(text("INSERT INTO sales VALUES ('A', 10), ('B', 20)"))
    engine.dispose()
    monkeypatch.setattr(settings, "LOCAL_SQLITE_DIRECTORY", str(data))
    owner, other = register(client, "analyticsowner"), register(client, "analyticsother")
    conn = client.post("/connections/add", headers=owner, json={"connection_name": "Sales",
                          "connection_url": f"sqlite:///{path}"}).json()
    prefix = "/analytics/" + str(conn["id"])
    query = {"sql": "SELECT * FROM sales"}
    assert client.post(prefix + "/profile", headers=other, json=query).status_code == 404
    response = client.post(prefix + "/profile", headers=owner, json=query)
    assert response.status_code == 200, response.text
    assert response.json()["chart"] == {"kind": "bar", "x": "category", "y": "amount"}
    assert response.headers["cache-control"] == "no-store"
    assert client.post(prefix + "/profile", headers=owner, json={"sql": "DELETE FROM sales"}).status_code == 422
    assert client.post(prefix + "/advisor", headers=owner, json=query).json()["estimated_only"]
    assert client.get(prefix + "/health", headers=owner).json()["reachable"]
    dashboard = {"name": "Sales", "tiles": [{"title": "Revenue", **query}]}
    saved = client.post(prefix + "/dashboards", headers=owner, json=dashboard)
    assert saved.status_code == 201, saved.text
    dashboard_id = saved.json()["id"]
    endpoint = prefix + f"/dashboards/{dashboard_id}"
    assert client.post(endpoint + "/run", headers=other).status_code == 404
    assert client.post(endpoint + "/run", headers=owner).json()["tiles"][0]["result"]["row_count"] == 2
    new_dashboard={"name":"Sales and totals","tiles":[{"title":"Revenue",**query},{"title":"Total","sql":"SELECT SUM(amount) AS total FROM sales"}],"expected_revision":saved.json()["revision"]}
    assert client.put(endpoint,headers=other,json=new_dashboard).status_code==404
    updated=client.put(endpoint,headers=owner,json=new_dashboard)
    assert updated.status_code==200, updated.text
    assert len(updated.json()["tiles"])==2
    assert client.put(endpoint,headers=owner,json=new_dashboard).status_code==409
    invalid={**new_dashboard,"expected_revision":updated.json()["revision"],"tiles":[{"title":"unsafe","sql":"DELETE FROM sales"}]}
    assert client.put(endpoint,headers=owner,json=invalid).status_code==422
    assert client.post(endpoint+"/run",headers=owner).json()["tiles"][1]["result"]["data"]==[{"total":30}]

    assert client.post(prefix + "/dashboards", headers=owner, json={"name": "bad", "tiles": [{"title": "bad", "sql": "DROP TABLE sales"}]}).status_code == 422
    metric = {"name": "Revenue", "description": "Total sales value", "sql": "SELECT SUM(amount) AS revenue FROM sales"}
    saved = client.post(prefix + "/metrics", headers=owner, json=metric)
    assert saved.status_code == 201, saved.text
    mid = saved.json()["id"]
    assert client.post(prefix + "/metrics", headers=owner, json=metric).status_code == 409
    assert client.post(prefix + f"/metrics/{mid}/run", headers=owner).json()["result"]["data"] == [{"revenue": 30}]
    assert client.post(prefix + "/report", headers=owner, json=query).status_code == 400
    draft = client.post(prefix + "/import-draft", headers=owner, json={"table": "sales", "columns": ["category", "amount"], "rows": [["a'); DROP TABLE sales;--", 7]]})
    assert draft.status_code == 200, draft.text
    from app.core.mutations import validate_mutation
    assert validate_mutation(draft.json()["sql"], "sqlite", False)[2] == "Insert"
    assert client.post(prefix + "/import-draft", headers=other, json={"table": "sales", "columns": ["category"], "rows": [["x"]]}).status_code == 404
    export = client.post(prefix + "/export-xlsx", headers=owner, json=query)
    assert export.status_code == 200
    assert load_workbook(io.BytesIO(export.content)).active["B2"].value == 10
    assert client.delete("/connections/" + str(conn["id"]), headers=owner).status_code == 204


def test_conversion_file_upload(client):
    owner = register(client, "fileowner")
    conversion = client.post("/analytics/convert", headers=owner, json={"sql": "SELECT 1", "source": "postgresql", "target": "sqlite"})
    assert conversion.status_code == 200
    assert conversion.json()["sql"] == "SELECT 1"
    assert client.post("/analytics/convert", headers=owner, json={"sql": "SELECT 1; DROP TABLE x", "source": "postgresql", "target": "sqlite"}).status_code == 422
    assert client.post("/files/analyze/csv", content=b"a,b\n1,2").status_code == 401
    response = client.post("/files/analyze/csv", headers=owner, content=b"a,b\n1,2")
    assert response.status_code == 200, response.text
    assert response.json()["result"]["data"] == [{"a": 1, "b": 2}]
    assert client.post("/files/analyze/csv", headers=owner, content=b"a" * (2097152 + 1)).status_code == 413
    assert client.post("/files/analyze/xlsx", headers=owner, content=b"not a workbook").status_code == 422


def test_migration_draft_only():
    from app.core.migration import draft_schema
    tables = [{"name": 'order', "columns": [{"name": "id", "type": "INTEGER", "nullable": False, "primary_key": True},
                                          {"name": "label", "type": "VARCHAR(20)", "nullable": True, "primary_key": False}],
               "foreign_keys": []}]
    result = draft_schema(tables, "sqlite", "postgresql")
    assert 'CREATE TABLE "order"' in result["tables"][0]["sql"]
    assert 'PRIMARY KEY ("id")' in result["tables"][0]["sql"]
    assert "no target database" in result["review"][0].lower()
