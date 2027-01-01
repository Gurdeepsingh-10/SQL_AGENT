"""Bounded, deterministic analytics for query results; never executes SQL."""
from collections import Counter
from statistics import mean
import math
import json


def profile_result(result):
    rows = result["data"] or []
    columns = result["columns"]
    profiles = []
    for name in columns:
        values = [row.get(name) for row in rows]
        present = [v for v in values if v is not None]
        numbers = [v for v in present if isinstance(v, (int, float)) and not isinstance(v, bool)
                   and math.isfinite(v)]
        profile = {"column": name, "nulls": len(values) - len(present),
                   "distinct": len({json.dumps(v, sort_keys=True) for v in present}),
                   "empty_strings": sum(v == "" for v in present),
                   "numeric": bool(present) and len(numbers) == len(present)}
        if profile["numeric"]:
            profile.update(minimum=min(numbers), maximum=max(numbers), mean=mean(numbers))
        profiles.append(profile)
    counts = Counter(json.dumps(row, sort_keys=True) for row in rows)
    return {"sample_rows": len(rows), "truncated": result.get("truncated", False),
            "duplicate_rows": sum(count - 1 for count in counts.values()), "columns": profiles,
            "scope": "Returned rows only; this is not a full-table audit."}


def suggest_chart(result, profile=None):
    profile = profile or profile_result(result)
    numeric = [c["column"] for c in profile["columns"] if c["numeric"]]
    categorical = [c["column"] for c in profile["columns"] if not c["numeric"] and c["distinct"] <= 30]
    if numeric and categorical and 1 < profile["sample_rows"] <= 30:
        return {"kind": "bar", "x": categorical[0], "y": numeric[0]}
    if len(numeric) >= 2 and profile["sample_rows"] > 1:
        return {"kind": "scatter", "x": numeric[0], "y": numeric[1]}
    return {"kind": "table"}


def plan_advice(plan):
    text = " ".join(str(row) for row in plan).lower()
    suggestions = []
    if "seq scan" in text or "scan " in text and "using index" not in text:
        suggestions.append("A scan was planned. If the table is large and filters are selective, review indexes and statistics.")
    if "temp b-tree" in text or "sort" in text:
        suggestions.append("Sorting or temporary storage may be needed. Review ORDER BY/GROUP BY and matching indexes.")
    if "nested loop" in text:
        suggestions.append("Check join selectivity and estimated row counts; nested loops can be efficient for small inputs.")
    return suggestions or ["No common scan/sort warning detected. Use measured workload timings before tuning."]
