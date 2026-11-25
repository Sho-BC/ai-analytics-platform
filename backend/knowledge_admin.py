import logging
import os
import re
from pathlib import Path
from typing import Any

from analytics import IDENTIFIER

logger = logging.getLogger(__name__)

DATA_TYPE_PATTERN = re.compile(r"^(STRING|INT|BIGINT|DOUBLE|BOOLEAN|DATE|TIMESTAMP|DECIMAL\(\d{1,2},\d{1,2}\))$")
DOCUMENT_PATH_PATTERN = re.compile(
    r"^(analysis_knowledge|data_knowledge/(?:TV|BAR))/[A-Za-z0-9][A-Za-z0-9_.-]{0,99}\.md$"
)
MAX_DOCUMENT_CHARS = 60000


class KnowledgeAdminError(Exception):
    pass


def _quote(name: str) -> str:
    if not IDENTIFIER.fullmatch(name):
        raise KnowledgeAdminError("Databricksのカタログ名・スキーマ名の設定が不正です。")
    return f"`{name}`"


class DatabricksKnowledgeAdmin:
    def __init__(
        self,
        server_hostname: str,
        http_path: str,
        catalog: str,
        schema: str,
        client_id: str,
        client_secret: str,
        job_id: str,
        connect: Any = None,
    ) -> None:
        self.server_hostname = server_hostname.removeprefix("https://").strip("/")
        self.http_path = http_path
        self.catalog = catalog
        self.schema = schema
        self.client_id = client_id
        self.client_secret = client_secret
        self.job_id = job_id
        self._connect = connect
        self._documents_table_ready = False

    @classmethod
    def from_env(cls) -> "DatabricksKnowledgeAdmin":
        return cls(
            server_hostname=os.getenv("DATABRICKS_SERVER_HOSTNAME", "").strip(),
            http_path=os.getenv("DATABRICKS_HTTP_PATH", "").strip(),
            catalog=os.getenv("DATABRICKS_CATALOG", "dbw_gfkpoc_prod_jpe").strip(),
            schema=os.getenv("DATABRICKS_KNOWLEDGE_SCHEMA", "knowledge").strip(),
            client_id=os.getenv("DATABRICKS_ADMIN_CLIENT_ID", "").strip(),
            client_secret=os.getenv("DATABRICKS_ADMIN_CLIENT_SECRET", "").strip(),
            job_id=os.getenv("DATABRICKS_KNOWLEDGE_JOB_ID", "").strip(),
        )

    @property
    def is_configured(self) -> bool:
        return bool(
            self.server_hostname and self.http_path and self.client_id and self.client_secret
        )

    @property
    def qualified_schema(self) -> str:
        return f"{_quote(self.catalog)}.{_quote(self.schema)}"

    def _open(self) -> Any:
        if not self.server_hostname or not self.http_path:
            raise KnowledgeAdminError("DATABRICKS_SERVER_HOSTNAMEとDATABRICKS_HTTP_PATHを設定してください。")
        if not self.client_id or not self.client_secret:
            raise KnowledgeAdminError(
                "管理用サービスプリンシパルのDATABRICKS_ADMIN_CLIENT_IDと"
                "DATABRICKS_ADMIN_CLIENT_SECRETを設定してください。"
            )
        if self._connect is None:
            from databricks import sql as databricks_sql

            connect = databricks_sql.connect
        else:
            connect = self._connect
        try:
            from databricks.sdk.core import Config, oauth_service_principal

            def credentials_provider() -> Any:
                config = Config(
                    host=f"https://{self.server_hostname}",
                    auth_type="oauth-m2m",
                    scopes=["sql"],
                    client_id=self.client_id,
                    client_secret=self.client_secret,
                )
                return oauth_service_principal(config)

            return connect(
                server_hostname=self.server_hostname,
                http_path=self.http_path,
                catalog=self.catalog,
                schema=self.schema,
                credentials_provider=credentials_provider,
                user_agent_entry="gsm-market-analysis-knowledge-admin",
            )
        except Exception as error:
            logger.warning("Databricks knowledge admin connection failed: %s", error)
            raise KnowledgeAdminError("管理用サービスプリンシパルでDatabricksに接続できませんでした。") from error

    def _execute(
        self, connection: Any, sql: str, parameters: dict[str, Any] | None = None
    ) -> tuple[list[str], list[tuple]]:
        with connection.cursor() as cursor:
            cursor.execute(sql, parameters)
            columns = [description[0] for description in cursor.description or []]
            return columns, [tuple(row) for row in cursor.fetchall()]

    def _documents_table(self, connection: Any) -> str:
        return f"{self.qualified_schema}.`ai_documents`"

    def _ensure_documents_table(self, connection: Any) -> None:
        if self._documents_table_ready:
            return
        self._execute(
            connection,
            f"""CREATE TABLE IF NOT EXISTS {self._documents_table(connection)} (
              path STRING NOT NULL,
              content STRING NOT NULL,
              deleted BOOLEAN NOT NULL,
              updated_at TIMESTAMP NOT NULL,
              updated_by STRING
            ) USING DELTA""",
        )
        self._documents_table_ready = True

    def list_columns(self) -> list[dict[str, Any]]:
        table = f"{self.qualified_schema}.`ai_view_columns`"
        connection = self._open()
        try:
            _, rows = self._execute(
                connection,
                f"""SELECT dataset_id, ordinal, column_name, data_type, description, enabled
                FROM {table}
                ORDER BY dataset_id, ordinal""",
            )
            return [
                {
                    "dataset_id": row[0],
                    "ordinal": int(row[1]),
                    "column_name": row[2],
                    "data_type": row[3],
                    "description": row[4] or "",
                    "enabled": bool(row[5]),
                }
                for row in rows
            ]
        except Exception as error:
            logger.warning("Failed to load Databricks knowledge columns: %s", error)
            if isinstance(error, KnowledgeAdminError):
                raise
            raise KnowledgeAdminError(
                "列設定を読み込めません。knowledge.ai_view_columnsの作成と管理権限を確認してください。"
            ) from error
        finally:
            connection.close()

    def save_columns(self, dataset_id: str, columns: list[dict[str, Any]]) -> None:
        if not IDENTIFIER.fullmatch(dataset_id):
            raise KnowledgeAdminError("データセットIDが不正です。")
        if not columns:
            raise KnowledgeAdminError("列設定が空のため保存できません。")
        names: set[str] = set()
        ordinals: set[int] = set()
        for column in columns:
            name, ordinal = column["column_name"], column["ordinal"]
            if not IDENTIFIER.fullmatch(name) or name in names:
                raise KnowledgeAdminError("列名が不正、または重複しています。")
            if ordinal in ordinals:
                raise KnowledgeAdminError("表示順は重複できません。")
            if not DATA_TYPE_PATTERN.fullmatch(column["data_type"]):
                raise KnowledgeAdminError(f"{name}のデータ型は使用できません。")
            names.add(name)
            ordinals.add(ordinal)

        current = [row for row in self.list_columns() if row["dataset_id"] == dataset_id]
        if not current or {row["column_name"] for row in current} != names:
            raise KnowledgeAdminError("列構成がDatabricksと一致しません。画面を再読み込みしてください。")

        values: list[str] = []
        parameters: dict[str, Any] = {}
        for index, column in enumerate(columns):
            placeholders = []
            for key in ("dataset_id", "ordinal", "column_name", "data_type", "description", "enabled"):
                parameter = f"{key}_{index}"
                placeholders.append(f":{parameter}")
                parameters[parameter] = dataset_id if key == "dataset_id" else column[key]
            values.append("(" + ", ".join(placeholders) + ")")
        table = f"{self.qualified_schema}.`ai_view_columns`"
        sql = f"""MERGE INTO {table} AS target
        USING (SELECT * FROM VALUES {", ".join(values)}
          AS source(dataset_id, ordinal, column_name, data_type, description, enabled)) AS source
        ON target.dataset_id = source.dataset_id AND target.column_name = source.column_name
        WHEN MATCHED THEN UPDATE SET
          target.ordinal = source.ordinal,
          target.data_type = source.data_type,
          target.description = source.description,
          target.enabled = source.enabled,
          target.updated_at = current_timestamp(),
          target.updated_by = current_user()"""
        connection = self._open()
        try:
            self._execute(connection, sql, parameters)
        except Exception as error:
            logger.warning("Failed to save Databricks knowledge columns: %s", error)
            raise KnowledgeAdminError("列設定を保存できませんでした。Databricksの権限を確認してください。") from error
        finally:
            connection.close()

    @staticmethod
    def validate_document_path(path: str) -> str:
        if not DOCUMENT_PATH_PATTERN.fullmatch(path):
            raise KnowledgeAdminError(
                "ナレッジのパスは analysis_knowledge または data_knowledge/TV・BAR 配下のMarkdownにしてください。"
            )
        return path

    def list_documents(self) -> dict[str, str]:
        connection = self._open()
        try:
            self._ensure_documents_table(connection)
            _, rows = self._execute(
                connection,
                f"SELECT path, content FROM {self._documents_table(connection)} WHERE NOT deleted ORDER BY path",
            )
            return {str(path): str(content) for path, content in rows}
        except Exception as error:
            logger.warning("Failed to load Databricks knowledge documents: %s", error)
            if isinstance(error, KnowledgeAdminError):
                raise
            raise KnowledgeAdminError("Markdownナレッジを読み込めませんでした。") from error
        finally:
            connection.close()

    def documents_for_prompt(self) -> dict[str, str | None]:
        connection = self._open()
        try:
            self._ensure_documents_table(connection)
            _, rows = self._execute(
                connection,
                f"SELECT path, content, deleted FROM {self._documents_table(connection)}",
            )
            return {str(path): None if deleted else str(content) for path, content, deleted in rows}
        except Exception as error:
            logger.warning("Failed to load Databricks knowledge documents for chat: %s", error)
            if isinstance(error, KnowledgeAdminError):
                raise
            raise KnowledgeAdminError("Markdownナレッジを読み込めませんでした。") from error
        finally:
            connection.close()

    def save_document(self, path: str, content: str) -> None:
        self.validate_document_path(path)
        if len(content) > MAX_DOCUMENT_CHARS:
            raise KnowledgeAdminError(f"ナレッジは1ファイル{MAX_DOCUMENT_CHARS:,}文字以内にしてください。")
        connection = self._open()
        try:
            self._ensure_documents_table(connection)
            self._execute(
                connection,
                f"""MERGE INTO {self._documents_table(connection)} AS target
                USING (SELECT :path AS path, :content AS content) AS source
                ON target.path = source.path
                WHEN MATCHED THEN UPDATE SET
                  target.content = source.content,
                  target.deleted = false,
                  target.updated_at = current_timestamp(),
                  target.updated_by = current_user()
                WHEN NOT MATCHED THEN INSERT (path, content, deleted, updated_at, updated_by)
                  VALUES (source.path, source.content, false, current_timestamp(), current_user())""",
                {"path": path, "content": content},
            )
        except Exception as error:
            logger.warning("Failed to save Databricks knowledge document: %s", error)
            raise KnowledgeAdminError("Markdownナレッジを保存できませんでした。Databricksの権限を確認してください。") from error
        finally:
            connection.close()

    def delete_document(self, path: str) -> None:
        self.validate_document_path(path)
        connection = self._open()
        try:
            self._ensure_documents_table(connection)
            self._execute(
                connection,
                f"""MERGE INTO {self._documents_table(connection)} AS target
                USING (SELECT :path AS path) AS source
                ON target.path = source.path
                WHEN MATCHED THEN UPDATE SET
                  target.deleted = true,
                  target.updated_at = current_timestamp(),
                  target.updated_by = current_user()
                WHEN NOT MATCHED THEN INSERT (path, content, deleted, updated_at, updated_by)
                  VALUES (source.path, '', true, current_timestamp(), current_user())""",
                {"path": path},
            )
        except Exception as error:
            logger.warning("Failed to delete Databricks knowledge document: %s", error)
            raise KnowledgeAdminError("Markdownナレッジを削除できませんでした。") from error
        finally:
            connection.close()

    def import_local_documents(self, directory: Path) -> int:
        documents = [
            (path.relative_to(directory).as_posix(), path.read_text(encoding="utf-8"))
            for path in sorted(directory.rglob("*.md"))
            if path.is_file()
        ]
        if not documents:
            raise KnowledgeAdminError("取り込めるMarkdownファイルがknowledgeフォルダにありません。")
        for path, content in documents:
            self.save_document(path, content)
        return len(documents)

    def run_job(self, dataset_id: str = "tv_monthly") -> int:
        if dataset_id not in ("tv_monthly", "tv_weekly"):
            raise KnowledgeAdminError("反映できるデータセットはtv_monthlyまたはtv_weeklyです。")
        if not self.job_id.isdigit() or int(self.job_id) <= 0:
            raise KnowledgeAdminError("DATABRICKS_KNOWLEDGE_JOB_IDに反映用Databricks JobのIDを設定してください。")
        if not self.server_hostname or not self.client_id or not self.client_secret:
            raise KnowledgeAdminError("Job実行には管理用サービスプリンシパルのOAuth設定が必要です。")
        try:
            from databricks.sdk import WorkspaceClient

            workspace = WorkspaceClient(
                host=f"https://{self.server_hostname}",
                client_id=self.client_id,
                client_secret=self.client_secret,
                auth_type="oauth-m2m",
                scopes=["jobs"],
            )
            response = workspace.jobs.run_now(job_id=int(self.job_id), job_parameters={"dataset_id": dataset_id})
            return int(response.response.run_id)
        except Exception as error:
            logger.warning("Failed to start Databricks knowledge job: %s", error)
            raise KnowledgeAdminError("Databricks Jobを開始できませんでした。Job設定と実行権限を確認してください。") from error
