"""Spark-independent helpers shared by the Databricks pipeline notebooks."""

from __future__ import annotations

import csv
import hashlib
import math
import os
import re
from dataclasses import dataclass, field
from datetime import date, datetime, time
from decimal import Decimal

METADATA_COLUMNS = ("_load_id", "_source_file")
# Characters that Delta tables reject in column names without column mapping, plus backticks.
INVALID_COLUMN_CHARS = set(" ,;{}()\n\t=`")
IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
SIMPLE_TYPES = {"STRING", "INT", "BIGINT", "DOUBLE", "BOOLEAN", "DATE", "TIMESTAMP"}
DECIMAL_TYPE = re.compile(r"^DECIMAL\((\d{1,2}),\s*(\d{1,2})\)$")


@dataclass
class ExcelExtract:
    sheet_name: str
    columns: list[str]
    row_count: int
    column_types: dict[str, str] = field(default_factory=dict)


def find_source_file(directory: str, extensions: tuple[str, ...] = (".xlsx",)) -> str:
    """Return the single data file placed directly in the directory (Excel lock files are ignored)."""
    files = [
        name for name in os.listdir(directory)
        if name.lower().endswith(extensions)
        and not name.startswith(("~$", "."))
        and os.path.isfile(os.path.join(directory, name))
    ]
    if len(files) != 1:
        found = "、".join(sorted(files)) or "なし"
        raise ValueError(f"{directory}: 対象ファイルは1つだけ置いてください（見つかったファイル: {found}）。")
    return os.path.join(directory, files[0])


