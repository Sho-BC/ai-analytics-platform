import csv
import datetime
import decimal
import logging
import math
import os
import re
import tempfile
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import duckdb
from openpyxl import load_workbook

logger = logging.getLogger(__name__)

MAX_SQL_LENGTH = 8000
MAX_RESULT_ROWS = 5000
QUERY_TIMEOUT_SECONDS = 20.0
MAX_DISTINCT_VALUES = 40
MAX_KNOWLEDGE_CHARS = 60000
IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
PRODUCTS = ("TV", "BAR")
FREQUENCIES = ("Monthly", "Weekly")
# Products whose folders are loaded and offered to the AI. BAR stays disabled until its data is ready.
ENABLED_PRODUCTS = ("TV",)


class QueryError(Exception):
    pass


class DataSourceError(Exception):
    """The data source could not be reached (connection or authentication), as opposed to a SQL error."""


@dataclass
class TableInfo:
    name: str
    source: str
    row_count: int
    columns: list[dict[str, Any]] = field(default_factory=list)
    product: str | None = None
    frequency: str | None = None


@dataclass(frozen=True)
class DataSnapshot:
    connection: duckdb.DuckDBPyConnection
    tables: tuple[TableInfo, ...]


def table_name_for(path: Path) -> str:
    name = re.sub(r"[^0-9A-Za-z_]+", "_", path.with_suffix("").as_posix()).strip("_").lower()
    if not name or name[0].isdigit():
        name = f"t_{name}"
    return name


def dataset_table_name(product: str, frequency: str) -> str:
    """Same naming as the Databricks AI views (e.g. TV/Monthly -> tv_monthly)."""
    return f"{product}_{frequency}".lower()


def dataset_of(name: str) -> tuple[str, str] | None:
    for product in PRODUCTS:
        for frequency in FREQUENCIES:
            if name.lower() == dataset_table_name(product, frequency):
                return product, frequency
    return None


def describe_schema(tables: tuple[TableInfo, ...] | list[TableInfo]) -> str:
    lines: list[str] = []
    for table in tables:
        lines.append(
            f"テーブル {table.name}（データ元 {table.source}、{table.row_count}行、"
            f"商品 {table.product or '未定義'}、データ粒度 {table.frequency or '未定義'}）"
        )
        for column in table.columns:
            detail = f"- {column['name']} {column['type']}"
            if column.get("comment"):
                detail += f"（{column['comment']}）"
            if "values" in column:
                detail += f" 値: {column['values']}"
            elif "distinct" in column:
                detail += f" 範囲: {column.get('min')} 〜 {column.get('max')}（{column['distinct']}種類、値の一覧は省略）"
            lines.append(detail)
    return "\n".join(lines) if lines else "（データが登録されていません）"


def describe_coverage(tables: tuple[TableInfo, ...] | list[TableInfo]) -> str:
    """Report observed month and week key ranges without assuming continuity."""
    lines: list[str] = []
    for table in tables:
        for column in table.columns:
            if column["name"].upper() not in {"YEARMONTH", "YEARWEEK"}:
                continue
            values = [value for value in column.get("values", []) if value is not None]
            low, high = (min(values), max(values)) if values else (column.get("min"), column.get("max"))
            if low is not None and high is not None:
                detail = f"テーブル {table.name}: {low} 〜 {high}（{column['name'].upper()}）"
                if table.product and table.frequency:
                    detail += f" 商品 {table.product}、データ粒度 {table.frequency}"
                lines.append(detail)
    return "\n".join(lines)


def to_json_value(value: Any) -> Any:
    if value is None or isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, decimal.Decimal):
        return float(value) if value.is_finite() else None
    if isinstance(value, (datetime.date, datetime.datetime, datetime.time)):
        return value.isoformat()
    return str(value)


def validate_select(sql: str) -> str:
    sql = sql.strip().rstrip(";").strip()
    if not sql:
        raise QueryError("SQLが空です。")
    if len(sql) > MAX_SQL_LENGTH:
        raise QueryError("SQLが長すぎます。")
    try:
        statements = duckdb.extract_statements(sql)
    except duckdb.Error as error:
        raise QueryError(f"SQLの構文エラー: {error}") from error
    if len(statements) != 1:
        raise QueryError("SQLは1文のSELECTのみ実行できます。")
    if statements[0].type != duckdb.StatementType.SELECT:
        raise QueryError("SELECT文以外は実行できません。")
    return sql


