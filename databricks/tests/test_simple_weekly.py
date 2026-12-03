import ast
import codecs
import contextlib
import io
import re
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import duckdb
from openpyxl import load_workbook


ROOT = Path(__file__).resolve().parents[2]
SIMPLE = ROOT / "databricks" / "simple"
WEEKLY_SAMPLE = ROOT / "data" / "local" / "ai_sample" / "TV" / "Weekly" / "tv-market-weekly-test-data.xlsx"


def notebook_config(name, selected=None, catalog=None):
    class Widgets:
        def __init__(self):
            self.values = {}

        def dropdown(self, name, default, choices, label):
            override = catalog if name == "catalog" else selected
            self.values[name] = default if override is None else override

        def get(self, name):
            return self.values[name]

    text = (SIMPLE / name).read_text(encoding="utf-8")
    cell = text.split("# COMMAND ----------", 2)[1]
    context = {"dbutils": SimpleNamespace(widgets=Widgets())}
    with contextlib.redirect_stdout(io.StringIO()):
        exec(compile(cell, name, "exec"), context)
    return context


class WeeklyNotebookTests(unittest.TestCase):
    def test_view_catalog_routes_all_sources_and_target_together(self):
        for catalog in ("dbw_gfkpoc_prod_jpe", "dbw_gfkpoc_dev"):
            for dataset in ("tv_monthly", "tv_weekly"):
                with self.subTest(catalog=catalog, dataset=dataset):
                    config = notebook_config("02_build_ai_view.py", dataset, catalog=catalog)
                    self.assertEqual(config["RAW_TABLE"], f"{catalog}.raw.{dataset}")
                    self.assertEqual(config["AI_VIEW"], f"{catalog}.ai.{dataset}")
                    self.assertEqual(config["COLUMN_SETTINGS"], f"{catalog}.knowledge.ai_view_columns")
                    self.assertEqual(config["PRICE_TIER_MASTER"], f"{catalog}.master.price_tier_threshold")
                    self.assertEqual(config["SALES_COMPANY_MASTER"], f"{catalog}.master.location_sales_company")
        default = notebook_config("02_build_ai_view.py")
        self.assertEqual(default["AI_VIEW"], "dbw_gfkpoc_prod_jpe.ai.tv_monthly")

    def test_view_rejects_unconfigured_catalogs(self):
        for catalog in ("", "unknown", "dbw_gfkpoc_dev.raw", "dbw_gfkpoc_dev;DROP TABLE x"):
            with self.subTest(catalog=catalog), self.assertRaisesRegex(ValueError, "未対応のカタログ"):
                notebook_config("02_build_ai_view.py", catalog=catalog)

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
                    "PRICE_TIER_MASTER": "catalog.master.price_tier_threshold",
                    "SALES_COMPANY_MASTER": "catalog.master.location_sales_company",
                    "VIEW_COMMENT": "weekly",
                    "sql_name": lambda name: f"`{name}`",
                    "sql_text": lambda value: f"'{value}'",
                }
                with contextlib.redirect_stdout(io.StringIO()):
                    exec(compile(cell, str(path), "exec"), context)
                statement = spark.sql.call_args.args[0]
                self.assertTrue(statement.startswith("CREATE OR REPLACE VIEW" if exists else "CREATE VIEW"))
                self.assertEqual("COPY *" in statement, exists)
                self.assertIn("`IS_BF` COMMENT", statement)
                self.assertIn("`IS_SP` COMMENT", statement)
                self.assertIn("LEFT JOIN catalog.master.price_tier_threshold", statement)
                self.assertIn("`FSMC` COMMENT", statement)
                self.assertIn("LEFT JOIN catalog.master.location_sales_company", statement)
                self.assertIn("THEN s.ASP_IN_USD ELSE s.ASP_IN_LC", statement)
                self.assertIn("AS `IS_BF`", statement)
                self.assertIn("AS `IS_SP`", statement)
                self.assertIn("'<Others>'", statement)
                self.assertIn("'Suppressed'", statement)

    def test_master_columns_join_bf_sp_flags_and_sales_company(self):
        path = SIMPLE / "02_build_ai_view.py"
        cell = next(
            part for part in path.read_text(encoding="utf-8").split("# COMMAND ----------")
            if part.strip().startswith("column_comments =")
        )
        spark = SimpleNamespace(catalog=SimpleNamespace(tableExists=lambda _: False), sql=Mock())
        context = {
            "spark": spark,
            "COLUMNS": [("MODEL", "STRING", "model")],
            "AI_VIEW": "catalog.ai.tv_monthly",
            "RAW_TABLE": "catalog.raw.tv_monthly",
            "PRICE_TIER_MASTER": "catalog.master.price_tier_threshold",
            "SALES_COMPANY_MASTER": "catalog.master.location_sales_company",
            "VIEW_COMMENT": "monthly",
            "sql_name": lambda name: f"`{name}`",
            "sql_text": lambda value: "'" + value.replace("'", "''") + "'",
        }
        with contextlib.redirect_stdout(io.StringIO()):
            exec(compile(cell, str(path), "exec"), context)

        statement = spark.sql.call_args.args[0]
        query = statement.split("\nAS ", 1)[1]
        query = query.replace("`", '"')
        query = query.replace("catalog.raw.tv_monthly", "raw")
        query = query.replace("catalog.master.price_tier_threshold", "price_tier_threshold")
        query = query.replace("catalog.master.location_sales_company", "location_sales_company")
        db = duckdb.connect()
        self.addCleanup(db.close)
        db.execute("""
            CREATE TABLE raw (
                AREA VARCHAR, LOCATION VARCHAR, CURRENCY VARCHAR, MODEL VARCHAR,
                ASP_IN_LC DOUBLE, ASP_IN_USD DOUBLE
            )
        """)
        db.execute("""
            CREATE TABLE price_tier_threshold (
                LOCATION VARCHAR, BF_CURRENCY VARCHAR, BF_MIN DOUBLE,
                SP_CURRENCY VARCHAR, SP_MIN DOUBLE
            )
        """)
        db.execute("CREATE TABLE location_sales_company (AREA VARCHAR, LOCATION VARCHAR, FSMC VARCHAR)")
        db.executemany(
            "INSERT INTO raw VALUES (?, ?, ?, ?, ?, ?)",
            [
                ("Oceania", "Australia", "AUD", "At BF", 1500, 1000),
                ("Oceania", "Australia", "AUD", "At SP", 3000, 2000),
                ("Oceania", "Australia", "AUD", "<Others>", 5000, 4000),
                ("Asia", "Australia", "AUD", "Area mismatch", 1000, 700),
                ("Other", "Unknown", "XXX", "No master", 5000, 4000),
            ],
        )
        db.execute("""
            INSERT INTO price_tier_threshold
            VALUES ('Australia', 'AUD', 1500, 'AUD', 3000)
        """)
        db.execute("INSERT INTO location_sales_company VALUES ('Oceania', 'Australia', 'ANZ')")
        results = db.execute(
            f"SELECT MODEL, FSMC, IS_BF, IS_SP FROM ({query}) ORDER BY MODEL"
        ).fetchall()
        self.assertEqual(results, [
            ("<Others>", "ANZ", False, False),
            ("Area mismatch", None, False, False),
            ("At BF", "ANZ", True, False),
            ("At SP", "ANZ", True, True),
            ("No master", None, False, False),
        ])


class CsvReplacementNotebookTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.path = SIMPLE / "01_prepare_csv_replacement.py"
        cls.source = cls.path.read_text(encoding="utf-8")
        tree = ast.parse(cls.source)
        helper_names = {
            "detect_encoding", "sql_name", "sql_text", "value_expression",
            "raw_cast_error", "configured_cast_error", "stage_query", "target_type",
        }
        helpers = [
            node for node in tree.body
            if isinstance(node, ast.FunctionDef) and node.name in helper_names
        ]
        cls.helpers = {
            "codecs": codecs, "re": re,
            "MEASURE_PREFIXES": ("UNITS", "VALUE_IN_", "RATE_IN_", "ASP_IN_"),
            "STRING_COLUMNS": {"DISPLAY_SIZE"},
        }
        exec(compile(ast.Module(body=helpers, type_ignores=[]), str(cls.path), "exec"), cls.helpers)

    def setUp(self):
        self.db = duckdb.connect()
        self.addCleanup(self.db.close)

    def evaluate(self, expression, value):
        statement = f'SELECT {expression.replace("`", chr(34))} FROM (SELECT ? AS "value")'
        return self.db.execute(statement, [value]).fetchone()[0]

    def test_selects_dataset_and_rejects_csv_from_wrong_folder(self):
        cell = self.source.split("# COMMAND ----------")[2]
        for dataset, folder in (("tv_monthly", "Monthly"), ("tv_weekly", "Weekly")):
            path = f"/Volumes/dbw_gfkpoc_prod_jpe/raw/landing/TV/{folder}/data.csv"
            values = {"dataset_id": dataset, "csv_path": path, "encoding": "auto"}
            context = {"dbutils": SimpleNamespace(widgets=SimpleNamespace(get=values.get))}
            with contextlib.redirect_stdout(io.StringIO()):
                exec(compile(cell, str(self.path), "exec"), context)
            self.assertTrue(context["RAW_TABLE"].endswith(dataset))
            self.assertTrue(context["READY_TABLE"].startswith(f"dbw_gfkpoc_prod_jpe.raw.csv_ready_{dataset}_"))

        values = {"dataset_id": "tv_weekly", "csv_path": path.replace("Weekly", "Monthly"), "encoding": "auto"}
        context = {"dbutils": SimpleNamespace(widgets=SimpleNamespace(get=values.get))}
        with self.assertRaisesRegex(ValueError, "直下"):
            exec(compile(cell, str(self.path), "exec"), context)

    def test_encoding_detection_rejects_ambiguous_or_invalid_data(self):
        detect = self.helpers["detect_encoding"]
        japanese = "\u65e5\u672c"
        self.assertEqual(detect(io.BytesIO(b"AREA,MODEL\nAsia,ABC\n"), "auto", 2), "UTF-8")
        self.assertEqual(detect(io.BytesIO(b"\xef\xbb\xbf" + japanese.encode()), "auto", 2), "UTF-8")
        self.assertEqual(detect(io.BytesIO(japanese.encode("cp932")), "auto", 2), "CP932")
        with self.assertRaisesRegex(ValueError, "両方"):
            detect(io.BytesIO(japanese.encode()), "auto", 2)
        with self.assertRaisesRegex(ValueError, "読み取れません"):
            detect(io.BytesIO(b"\x81"), "auto", 1)
        with self.assertRaisesRegex(ValueError, "読み取れません"):
            detect(io.BytesIO(japanese.encode("cp932")), "UTF-8", 2)
        self.assertEqual(detect(io.BytesIO(japanese.encode()), "UTF-8", 2), "UTF-8")

    def test_cast_checks_reject_lossy_and_nonfinite_values(self):
        raw_error = self.helpers["raw_cast_error"]
        view_error = self.helpers["configured_cast_error"]
        self.assertFalse(self.evaluate(raw_error("value", "INT"), "2026.0"))
        self.assertTrue(self.evaluate(raw_error("value", "INT"), "1.5"))
        self.assertTrue(self.evaluate(raw_error("value", "BIGINT"), "9223372036854775808"))
        self.assertFalse(self.evaluate(raw_error("value", "DECIMAL(5,2)"), "1.2300"))
        self.assertTrue(self.evaluate(raw_error("value", "DECIMAL(5,2)"), "1.234"))
        for value in ("NaN", "Infinity", "1e400"):
            self.assertTrue(self.evaluate(raw_error("value", "DOUBLE"), value))
        self.assertTrue(self.evaluate(raw_error("value", "FLOAT"), "1.1"))
        self.assertTrue(self.evaluate(view_error("value", "DOUBLE", "INT"), "1.5"))
        self.assertTrue(self.evaluate(view_error("value", "STRING", "INT"), "1.0"))
        self.assertTrue(self.evaluate(view_error("value", "DOUBLE", "DECIMAL(5,2)"), "1.234"))
        self.assertFalse(self.evaluate(view_error("value", "DOUBLE", "DECIMAL(5,2)"), "1.2300"))

    def test_target_types_accept_real_measures_and_display_size_labels(self):
        target = self.helpers["target_type"]
        raw_error = self.helpers["raw_cast_error"]
        self.assertEqual(target("ASP_IN_USD", "DECIMAL(19,15)"), "DOUBLE")
        self.assertEqual(target("UNITS", "DECIMAL(36,16)"), "DOUBLE")
        self.assertEqual(target("DISPLAY_SIZE", "DECIMAL(21,1)"), "STRING")
        self.assertEqual(target("YEAR", "INT"), "INT")
        self.assertTrue(self.evaluate(raw_error("value", "DECIMAL(19,15)"), "1234567.5"))
        for value in ("1234567.5", "3.3E-9", "0.12345678901234567890123"):
            self.assertFalse(self.evaluate(raw_error("value", target("ASP_IN_USD", "DECIMAL(19,15)")), value))
        self.assertIsNone(raw_error("DISPLAY_SIZE", target("DISPLAY_SIZE", "DECIMAL(21,1)")))

    def test_stage_preserves_strings_deduplicates_and_leaves_raw_untouched(self):
        self.db.execute('CREATE TABLE input_csv ("YEAR" VARCHAR, "MODEL" VARCHAR, "UNITS" VARCHAR)')
        self.db.executemany(
            "INSERT INTO input_csv VALUES (?, ?, ?)",
            [("2026.0", "00123", "1.25"), ("2026.0", "00123", "1.25"), ("2026", "", "2")],
        )
        self.db.execute("CREATE TABLE live_raw (marker VARCHAR)")
        self.db.execute("INSERT INTO live_raw VALUES ('original')")
        fields = [
            ("YEAR", "INT"), ("MODEL", "STRING"), ("UNITS", "DOUBLE"),
            ("_source_file", "STRING"), ("_loaded_at", "TIMESTAMP"),
        ]
        sql = self.helpers["stage_query"]("ready_csv", "input_csv", fields, "/Volumes/input.csv")
        sql = sql.replace("`", '"').replace("current_timestamp()", "CURRENT_TIMESTAMP")
        self.db.execute(sql)
        self.assertEqual(
            self.db.execute('SELECT "YEAR", "MODEL", "UNITS" FROM ready_csv ORDER BY "UNITS"').fetchall(),
            [(2026, "00123", 1.25), (2026, "00123", 1.25), (2026, "n.a.", 2.0)],
        )
        self.assertEqual(self.db.execute("SELECT marker FROM live_raw").fetchall(), [("original",)])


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