def sha256_file(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as file:
        for chunk in iter(lambda: file.read(8 * 1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def validate_header(header: list[str], source: str) -> None:
    errors = []
    if not header:
        errors.append("ヘッダー行がありません。")
    for index, name in enumerate(header, start=1):
        if not name:
            errors.append(f"{index}列目のヘッダーが空です。")
        elif INVALID_COLUMN_CHARS & set(name):
            errors.append(f"{name!r}: 空白・記号 ,;{{}}()=` を含む列名は使えません。")
        elif name.lower() in METADATA_COLUMNS:
            errors.append(f"{name!r}: 予約済みの列名です。")
    lowered = [name.lower() for name in header if name]
    duplicates = sorted({name for name in lowered if lowered.count(name) > 1})
    if duplicates:
        errors.append(f"重複した列名があります（大文字・小文字は区別しません）: {', '.join(duplicates)}")
    if errors:
        raise ValueError(f"{source}: " + " / ".join(errors))


def format_cell(value) -> str | None:
    """Convert an Excel cell to text without losing precision. Typing happens in the AI view."""
    if value is None:
        return None
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if not math.isfinite(value):
            return None
        if value.is_integer() and abs(value) < 2**53:
            return str(int(value))
        return repr(value)
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    return str(value)


def _type_name(value) -> str:
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, (int, float, Decimal)):
        return "number"
    if isinstance(value, (datetime, date, time)):
        return "datetime"
    return "text"


def excel_to_csv(xlsx_path: str, csv_path: str, sheet_name: str | None = None) -> ExcelExtract:
    """Stream one worksheet to an RFC 4180 CSV file. The first row is the header."""
    from openpyxl import load_workbook

    workbook = load_workbook(xlsx_path, read_only=True, data_only=True)
    try:
        sheet = workbook[sheet_name] if sheet_name else workbook.worksheets[0]
        rows = sheet.iter_rows(values_only=True)
        raw_header = list(next(rows, ()))
        while raw_header and raw_header[-1] is None:
            raw_header.pop()
        header = ["" if value is None else str(value).strip() for value in raw_header]
        validate_header(header, f"{os.path.basename(xlsx_path)} [{sheet.title}]")

        width = len(header)
        observed: list[set[str]] = [set() for _ in header]
        row_count = 0
        with open(csv_path, "w", encoding="utf-8", newline="") as file:
            writer = csv.writer(file, lineterminator="\n")
            writer.writerow(header)
            for excel_row, row in enumerate(rows, start=2):
                values = list(row)
                if any(value not in (None, "") for value in values[width:]):
                    raise ValueError(f"{sheet.title} {excel_row}行目: ヘッダーのない列に値があります。")
                values = (values + [None] * width)[:width]
                if all(value is None for value in values):
                    continue
                texts = []
                for index, value in enumerate(values):
                    if value is not None:
                        observed[index].add(_type_name(value))
                    text = format_cell(value)
                    texts.append("" if text is None else text)
                writer.writerow(texts)
                row_count += 1
        column_types = {name: "|".join(sorted(types)) or "empty" for name, types in zip(header, observed)}
        return ExcelExtract(sheet.title, header, row_count, column_types)
    finally:
        workbook.close()


def missing_months(periods: list[int]) -> list[str]:
    """List YYYYMM values absent between the first and last month."""
    months = sorted({period for period in periods if period is not None})
    if not months:
        return []
    present = set(months)
    missing = []
    year, month = divmod(months[0], 100)
    while year * 100 + month < months[-1]:
        if year * 100 + month not in present:
            missing.append(f"{year}{month:02d}")
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    return missing


def diff_snapshots(previous: dict | None, current: dict) -> list[dict]:
    """Compare the previous and current load snapshots and describe what changed."""
    if previous is None:
        return [{"change_type": "first_load", "column_name": None, "previous_value": None, "current_value": None}]

    changes = []

    def add(change_type, column=None, before=None, after=None):
        changes.append({
            "change_type": change_type,
            "column_name": column,
            "previous_value": None if before is None else str(before),
            "current_value": None if after is None else str(after),
        })

    before_columns = list(previous.get("columns") or [])
    after_columns = list(current["columns"])
    for column in after_columns:
        if column not in before_columns:
            add("column_added", column)
    for column in before_columns:
        if column not in after_columns:
            add("column_removed", column)
    common_before = [column for column in before_columns if column in after_columns]
    common_after = [column for column in after_columns if column in before_columns]
    if common_before != common_after:
        add("column_order_changed", None, ",".join(common_before), ",".join(common_after))

    before_types = previous.get("column_types") or {}
    for column, after_type in (current.get("column_types") or {}).items():
        before_type = before_types.get(column)
        if before_type is not None and before_type != after_type:
            add("column_type_changed", column, before_type, after_type)

    for key, change_type in (
        ("row_count", "row_count_changed"),
        ("period_min", "period_start_changed"),
        ("period_max", "period_end_changed"),
    ):
        if previous.get(key) != current.get(key):
            add(change_type, None, previous.get(key), current.get(key))
    before_missing = list(previous.get("missing_periods") or [])
    after_missing = list(current.get("missing_periods") or [])
    if before_missing != after_missing:
        add("missing_periods_changed", None, ",".join(before_missing), ",".join(after_missing))
    return changes


def quote_identifier(name: str) -> str:
    return "`" + name.replace("`", "``") + "`"


def quote_name(*parts: str) -> str:
    return ".".join(quote_identifier(part) for part in parts)


def sql_string(value: str | None) -> str:
    if value is None:
        return "NULL"
    return "'" + value.replace("\\", "\\\\").replace("'", "\\'") + "'"


def normalize_type(data_type: str | None) -> str | None:
    text = re.sub(r"\s+", " ", (data_type or "").strip().upper())
    if text in SIMPLE_TYPES:
        return text
    match = DECIMAL_TYPE.match(text)
    if match:
        precision, scale = int(match.group(1)), int(match.group(2))
        if 1 <= precision <= 38 and scale <= precision:
            return f"DECIMAL({precision},{scale})"
    return None


def validate_mapping(mapping: list[dict], raw_columns: list[str]) -> list[str]:
    """Check published column settings before generating the AI view."""
    if not mapping:
        return ["公開済みのカラム設定がありません。"]
    errors = []
    available = set(raw_columns)
    targets: dict[str, str] = {}
    for item in mapping:
        source = item.get("source_column")
        target = item.get("target_column")
        label = f"{source} → {target}"
        if source not in available:
            errors.append(f"{label}: 元カラムがRawにありません。")
        if not target or not IDENTIFIER.match(target):
            errors.append(f"{label}: AI用カラム名は英字・数字・_ で、先頭は英字か _ にしてください。")
        elif target.lower() in targets:
            errors.append(f"{label}: AI用カラム名が {targets[target.lower()]} と重複しています。")
        else:
            targets[target.lower()] = label
        if normalize_type(item.get("data_type")) is None:
            errors.append(f"{label}: 型 {item.get('data_type')!r} は使えません。")
    return errors


def _cast_expression(source: str, data_type: str) -> str:
    column = quote_identifier(source)
    if data_type == "STRING":
        return column
    return f"TRY_CAST(NULLIF(TRIM({column}), '') AS {data_type})"


def _ordered(mapping: list[dict]) -> list[dict]:
    return sorted(mapping, key=lambda item: (item.get("ordinal") or 0, item["target_column"]))


def build_cast_check_sql(raw_table: str, mapping: list[dict]) -> str | None:
    """Count non-empty raw values that cannot be converted to the configured type."""
    checks = []
    for item in _ordered(mapping):
        data_type = normalize_type(item["data_type"])
        if data_type == "STRING":
            continue
        column = quote_identifier(item["source_column"])
        checks.append(
            f"COUNT_IF(NULLIF(TRIM({column}), '') IS NOT NULL "
            f"AND {_cast_expression(item['source_column'], data_type)} IS NULL) "
            f"AS {quote_identifier(item['target_column'])}"
        )
    if not checks:
        return None
    return f"SELECT {', '.join(checks)} FROM {raw_table}"


def build_view_sql(view_name: str, raw_table: str, mapping: list[dict], comment: str | None = None) -> str:
    ordered = _ordered(mapping)
    column_specs = ",\n  ".join(
        f"{quote_identifier(item['target_column'])} COMMENT {sql_string(item.get('description') or '')}"
        for item in ordered
    )
    select_list = ",\n  ".join(
        _cast_expression(item["source_column"], normalize_type(item["data_type"])) for item in ordered
    )
    view_comment = f"\nCOMMENT {sql_string(comment)}" if comment else ""
    return (
        f"CREATE OR REPLACE VIEW {view_name} (\n  {column_specs}\n){view_comment}\n"
        f"AS SELECT\n  {select_list}\nFROM {raw_table}"
    )


def mapping_fingerprint(mapping: list[dict]) -> str:
    keys = ("ordinal", "source_column", "target_column", "data_type", "description")
    text = "\n".join("\t".join(str(item.get(key)) for key in keys) for item in _ordered(mapping))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()
