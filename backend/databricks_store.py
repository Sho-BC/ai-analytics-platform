import logging
import os
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import sqlglot
from sqlglot import exp

from analytics import (
    ENABLED_PRODUCTS,
    IDENTIFIER,
    MAX_DISTINCT_VALUES,
    MAX_RESULT_ROWS,
    MAX_SQL_LENGTH,
    DataSourceError,
    QueryError,
    TableInfo,
    dataset_of,
    describe_coverage,
    describe_schema,
    to_json_value,
)

logger = logging.getLogger(__name__)

# Defence in depth: the token should only have SELECT on the AI views, but never let generated SQL
# read files, call external services or run paid AI functions.
BLOCKED_FUNCTIONS = {
    "http_request", "secret", "list_secrets", "reflect", "java_method", "try_reflect",
    "vector_search", "cloud_files_state",
}
BLOCKED_FUNCTION_PREFIXES = ("ai_", "read_")
PROFILED_TYPES = ("string", "int", "bigint", "smallint", "tinyint", "double", "float", "decimal", "boolean", "date", "timestamp")


@dataclass(frozen=True)
class DatabricksSnapshot:
    tables: tuple[TableInfo, ...]


def quote(name: str) -> str:
    return f"`{name.replace('`', '``')}`"


def validate_databricks_select(sql: str, allowed_tables: set[str], catalog: str, schema: str) -> str:
    sql = sql.strip().rstrip(";").strip()
    if not sql:
        raise QueryError("SQLが空です。")
    if len(sql) > MAX_SQL_LENGTH:
        raise QueryError("SQLが長すぎます。")
    try:
        statements = [statement for statement in sqlglot.parse(sql, read="databricks") if statement is not None]
    except sqlglot.errors.SqlglotError as error:
        raise QueryError(f"SQLの構文エラー: {error}") from error
    if len(statements) != 1:
        raise QueryError("SQLは1文のSELECTのみ実行できます。")
    tree = statements[0]
    if not isinstance(tree, exp.Query):
        raise QueryError("SELECT文以外は実行できません。")

    ctes = {cte.alias_or_name.lower() for cte in tree.find_all(exp.CTE)}
    allowed = {name.lower() for name in allowed_tables}
    for table in tree.find_all(exp.Table):
        name, db, table_catalog = table.name.lower(), table.db.lower(), table.catalog.lower()
        if not db and not table_catalog and name in ctes:
            continue
        if (not name or name not in allowed or db not in ("", schema.lower())
                or table_catalog not in ("", catalog.lower())):
            raise QueryError(
                f"使用できないテーブルです: {table.sql(dialect='databricks')}。"
                f"使えるテーブル: {', '.join(sorted(allowed)) or 'なし'}"
            )
    for function in tree.find_all(exp.Func):
        name = (function.name if isinstance(function, exp.Anonymous) else function.sql_name()).lower()
        if name in BLOCKED_FUNCTIONS or name.startswith(BLOCKED_FUNCTION_PREFIXES):
            raise QueryError(f"使用できない関数です: {name}")
    return sql