def load_knowledge(directory: Path, remote_documents: dict[str, str | None] | None = None) -> str:
    disabled = set(PRODUCTS) - set(ENABLED_PRODUCTS)
    documents: dict[str, str] = {}
    if directory.is_dir():
        for path in sorted(directory.rglob("*")):
            if not path.is_file() or path.suffix.lower() not in {".md", ".txt"}:
                continue
            relative = path.relative_to(directory).as_posix()
            documents[relative] = path.read_text(encoding="utf-8", errors="replace")
    if remote_documents is not None:
        for path, content in remote_documents.items():
            if content is None:
                documents.pop(path, None)
            else:
                documents[path] = content
    parts = []
    for relative, text in sorted(documents.items()):
        # Product-specific knowledge lives in data_knowledge/<product>/; skip products not yet enabled.
        path_parts = Path(relative).parts
        if len(path_parts) > 2 and path_parts[0] == "data_knowledge" and path_parts[1] in disabled:
            continue
        text = text.strip()
        if text:
            parts.append(f"<!-- {relative} -->\n{text}")
    knowledge = "\n\n".join(parts)
    if len(knowledge) > MAX_KNOWLEDGE_CHARS:
        logger.warning("Knowledge exceeds %s characters and was truncated.", MAX_KNOWLEDGE_CHARS)
        knowledge = knowledge[:MAX_KNOWLEDGE_CHARS]
    return knowledge


