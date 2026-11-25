import ast
import contextlib
import io
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import duckdb
from openpyxl import load_workbook


ROOT = Path(__file__).resolve().parents[2]
SIMPLE = ROOT / "databricks" / "simple"
WEEKLY_SAMPLE = ROOT / "data" / "local" / "ai_sample" / "TV" / "Weekly" / "tv-market-weekly-test-data.xlsx"


def notebook_config(name, selected=None):
    class Widgets:
        def dropdown(self, name, default, choices, label):
            self.value = default if selected is None else selected

        def get(self, name):
            return self.value

    text = (SIMPLE / name).read_text(encoding="utf-8")
    cell = text.split("# COMMAND ----------", 2)[1]
    context = {"dbutils": SimpleNamespace(widgets=Widgets())}
    with contextlib.redirect_stdout(io.StringIO()):
        exec(compile(cell, name, "exec"), context)
    return context


class WeeklyNotebookTests(unittest.TestCase):
    def test_selected_dataset_targets_separate_raw_and_view(self):
        monthly = notebook_config("01_load_raw.py")
        weekly = notebook_config("01_load_raw.py", "tv_weekly")
        view = notebook_config("02_build_ai_view.py", "tv_weekly")
        self.assertTrue(monthly["SOURCE_DIR"].endswith("/TV/Monthly"))
        self.assertTrue(monthly["RAW_TABLE"].endswith(".raw.tv_monthly"))
        self.assertTrue(weekly["SOURCE_DIR"].endswith("/TV/Weekly"))
        self.assertTrue(weekly["RAW_TABLE"].endswith(".raw.tv_weekly"))
        self.assertEqual(view["RAW_TABLE"], weekly["RAW_TABLE"])
        self.assertTrue(view["AI_VIEW"].endswith(".ai.tv_weekly"))

    def test_unrecognized_dataset_cannot_select_a_table(self):
        for notebook in ("01_load_raw.py", "02_build_ai_view.py"):
            with self.subTest(notebook=notebook), self.assertRaisesRegex(ValueError, "未対応"):
                notebook_config(notebook, "unknown")

    def test_weekly_requires_complete_integer_week_keys(self):
        path = SIMPLE / "01_load_raw.py"
        tree = ast.parse(path.read_text(encoding="utf-8"))
        helper = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "validate_weekly_columns")
        context = {"F": SimpleNamespace(expr=lambda expression: expression)}
        exec(compile(ast.Module(body=[helper], type_ignores=[]), str(path), "exec"), context)

        class Frame:
            def __init__(self, week, yearweek, columns=("WEEK", "YEARWEEK", "PRODUCTGROUP")):
                self.week, self.yearweek, self.columns = week, yearweek, columns

            def where(self, expression):
                db = duckdb.connect()
                try:
                    self.invalid = db.execute(
                        'SELECT COUNT(*) FROM (SELECT ? AS "WEEK", ? AS "YEARWEEK") WHERE '
                        + expression.replace("`", '"'),
                        [self.week, self.yearweek],
                    ).fetchone()[0]
                finally:
                    db.close()
                return self

            def limit(self, _):
                return self

            def count(self):
                return self.invalid

        validate = context["validate_weekly_columns"]
        validate(Frame(1.0, 202601.0), "Excel")
        with self.assertRaisesRegex(ValueError, "YEARWEEK"):
            validate(Frame(1, 202601, ("WEEK", "PRODUCTGROUP")), "Excel")
        for week, yearweek in ((None, 202601), (1, "bad"), (1.5, 202601), (1, 202601.5)):
            with self.subTest(week=week, yearweek=yearweek), self.assertRaisesRegex(ValueError, "整数"):
                validate(Frame(week, yearweek), "Excel")

    def test_weekly_keys_distinguish_weeks_but_not_measure_changes(self):
        path = SIMPLE / "01_load_raw.py"
        tree = ast.parse(path.read_text(encoding="utf-8"))
        assignment = next(
            node for node in tree.body
            if isinstance(node, ast.Assign)
            and any(isinstance(target, ast.Name) and target.id == "key_columns" for target in node.targets)
        )
        context = notebook_config(path.name, "tv_weekly")
        context["new"] = SimpleNamespace(columns=["YEARWEEK", "WEEK", "PRODUCTGROUP", "MODEL", "UNITS", "_source_file"])
        exec(compile(ast.Module(body=[assignment], type_ignores=[]), str(path), "exec"), context)
        keys = context["key_columns"]
        row = {"YEARWEEK": 202601, "WEEK": 1, "PRODUCTGROUP": "TV", "MODEL": "A", "UNITS": 1.25, "_source_file": "a"}
        next_week = {**row, "YEARWEEK": 202602, "WEEK": 2}
        changed_units = {**row, "UNITS": 2.5, "_source_file": "b"}
        key = lambda value: tuple(value[column] for column in keys)
        self.assertNotEqual(key(row), key(next_week))
        self.assertEqual(key(row), key(changed_units))

    def test_existing_view_keeps_metadata_on_replacement(self):
        path = SIMPLE / "02_build_ai_view.py"
        cell = next(
            part for part in path.read_text(encoding="utf-8").split("# COMMAND ----------")
            if part.strip().startswith("column_comments =")
        )
        for exists in (False, True):
            with self.subTest(exists=exists):
                spark = SimpleNamespace(catalog=SimpleNamespace(tableExists=lambda _: exists), sql=Mock())
                context = {
                    "spark": spark,
                    "COLUMNS": [("WEEK", "INT", "week")],
                    "AI_VIEW": "catalog.ai.tv_weekly",
                    "RAW_TABLE": "catalog.raw.tv_weekly",
                    "VIEW_COMMENT": "weekly",
                    "sql_name": lambda name: f"`{name}`",
                    "sql_text": lambda value: f"'{value}'",
                }
                with contextlib.redirect_stdout(io.StringIO()):
                    exec(compile(cell, str(path), "exec"), context)
                statement = spark.sql.call_args.args[0]
                self.assertTrue(statement.startswith("CREATE OR REPLACE VIEW" if exists else "CREATE VIEW"))
                self.assertEqual("COPY *" in statement, exists)


