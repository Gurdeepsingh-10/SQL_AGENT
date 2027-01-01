"""Small, in-memory CSV/XLSX analysis; no uploads retained or formulas evaluated."""
import csv
import io
import json
import math
import zipfile
from openpyxl import load_workbook, Workbook

MAX_UPLOAD = 2 * 1024 * 1024
MAX_ROWS = 500
MAX_COLS = 100


def _value(value):
    if value is None or isinstance(value, (bool, int)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else str(value)
    return str(value)[:4000]


def _csv_value(value):
    if value == "":
        return None
    # Avoid unintentional loss of leading zeros (IDs, phone numbers).
    if value.strip() == value and not (len(value) > 1 and value.startswith("0") and not value.startswith("0.")):
        try:
            n = float(value)
            if math.isfinite(n):
                return int(n) if n.is_integer() and abs(n) < 2**53 else n
        except ValueError:
            pass
    return _value(value)


def _collect(iterator, *, csv_mode=False):
    raw = next(iterator, None)
    if not raw or len(raw) > MAX_COLS:
        raise ValueError("A header row with at most 100 columns is required")
    columns = [str(v)[:120] if v is not None and str(v).strip() else f"column_{i + 1}"
               for i, v in enumerate(raw)]
    if len(set(columns)) != len(columns):
        raise ValueError("Column names must be unique")
    data, used, truncated = [], 0, False
    for row in iterator:
        if len(data) >= MAX_ROWS:
            truncated = True
            break
        if len(row) > len(columns):
            raise ValueError("Rows cannot contain more columns than the header")
        record = {name: (_csv_value(row[i]) if csv_mode else _value(row[i])) if i < len(row) else None
                  for i, name in enumerate(columns)}
        used += len(json.dumps(record, ensure_ascii=False).encode())
        if used > 2 * 1024 * 1024:
            truncated = True
            break
        data.append(record)
    return {"success": True, "data": data, "columns": columns, "row_count": len(data), "truncated": truncated}


def read_file(content, kind):
    if not content or len(content) > MAX_UPLOAD:
        raise ValueError("File must be between 1 byte and 2 MiB")
    if kind == "csv":
        return _collect(iter(csv.reader(io.StringIO(content.decode("utf-8-sig"), newline=""), strict=True)), csv_mode=True)
    if kind != "xlsx":
        raise ValueError("Unsupported file format")
    # Check the entire archive before XML parsing to limit decompression bombs.
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        entries = archive.infolist()
        if (len(entries) > 256 or sum(i.file_size for i in entries) > 12 * 1024 * 1024
                or any(i.flag_bits & 1 for i in entries)):
            raise ValueError("Workbook exceeds the supported archive limits")
    workbook = load_workbook(io.BytesIO(content), read_only=True, data_only=True, keep_links=False)
    try:
        sheet = workbook.worksheets[0]
        if sheet.max_column and sheet.max_column > MAX_COLS:
            raise ValueError("Workbook exceeds the column limit")
        return _collect(iter(sheet.iter_rows(values_only=True, max_col=MAX_COLS))) if not sheet.max_column else _collect(iter(sheet.iter_rows(values_only=True)))
    finally:
        workbook.close()


def xlsx_export(result):
    workbook = Workbook(write_only=True)
    sheet = workbook.create_sheet("Results")
    from openpyxl.cell import WriteOnlyCell

    def safe_cell(value):
        cell = WriteOnlyCell(sheet, value=value)
        if isinstance(value, str):
            # Explicit string type prevents formulas from being reinterpreted.
            cell.data_type = "s"
        return cell

    columns = result["columns"]
    sheet.append([safe_cell(v) for v in columns])
    for row in result["data"]:
        sheet.append([safe_cell(row[c]) for c in columns])
    stream = io.BytesIO()
    workbook.save(stream)
    return stream.getvalue()