class DataStore:
    engine = "DuckDB"
    label = "ローカルExcel"

    def __init__(self, data_dir: Path) -> None:
        self.data_dir = data_dir
        self._lock = threading.RLock()
        self._connection: duckdb.DuckDBPyConnection | None = None
        self._fingerprint: tuple[tuple[str, int, int], ...] | None = None
        self.tables: list[TableInfo] = []
        self.load_error: str | None = None

    def _source_files(self) -> list[Path]:
        if not self.data_dir.is_dir():
            return []
        disabled = set(PRODUCTS) - set(ENABLED_PRODUCTS)
        return sorted(
            path for path in self.data_dir.rglob("*.xlsx")
            if path.is_file() and not path.name.startswith("~$")
            and not (len(parts := path.relative_to(self.data_dir).parts) > 1 and parts[0] in disabled)
        )

    def _current_fingerprint(self) -> tuple[tuple[str, int, int], ...]:
        fingerprint = []
        for path in self._source_files():
            stat = path.stat()
            fingerprint.append((path.relative_to(self.data_dir).as_posix(), stat.st_mtime_ns, stat.st_size))
        return tuple(fingerprint)

    def ensure_loaded(self) -> None:
        with self._lock:
            try:
                fingerprint = self._current_fingerprint()
                if self._connection is not None and fingerprint == self._fingerprint:
                    return
                connection, tables = self._load(self._source_files())
            except Exception as error:
                logger.exception("Failed to load data files.")
                self.load_error = str(error)
                raise QueryError("データの読み込みに失敗しました。dataフォルダのファイルを確認してください。") from error
            # The previous connection is released by GC so in-flight cursors can finish safely.
            self._connection, self.tables, self._fingerprint = connection, tables, fingerprint
            self.load_error = None
            logger.info("Loaded %s data table(s).", len(tables))

    def snapshot(self) -> DataSnapshot:
        with self._lock:
            self.ensure_loaded()
            if self._connection is None:
                raise QueryError("データが読み込まれていません。")
            return DataSnapshot(connection=self._connection, tables=tuple(self.tables))

    def _load(self, files: list[Path]) -> tuple[duckdb.DuckDBPyConnection, list[TableInfo]]:
        connection = duckdb.connect(":memory:")
        tables: list[TableInfo] = []
        used_names: set[str] = set()
        try:
            for path in files:
                relative = path.relative_to(self.data_dir)
                product: str | None = None
                frequency: str | None = None
                if len(relative.parts) > 1:
                    if (len(relative.parts) < 3 or relative.parts[0] not in PRODUCTS
                            or relative.parts[1] not in FREQUENCIES):
                        raise ValueError(
                            f"{relative.as_posix()}: use TV/Monthly, TV/Weekly, BAR/Monthly or BAR/Weekly."
                        )
                    product, frequency = relative.parts[:2]
                name = dataset_table_name(product, frequency) if product and frequency else table_name_for(relative)
                if name in used_names:
                    if product and frequency:
                        raise ValueError(f"{product}/{frequency}: put only one Excel file in each dataset folder.")
                    raise ValueError(f"Duplicate table name: {name}")
                used_names.add(name)
                self._load_workbook(connection, path, name)
                info = self._profile(connection, name, relative.as_posix())
                info.product, info.frequency = product, frequency
                tables.append(info)
            connection.execute("SET enable_external_access = false")
            connection.execute("SET lock_configuration = true")
        except Exception:
            connection.close()
            raise
        return connection, tables

    @staticmethod
    def _load_workbook(connection: duckdb.DuckDBPyConnection, path: Path, name: str) -> None:
        workbook = load_workbook(path, read_only=True, data_only=True)
        handle, temp_path = tempfile.mkstemp(suffix=".csv")
        try:
            sheet = workbook.worksheets[0]
            rows = sheet.iter_rows(values_only=True)
            header = [str(value).strip() if value is not None else "" for value in next(rows, ())]
            if not header or any(not IDENTIFIER.match(column) for column in header):
                raise ValueError(f"{path.name}: header names must be SQL identifiers.")
            if len({column.upper() for column in header}) != len(header):
                raise ValueError(f"{path.name}: duplicate header names.")
            with os.fdopen(handle, "w", encoding="utf-8", newline="") as output:
                writer = csv.writer(output)
                writer.writerow(header)
                for row in rows:
                    if row is None or all(value is None for value in row):
                        continue
                    writer.writerow(["" if value is None else value for value in row[: len(header)]])
            connection.execute(
                f'CREATE TABLE "{name}" AS SELECT * FROM read_csv(?, header = true, sample_size = -1)',
                [temp_path],
            )
        finally:
            workbook.close()
            try:
                os.unlink(temp_path)
            except FileNotFoundError:
                pass

    @staticmethod
    def _profile(connection: duckdb.DuckDBPyConnection, name: str, source: str) -> TableInfo:
        row_count = connection.execute(f'SELECT COUNT(*) FROM "{name}"').fetchone()[0]
        info = TableInfo(name=name, source=source, row_count=row_count)
        for column, column_type, *_ in connection.execute(f'DESCRIBE "{name}"').fetchall():
            entry: dict[str, Any] = {"name": column, "type": column_type}
            distinct = connection.execute(f'SELECT COUNT(DISTINCT "{column}") FROM "{name}"').fetchone()[0]
            entry["distinct"] = distinct
            if distinct <= MAX_DISTINCT_VALUES:
                values = connection.execute(
                    f'SELECT DISTINCT "{column}" FROM "{name}" ORDER BY 1'
                ).fetchall()
                entry["values"] = [to_json_value(value[0]) for value in values]
            else:
                low, high = connection.execute(f'SELECT MIN("{column}"), MAX("{column}") FROM "{name}"').fetchone()
                entry["min"], entry["max"] = to_json_value(low), to_json_value(high)
            info.columns.append(entry)
        return info

    def schema_text(self, snapshot: DataSnapshot | None = None) -> str:
        return describe_schema((snapshot if snapshot is not None else self.snapshot()).tables)

    def coverage_text(self, snapshot: DataSnapshot | None = None) -> str:
        return describe_coverage((snapshot if snapshot is not None else self.snapshot()).tables)

    def status(self) -> dict[str, Any]:
        try:
            self.ensure_loaded()
        except QueryError:
            pass
        return {
            "source": self.label,
            "tables": [
                {"name": table.name, "source": table.source, "rows": table.row_count}
                for table in self.tables
            ],
            "error": self.load_error,
        }

    def run_query(self, sql: str, snapshot: DataSnapshot | None = None) -> dict[str, Any]:
        sql = validate_select(sql)
        current = snapshot if snapshot is not None else self.snapshot()
        with self._lock:
            cursor = current.connection.cursor()
        timer = threading.Timer(QUERY_TIMEOUT_SECONDS, cursor.interrupt)
        timer.start()
        try:
            cursor.execute(sql)
            columns = [description[0] for description in cursor.description or []]
            rows = cursor.fetchmany(MAX_RESULT_ROWS + 1)
        except duckdb.InterruptException as error:
            raise QueryError("クエリがタイムアウトしました。条件を絞ってください。") from error
        except duckdb.Error as error:
            raise QueryError(f"SQLの実行エラー: {error}") from error
        finally:
            timer.cancel()
            cursor.close()
        if len({column.lower() for column in columns}) != len(columns):
            raise QueryError("結果の列名が重複しています。列に別名を付けてください。")
        truncated = len(rows) > MAX_RESULT_ROWS
        rows = rows[:MAX_RESULT_ROWS]
        return {
            "sql": sql,
            "columns": columns,
            "rows": [[to_json_value(value) for value in row] for row in rows],
            "row_count": len(rows),
            "truncated": truncated,
        }