class WeeklySeedTests(unittest.TestCase):
    def setUp(self):
        self.db = duckdb.connect()
        self.addCleanup(self.db.close)
        self.db.execute("ATTACH ':memory:' AS dbw_gfkpoc_prod_jpe")
        self.db.execute("CREATE SCHEMA dbw_gfkpoc_prod_jpe.knowledge")
        self.db.execute("""
            CREATE TABLE dbw_gfkpoc_prod_jpe.knowledge.ai_view_columns (
                dataset_id VARCHAR, ordinal INTEGER, column_name VARCHAR, data_type VARCHAR,
                description VARCHAR, enabled BOOLEAN, updated_at TIMESTAMP, updated_by VARCHAR
            )
        """)
        sql = (SIMPLE / "00_seed_tv_weekly_columns.sql").read_text(encoding="utf-8")
        self.insert = sql.split(";", 1)[0].replace("current_timestamp()", "CURRENT_TIMESTAMP").replace("current_user()", "'test'")

    def test_seed_is_idempotent_and_preserves_existing_settings(self):
        self.db.execute("""
            INSERT INTO dbw_gfkpoc_prod_jpe.knowledge.ai_view_columns
            VALUES ('tv_monthly', 1, 'CUSTOM', 'STRING', '月次設定', true, CURRENT_TIMESTAMP, 'test')
        """)
        self.db.execute(self.insert)
        settings = self.db.execute("""
            SELECT column_name, data_type FROM dbw_gfkpoc_prod_jpe.knowledge.ai_view_columns
            WHERE dataset_id = 'tv_weekly' ORDER BY ordinal
        """).fetchall()
        self.assertEqual(len(settings), 43)
        self.assertIn(("UNITS", "DOUBLE"), settings)
        self.db.execute("""
            UPDATE dbw_gfkpoc_prod_jpe.knowledge.ai_view_columns
            SET description = '編集済み', enabled = false
            WHERE dataset_id = 'tv_weekly' AND column_name = 'WEEK'
        """)
        self.db.execute(self.insert)
        self.assertEqual(self.db.execute("""
            SELECT description, enabled FROM dbw_gfkpoc_prod_jpe.knowledge.ai_view_columns
            WHERE dataset_id = 'tv_weekly' AND column_name = 'WEEK'
        """).fetchone(), ("編集済み", False))
        self.assertEqual(self.db.execute("""
            SELECT dataset_id, count(*) FROM dbw_gfkpoc_prod_jpe.knowledge.ai_view_columns
            GROUP BY dataset_id ORDER BY dataset_id
        """).fetchall(), [("tv_monthly", 1), ("tv_weekly", 43)])

    def test_partial_weekly_settings_are_not_overwritten(self):
        self.db.execute("""
            INSERT INTO dbw_gfkpoc_prod_jpe.knowledge.ai_view_columns
            VALUES ('tv_weekly', 1, 'CUSTOM', 'STRING', '編集済み', true, CURRENT_TIMESTAMP, 'test')
        """)
        self.db.execute(self.insert)
        self.assertEqual(self.db.execute("""
            SELECT column_name, description FROM dbw_gfkpoc_prod_jpe.knowledge.ai_view_columns
        """).fetchall(), [("CUSTOM", "編集済み")])

    @unittest.skipUnless(WEEKLY_SAMPLE.exists(), "weekly sample data is not available")
    def test_seed_matches_sample_excel_columns(self):
        self.db.execute(self.insert)
        columns = [row[0] for row in self.db.execute("""
            SELECT column_name FROM dbw_gfkpoc_prod_jpe.knowledge.ai_view_columns
            WHERE dataset_id = 'tv_weekly' ORDER BY ordinal
        """).fetchall()]
        workbook = load_workbook(WEEKLY_SAMPLE, read_only=True, data_only=True)
        try:
            headers = next(workbook.worksheets[0].iter_rows(values_only=True))
            self.assertEqual(columns, list(headers))
        finally:
            workbook.close()


if __name__ == "__main__":
    unittest.main()
