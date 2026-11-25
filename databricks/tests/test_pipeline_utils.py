import csv
import sys
import tempfile
import unittest
from pathlib import Path

from openpyxl import Workbook

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pipelines"))

from pipeline_utils import (  # noqa: E402
    build_cast_check_sql,
    build_view_sql,
    diff_snapshots,
    excel_to_csv,
    find_source_file,
    format_cell,
    missing_months,
    normalize_type,
    validate_mapping,
)

SAMPLE = Path(__file__).resolve().parents[2] / "data/local/ai_sample/TV/Monthly/tv-market-monthly-test-data.xlsx"


class ExcelToCsvTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.root = Path(self.directory.name)

    def tearDown(self):
        self.directory.cleanup()

    def write_workbook(self, rows, name="source.xlsx"):
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = "data"
        for row in rows:
            sheet.append(row)
        path = self.root / name
        workbook.save(path)
        return path

    def test_keeps_values_as_text_and_skips_blank_rows(self):
        path = self.write_workbook([
            ["YEARMONTH", "MODEL", "UNITS", "NOTE"],
            [202501, "A,1", 3780.0, 'say "hi"\nnext'],
            [None, None, None, None],
            [202502, None, 1.25, None],
        ])
        extract = excel_to_csv(str(path), str(self.root / "out.csv"))

        with open(self.root / "out.csv", encoding="utf-8", newline="") as file:
            rows = list(csv.reader(file))
        self.assertEqual(extract.row_count, 2)
        self.assertEqual(rows[1], ["202501", "A,1", "3780", 'say "hi"\nnext'])
        self.assertEqual(rows[2], ["202502", "", "1.25", ""])
        self.assertEqual(extract.column_types["MODEL"], "text")
        self.assertEqual(extract.column_types["UNITS"], "number")

    def test_rejects_invalid_or_duplicate_headers(self):
        for header in (["A", "a"], ["A", None, "B"], ["A B"], ["_load_id"]):
            with self.subTest(header=header):
                path = self.write_workbook([header, [1] * len(header)], name="bad.xlsx")
                with self.assertRaises(ValueError):
                    excel_to_csv(str(path), str(self.root / "out.csv"))

    def test_rejects_values_outside_header(self):
        path = self.write_workbook([["A"], [1, "stray"]])
        with self.assertRaisesRegex(ValueError, "ヘッダーのない列"):
            excel_to_csv(str(path), str(self.root / "out.csv"))

    def test_picks_single_file_in_source_folder(self):
        (self.root / "archive").mkdir()
        (self.root / "archive" / "old.xlsx").write_bytes(b"")
        (self.root / "tv.xlsx").write_bytes(b"")
        (self.root / "~$tv.xlsx").write_bytes(b"")
        self.assertEqual(Path(find_source_file(str(self.root))).name, "tv.xlsx")

        (self.root / "tv2.xlsx").write_bytes(b"")
        with self.assertRaisesRegex(ValueError, "1つだけ"):
            find_source_file(str(self.root))

    @unittest.skipUnless(SAMPLE.exists(), "sample data is not available")
    def test_reads_tv_monthly_sample(self):
        extract = excel_to_csv(str(SAMPLE), str(self.root / "tv.csv"))
        self.assertEqual(extract.row_count, 49_296)
        self.assertIn("YEARMONTH", extract.columns)
        with open(self.root / "tv.csv", encoding="utf-8", newline="") as file:
            reader = csv.DictReader(file)
            for row in reader:
                int(row["YEARMONTH"])
                if row["UNITS"]:
                    float(row["UNITS"])


class SnapshotDiffTest(unittest.TestCase):
    def test_reports_column_type_row_and_period_changes(self):
        previous = {
            "columns": ["A", "B", "C"],
            "column_types": {"A": "number", "B": "text"},
            "row_count": 10,
            "period_min": "202501",
            "period_max": "202512",
            "missing_periods": [],
        }
        current = {
            "columns": ["B", "A", "D"],
            "column_types": {"A": "number|text", "B": "text"},
            "row_count": 12,
            "period_min": "202501",
            "period_max": "202601",
            "missing_periods": ["202507"],
        }
        changes = {(item["change_type"], item["column_name"]) for item in diff_snapshots(previous, current)}
        self.assertEqual(changes, {
            ("column_added", "D"),
            ("column_removed", "C"),
            ("column_order_changed", None),
            ("column_type_changed", "A"),
            ("row_count_changed", None),
            ("period_end_changed", None),
            ("missing_periods_changed", None),
        })

    def test_no_changes_for_identical_snapshot(self):
        snapshot = {"columns": ["A"], "column_types": {"A": "text"}, "row_count": 1}
        self.assertEqual(diff_snapshots(snapshot, dict(snapshot)), [])

    def test_missing_months_crosses_year(self):
        self.assertEqual(missing_months([202511, 202602, None]), ["202512", "202601"])


class ViewGenerationTest(unittest.TestCase):
    MAPPING = [
        {"ordinal": 2, "source_column": "UNITS", "target_column": "units", "data_type": "double",
         "description": "販売台数"},
        {"ordinal": 1, "source_column": "MODEL", "target_column": "model", "data_type": "STRING",
         "description": "It's a model"},
    ]

    def test_validates_mapping_against_raw_columns(self):
        mapping = self.MAPPING + [
            {"ordinal": 3, "source_column": "MISSING", "target_column": "Units", "data_type": "MONEY"},
        ]
        errors = validate_mapping(mapping, ["MODEL", "UNITS"])
        self.assertEqual(len(errors), 3)
        self.assertEqual(validate_mapping([], ["A"]), ["公開済みのカラム設定がありません。"])
        self.assertEqual(normalize_type("decimal(18, 2)"), "DECIMAL(18,2)")
        self.assertIsNone(normalize_type("DECIMAL(40,2)"))

    def test_builds_ordered_view_with_safe_casts_and_comments(self):
        sql = build_view_sql("`c`.`ai`.`v`", "`c`.`raw`.`t`", self.MAPPING, "TV")
        self.assertLess(sql.index("`model` COMMENT 'It\\'s a model'"), sql.index("`units`"))
        self.assertIn("TRY_CAST(NULLIF(TRIM(`UNITS`), '') AS DOUBLE)", sql)
        self.assertIn("COMMENT 'TV'", sql)
        check = build_cast_check_sql("`c`.`raw`.`t`", self.MAPPING)
        self.assertIn("AS `units`", check)
        self.assertNotIn("`model`", check)

    def test_format_cell_keeps_precision(self):
        self.assertEqual(format_cell(213875405.19753718), "213875405.19753718")
        self.assertEqual(format_cell(True), "true")
        self.assertIsNone(format_cell(float("nan")))


if __name__ == "__main__":
    unittest.main()