class DatabricksStore:
    """Reads the AI views (catalog.schema) through a Databricks SQL Warehouse."""

    engine = "Databricks SQL"
    label = "Databricks"

    def __init__(
        self,
        server_hostname: str,
        http_path: str,
        access_token: str,
        catalog: str,
        schema: str,
        refresh_seconds: float = 600.0,
        query_timeout_seconds: int = 120,
        connect: Callable[..., Any] | None = None,
        client_id: str = "",
        client_secret: str = "",
        knowledge_schema: str = "knowledge",
    ) -> None:
        self.server_hostname = server_hostname.removeprefix("https://").strip("/")
        self.http_path = http_path
        self.access_token = access_token
        self.client_id = client_id
        self.client_secret = client_secret
        self.knowledge_schema = knowledge_schema
        self.catalog = catalog
        self.schema = schema
        self.refresh_seconds = refresh_seconds
        self.query_timeout_seconds = query_timeout_seconds
        self._connect = connect
        self._lock = threading.RLock()
        self._snapshot: DatabricksSnapshot | None = None
        self._loaded_at = 0.0
        self.tables: list[TableInfo] = []
        self.load_error: str | None = None

    @classmethod
    def from_env(cls) -> "DatabricksStore":
        return cls(
            server_hostname=os.getenv("DATABRICKS_SERVER_HOSTNAME", "").strip(),
            http_path=os.getenv("DATABRICKS_HTTP_PATH", "").strip(),
            access_token=os.getenv("DATABRICKS_TOKEN", "").strip(),
            catalog=os.getenv("DATABRICKS_CATALOG", "hemk_ai_platform").strip(),
            schema=os.getenv("DATABRICKS_SCHEMA", "ai").strip(),
            refresh_seconds=float(os.getenv("DATABRICKS_SCHEMA_REFRESH_SECONDS", "600")),
            client_id=os.getenv("DATABRICKS_CLIENT_ID", "").strip(),
            client_secret=os.getenv("DATABRICKS_CLIENT_SECRET", "").strip(),
            knowledge_schema=os.getenv("DATABRICKS_KNOWLEDGE_SCHEMA", "knowledge").strip(),
        )

    @property
    def qualified_schema(self) -> str:
        return f"{quote(self.catalog)}.{quote(self.schema)}"

    @property
    def qualified_knowledge_schema(self) -> str:
        if not IDENTIFIER.match(self.knowledge_schema):
            raise DataSourceError("DATABRICKS_KNOWLEDGE_SCHEMAは英数字とアンダースコアで指定してください。")
        return f"{quote(self.catalog)}.{quote(self.knowledge_schema)}"

    def _open(self) -> Any:
        if not all((self.server_hostname, self.http_path)):
            raise DataSourceError(
                "Databricksの接続先がありません。DATABRICKS_SERVER_HOSTNAME / DATABRICKS_HTTP_PATH を設定してください。"
            )
        oauth_values = (self.client_id, self.client_secret)
        if any(oauth_values) and not all(oauth_values):
            raise DataSourceError("OAuth M2Mを使う場合はDATABRICKS_CLIENT_IDとDATABRICKS_CLIENT_SECRETの両方を設定してください。")
        use_oauth = all(oauth_values)
        if not use_oauth and not self.access_token:
            raise DataSourceError(
                "Databricksの認証設定がありません。OAuth M2MのDATABRICKS_CLIENT_ID / DATABRICKS_CLIENT_SECRET、"
                "または開発用のDATABRICKS_TOKENを設定してください。"
            )
        if not (IDENTIFIER.match(self.catalog) and IDENTIFIER.match(self.schema)):
            raise DataSourceError("DATABRICKS_CATALOG / DATABRICKS_SCHEMA は英数字とアンダースコアで指定してください。")
        connect = self._connect
        if connect is None:
            from databricks import sql as databricks_sql

            connect = databricks_sql.connect
        try:
            options: dict[str, Any] = dict(
                server_hostname=self.server_hostname,
                http_path=self.http_path,
                catalog=self.catalog,
                schema=self.schema,
                session_configuration={"STATEMENT_TIMEOUT": str(self.query_timeout_seconds)},
                user_agent_entry="gsm-market-analysis-chat",
            )
            if use_oauth:
                from databricks.sdk.core import Config, oauth_service_principal

                def credentials_provider() -> Any:
                    config = Config(
                        host=f"https://{self.server_hostname}",
                        auth_type="oauth-m2m",
                        scopes=["sql:read:restricted-query"],
                        client_id=self.client_id,
                        client_secret=self.client_secret,
                    )
                    return oauth_service_principal(config)

                options["credentials_provider"] = credentials_provider
            else:
                options["access_token"] = self.access_token
            return connect(**options)
        except Exception as error:
            logger.warning("Databricks connection failed: %s", error)
            raise DataSourceError("Databricksに接続できませんでした。接続先・認証情報・SQLウェアハウスを確認してください。") from error

    def _execute(self, connection: Any, sql: str, parameters: dict[str, Any] | None = None) -> tuple[list[str], list[tuple]]:
        with connection.cursor() as cursor:
            cursor.execute(sql, parameters)
            columns = [description[0] for description in cursor.description or []]
            return columns, [tuple(row) for row in cursor.fetchall()]

    def ensure_loaded(self) -> None:
        with self._lock:
            if self._snapshot is not None and time.monotonic() - self._loaded_at < self.refresh_seconds:
                return
            try:
                connection = self._open()
                try:
                    tables = self._load(connection)
                finally:
                    connection.close()
            except Exception as error:
                logger.exception("Failed to load Databricks views.")
                self.load_error = str(error)
                if isinstance(error, DataSourceError):
                    raise QueryError(str(error)) from error
                raise QueryError("Databricksのデータ定義を取得できませんでした。AIビューと権限を確認してください。") from error
            self._snapshot, self.tables = DatabricksSnapshot(tables=tuple(tables)), tables
            self._loaded_at = time.monotonic()
            self.load_error = None
            logger.info("Loaded %s Databricks view(s).", len(tables))

    def snapshot(self) -> DatabricksSnapshot:
        with self._lock:
            self.ensure_loaded()
            assert self._snapshot is not None
            return self._snapshot

    def _load(self, connection: Any) -> list[TableInfo]:
        _, rows = self._execute(
            connection,
            f"""SELECT c.table_name, c.column_name, c.full_data_type, c.comment
            FROM {quote(self.catalog)}.information_schema.columns c
            WHERE c.table_schema = :schema
            ORDER BY c.table_name, c.ordinal_position""",
            {"schema": self.schema},
        )
        columns_by_table: dict[str, list[tuple[str, str, str | None]]] = {}
        for table_name, column_name, data_type, comment in rows:
            columns_by_table.setdefault(table_name, []).append((column_name, data_type, comment))

        tables: list[TableInfo] = []
        for name, columns in columns_by_table.items():
            dataset = dataset_of(name)
            if dataset is not None and dataset[0] not in ENABLED_PRODUCTS:
                continue
            info = self._profile(connection, name, columns)
            info.product, info.frequency = dataset if dataset else (None, None)
            tables.append(info)
        return tables

    def _profile(self, connection: Any, name: str, columns: list[tuple[str, str, str | None]]) -> TableInfo:
        source = f"{self.catalog}.{self.schema}.{name}"
        target = f"{self.qualified_schema}.{quote(name)}"
        profiled = [column for column in columns if column[1].lower().startswith(PROFILED_TYPES)]
        aggregates = ["COUNT(*)"]
        for column_name, _, _ in profiled:
            q = quote(column_name)
            aggregates += [f"COUNT(DISTINCT {q})", f"MIN({q})", f"MAX({q})", f"COUNT({q})"]
        _, rows = self._execute(connection, f"SELECT {', '.join(aggregates)} FROM {target}")
        stats = rows[0]
        row_count = int(stats[0])

        entries: dict[str, dict[str, Any]] = {}
        for index, (column_name, _, _) in enumerate(profiled):
            distinct, low, high, non_null = stats[1 + index * 4: 5 + index * 4]
            entries[column_name] = {
                "distinct": int(distinct), "min": to_json_value(low), "max": to_json_value(high),
                "has_null": int(non_null) < row_count,
            }
        small = [column for column in profiled if entries[column[0]]["distinct"] <= MAX_DISTINCT_VALUES]
        if small:
            _, rows = self._execute(
                connection,
                "SELECT " + ", ".join(f"array_sort(collect_set({quote(c)}))" for c, _, _ in small) + f" FROM {target}",
            )
            for (column_name, _, _), values in zip(small, rows[0]):
                entry = entries[column_name]
                entry["values"] = [to_json_value(value) for value in values or []] + ([None] if entry["has_null"] else [])

        info = TableInfo(name=name, source=source, row_count=row_count)
        for column_name, data_type, comment in columns:
            entry: dict[str, Any] = {"name": column_name, "type": data_type.upper()}
            if comment:
                entry["comment"] = comment
            stats_entry = entries.get(column_name)
            if stats_entry:
                entry["distinct"] = stats_entry["distinct"]
                if "values" in stats_entry:
                    entry["values"] = stats_entry["values"]
                else:
                    entry["min"], entry["max"] = stats_entry["min"], stats_entry["max"]
            info.columns.append(entry)
        return info

    def schema_text(self, snapshot: DatabricksSnapshot | None = None) -> str:
        return describe_schema((snapshot if snapshot is not None else self.snapshot()).tables)

    def coverage_text(self, snapshot: DatabricksSnapshot | None = None) -> str:
        return describe_coverage((snapshot if snapshot is not None else self.snapshot()).tables)

    def knowledge_documents_for_prompt(self) -> dict[str, str | None]:
        connection = self._open()
        try:
            _, rows = self._execute(
                connection,
                f"""SELECT path, content, deleted
                FROM {self.qualified_knowledge_schema}.`ai_documents`""",
            )
            return {str(path): None if deleted else str(content) for path, content, deleted in rows}
        except Exception as error:
            logger.warning("Failed to load Databricks knowledge documents: %s", error)
            raise QueryError(
                "DatabricksのMarkdownナレッジを取得できません。knowledge.ai_documentsと読み取り権限を確認してください。"
            ) from error
        finally:
            connection.close()

    def status(self) -> dict[str, Any]:
        try:
            self.ensure_loaded()
        except QueryError:
            pass
        return {
            "source": self.label,
            "tables": [{"name": table.name, "source": table.source, "rows": table.row_count} for table in self.tables],
            "error": self.load_error,
        }

    def run_query(self, sql: str, snapshot: DatabricksSnapshot | None = None) -> dict[str, Any]:
        current = snapshot if snapshot is not None else self.snapshot()
        sql = validate_databricks_select(sql, {table.name for table in current.tables}, self.catalog, self.schema)
        from databricks.sql.exc import ServerOperationError

        connection = self._open()
        try:
            with connection.cursor() as cursor:
                cursor.execute(sql)
                columns = [description[0] for description in cursor.description or []]
                rows = cursor.fetchmany(MAX_RESULT_ROWS + 1)
        except ServerOperationError as error:
            raise QueryError(f"SQLの実行エラー: {error}") from error
        except Exception as error:
            logger.warning("Databricks query failed: %s", error)
            raise DataSourceError("Databricksでの集計に失敗しました。SQLウェアハウスの状態を確認してください。") from error
        finally:
            connection.close()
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
