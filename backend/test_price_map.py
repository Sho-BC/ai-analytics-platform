import tempfile
import unittest
from pathlib import Path

from fastapi import HTTPException
from openpyxl import Workbook

import analytics
import main
from price_map import COMPARE_COLUMNS, REQUIRED_COLUMNS, parse_price_band, prepare_price_map


def result(rows: list[list]) -> dict:
    return {"columns": list(REQUIRED_COLUMNS), "rows": rows, "row_count": len(rows),
            "truncated": False, "sql": "SELECT example"}


def band(label: str) -> list:
    return ["band", "USA", "USD", label, None, None, None, None, None]


def model(brand: str, name: str, panel: str, units: int | None, value: int | None) -> list:
    return ["model", "USA", "USD", None, brand, name, panel, units, value]


class PriceMapTests(unittest.TestCase):
    def test_interprets_boundaries_and_aggregates_before_classification(self) -> None:
        rows = [
            band("A. 100 +"), band("B. 50 < 100"), band("C. 0 < 50"),
            ["market", "USA", "USD", None, None, None, None, 200, 20000],
            model("A", "M1", "LCD", 5, 400),
            model("A", "M1", "OLED", 5, 600),
            model("B", "M2", "LCD", 0, 0),
        ]
        prepared, bands, warnings = prepare_price_map(result(rows))
        self.assertEqual(bands, ["A. 100 +", "B. 50 < 100", "C. 0 < 50"])
        self.assertEqual(prepared["rows"][0], ["A. 100 +", "A", "M1", "LCD / OLED", 100, 10, 5, 5])
        self.assertEqual(prepared["rows"][1], [None, "B", "M2", "LCD", None, 0, 0, 0])
        self.assertTrue(any("価格帯不明" in warning for warning in warnings))
        self.assertEqual(parse_price_band("B. 50 < 100"), (50, 100))
        self.assertIsNone(parse_price_band("B. 100 < 50"))
        self.assertIsNone(parse_price_band("B. 50 + 100"))

    def test_unmatched_and_overlapping_bands_are_not_guessed(self) -> None:
        rows = [band("A. 100 +"), band("B. 50 < 200"), band("不明な区分"),
                ["market", "USA", "USD", None, None, None, None, 10, 1500],
                model("A", "M1", "LCD", 10, 1500),
                model("B", "M2", "LCD", 0, None)]
        prepared, _, warnings = prepare_price_map(result(rows))
        self.assertTrue(all(row[0] is None for row in prepared["rows"]))
        self.assertTrue(any("解釈できない" in warning for warning in warnings))
        self.assertTrue(any("2件" in warning for warning in warnings))

    def test_zero_market_total_keeps_null_shares(self) -> None:
        rows = [band("A. 0 +"),
                ["market", "USA", "USD", None, None, None, None, 0, 0],
                model("A", "M1", "LCD", 0, 0)]
        prepared, _, warnings = prepare_price_map(result(rows))
        self.assertEqual(prepared["rows"][0][4:], [None, 0, None, None])
        self.assertTrue(any("シェアを算出できません" in warning for warning in warnings))

    def test_incomplete_panel_values_do_not_produce_partial_asp(self) -> None:
        rows = [band("A. 0 +"),
                ["market", "USA", "USD", None, None, None, None, 10, None],
                model("A", "M1", "LCD", 5, 500),
                model("A", "M1", "OLED", 5, None)]
        prepared, _, warnings = prepare_price_map(result(rows))
        self.assertEqual(prepared["rows"][0], [None, "A", "M1", "LCD / OLED", None, 10, 100, None])
        self.assertTrue(any("価格帯不明" in warning for warning in warnings))

    def test_rejects_mixed_countries_duplicate_totals_and_models(self) -> None:
        total = ["market", "USA", "USD", None, None, None, None, 20, 2000]
        item = model("A", "M1", "LCD", 10, 1000)
        for rows in (
            [total, [*item[:1], "Japan", "JPY", *item[3:]]],
            [total, total, item],
            [total, item, item],
            [total, model("A", "M1", "LCD", 10, float("nan"))],
        ):
            with self.subTest(rows=rows), self.assertRaises(HTTPException):
                prepare_price_map(result(rows))

    def test_grid_limit_allows_30000_cells_and_rejects_more(self) -> None:
        rows = [band("A. 0 +"), ["market", "USA", "USD", None, None, None, None, 500, 500]]
        rows.extend(model("A", f"M{i}", "LCD", 1, 1) for i in range(46))
        rows.extend(model(f"B{i}", "M", "LCD", 1, 1) for i in range(105))
        self.assertEqual(len(prepare_price_map(result(rows))[0]["rows"]), 151)
        rows.append(model("A", "M46", "LCD", 1, 1))
        with self.assertRaises(HTTPException) as error:
            prepare_price_map(result(rows))
        self.assertEqual(error.exception.status_code, 422)

    def test_knowledge_sql_uses_all_brands_for_market_denominator(self) -> None:
        knowledge = (main.KNOWLEDGE_DIR / "analysis_knowledge" / "price_map.md").read_text(encoding="utf-8")
        sql = knowledge.split("-- 例: 米国の月次PriceMap。期間と表示ブランドは説明用。", 1)[1].split("```", 1)[0].strip()
        with tempfile.TemporaryDirectory() as directory:
            workbook = Workbook()
            sheet = workbook.active
            assert sheet is not None
            sheet.append(["LOCATION", "CURRENCY", "BRAND_MAIN", "MODEL", "PANEL_TYPE",
                          "UNITS", "VALUE_IN_LC", "YEARMONTH", "PRICE_RANGE_IN_LC"])
            for row in [
                ("USA", "USD", "A", "M1", "LCD", 5, 500, 202502, "A. 100 +"),
                ("USA", "USD", "A", "M1", "OLED", 5, 500, 202502, "A. 100 +"),
                ("USA", "USD", "A", "M2", "LCD", 2, 100, 202502, "B. 10 < 100"),
                ("USA", "USD", "C", "M3", "LCD", 90, 9000, 202502, "A. 100 +"),
                ("USA", "USD", "C", "Old", "LCD", 1, 1, 202501, "C. 0 < 10"),
            ]:
                sheet.append(row)
            workbook.save(Path(directory) / "tv_monthly.xlsx")
            workbook.close()
            raw = analytics.DataStore(Path(directory)).run_query(sql)
        prepared, bands, warnings = prepare_price_map(raw)
        self.assertEqual(bands, ["A. 100 +", "B. 10 < 100", "C. 0 < 10"])
        self.assertEqual(len(prepared["rows"]), 2)
        mapped = {row[2]: row for row in prepared["rows"]}
        self.assertEqual(mapped["M1"][:6], ["A. 100 +", "A", "M1", "LCD / OLED", 100, 10])
        self.assertAlmostEqual(mapped["M1"][6], 1000 / 102)
        self.assertAlmostEqual(mapped["M1"][7], 100000 / 10100)
        self.assertEqual(mapped["M2"][0], "B. 10 < 100")
        self.assertEqual(warnings, [])

    def test_knowledge_usd_example_uses_converted_values_and_usd_bands(self) -> None:
        knowledge = (main.KNOWLEDGE_DIR / "analysis_knowledge" / "price_map.md").read_text(encoding="utf-8")
        sql = knowledge.split("-- 例: 日本の米ドル建て月次PriceMap。期間は説明用。", 1)[1].split("```", 1)[0].strip()
        with tempfile.TemporaryDirectory() as directory:
            workbook = Workbook()
            sheet = workbook.active
            assert sheet is not None
            sheet.append(["LOCATION", "CURRENCY", "BRAND_MAIN", "MODEL", "PANEL_TYPE",
                          "UNITS", "VALUE_IN_LC", "VALUE_IN_USD", "VALUE_IN_JPY", "VALUE_IN_EUR", "YEARMONTH",
                          "PRICE_RANGE_IN_LC", "PRICE_RANGE_IN_USD", "PRICE_RANGE_IN_JPY", "PRICE_RANGE_IN_EUR"])
            for row in [
                ("Japan", "JPY", "A", "M1", "LCD", 5, 5000, 50, 5000, 40, 202502, "A. 1000 +", "B. 10 < 100", "A. 1000 +", "B. 10 < 100"),
                ("Japan", "JPY", "A", "M1", "OLED", 5, 10000, 100, 10000, 80, 202502, "A. 1000 +", "B. 10 < 100", "A. 1000 +", "B. 10 < 100"),
                ("Japan", "JPY", "B", "M2", "LCD", 90, 90000, 900, 90000, 720, 202502, "A. 1000 +", "B. 10 < 100", "A. 1000 +", "C. 0 < 10"),
                ("Japan", "JPY", "B", "Old", "LCD", 1, 100, 1, 100, 1, 202501, "B. 0 < 1000", "C. 0 < 10", "B. 0 < 1000", "C. 0 < 10"),
                ("Japan", "JPY", "A", "Missing", "LCD", 5, 5000, None, 5000, 40, 202503, "A. 1000 +", "B. 10 < 100", "A. 1000 +", "B. 10 < 100"),
                ("Japan", "JPY", "A", "Missing", "OLED", 5, 10000, 100, 10000, 80, 202503, "A. 1000 +", "B. 10 < 100", "A. 1000 +", "B. 10 < 100"),
            ]:
                sheet.append(row)
            workbook.save(Path(directory) / "tv_monthly.xlsx")
            workbook.close()
            store = analytics.DataStore(Path(directory))
            raw = store.run_query(sql)
            alternative = {}
            for currency in ("JPY", "EUR"):
                currency_sql = sql.replace("VALUE_IN_USD", f"VALUE_IN_{currency}").replace(
                    "PRICE_RANGE_IN_USD", f"PRICE_RANGE_IN_{currency}"
                ).replace("'USD'", f"'{currency}'")
                alternative[currency] = prepare_price_map(store.run_query(currency_sql))[0]
            missing = prepare_price_map(store.run_query(sql.replace("202502", "202503")))
        prepared, bands, warnings = prepare_price_map(raw)
        self.assertEqual(prepared["price_map_currency"], "USD")
        self.assertEqual(bands, ["B. 10 < 100", "C. 0 < 10"])
        row = next(row for row in prepared["rows"] if row[2] == "M1")
        self.assertEqual(row[:6], ["B. 10 < 100", "A", "M1", "LCD / OLED", 15, 10])
        self.assertAlmostEqual(row[6], 10)
        self.assertAlmostEqual(row[7], 100 * 150 / 1050)
        self.assertEqual(warnings, [])
        for currency, expected_band, expected_asp in (("JPY", "A. 1000 +", 1500), ("EUR", "B. 10 < 100", 12)):
            with self.subTest(currency=currency):
                prepared = alternative[currency]
                self.assertEqual(prepared["price_map_currency"], currency)
                row = next(row for row in prepared["rows"] if row[2] == "M1")
                self.assertEqual((row[0], row[4]), (expected_band, expected_asp))
        missing_result, _, missing_warnings = missing
        self.assertEqual(missing_result["rows"][0][0:6], [None, "A", "Missing", "LCD / OLED", None, 10])
        self.assertIsNone(missing_result["rows"][0][7])
        self.assertTrue(any("価格帯不明" in warning for warning in missing_warnings))

    def test_comparison_adds_changes_new_band_changed_and_dropped_models(self) -> None:
        def compared(kind: str, period: str | None, *values) -> list:
            return [kind, "USA", "USD", *values, period]

        rows = [
            compared("band", None, "A. 100 +", None, None, None, None, None),
            compared("band", None, "B. 0 < 100", None, None, None, None, None),
            compared("market", "current", None, None, None, None, 100, 10000),
            compared("market", "previous", None, None, None, None, 50, 4000),
            compared("model", "current", None, "A", "M1", "LCD", 20, 3000),
            compared("model", "previous", None, "A", "M1", "LCD", 10, 900),
            compared("model", "current", None, "A", "M2", "LCD", 10, 500),
            compared("model", "previous", None, "B", "Gone", "LCD", 5, 500),
        ]
        prepared, _, warnings = prepare_price_map({**result(rows), "columns": [*REQUIRED_COLUMNS, "period"]})
        self.assertEqual(prepared["columns"], COMPARE_COLUMNS)
        mapped = {row[2]: row for row in prepared["rows"]}
        m1 = mapped["M1"]
        self.assertEqual(m1[:8], ["A. 100 +", "A", "M1", "LCD", 150, 20, 20, 30])
        self.assertEqual(m1[8:12], [100, 0, 7.5, 66.66666666666667])
        self.assertEqual(m1[12], "band_changed")
        self.assertEqual(mapped["M2"][8:], [None, None, None, None, "new"])
        self.assertTrue(any("比較期間にのみ" in warning and "1件" in warning for warning in warnings))

    def test_comparison_without_previous_data_keeps_standard_columns(self) -> None:
        rows = [[*band("A. 0 +"), None],
                ["market", "USA", "USD", None, None, None, None, 10, 100, "current"],
                [*model("A", "M1", "LCD", 10, 100), "current"]]
        prepared, _, warnings = prepare_price_map({**result(rows), "columns": [*REQUIRED_COLUMNS, "period"]})
        self.assertEqual(prepared["columns"], main.PRICE_MAP_COLUMNS)
        self.assertTrue(any("差分は表示していません" in warning for warning in warnings))
        for invalid in ([*model("A", "M1", "LCD", 1, 1), "past"], [*model("A", "M2", "LCD", 1, 1), "previous"]):
            with self.subTest(row=invalid), self.assertRaises(HTTPException):
                prepare_price_map({**result([*rows, invalid]), "columns": [*REQUIRED_COLUMNS, "period"]})

    def test_knowledge_comparison_sql_returns_both_periods(self) -> None:
        knowledge = (main.KNOWLEDGE_DIR / "analysis_knowledge" / "price_map.md").read_text(encoding="utf-8")
        sql = knowledge.split("-- 例: 米国の月次PriceMapの前月比較。期間は説明用。", 1)[1].split("```", 1)[0].strip()
        with tempfile.TemporaryDirectory() as directory:
            workbook = Workbook()
            sheet = workbook.active
            assert sheet is not None
            sheet.append(["LOCATION", "CURRENCY", "BRAND_MAIN", "MODEL", "PANEL_TYPE",
                          "UNITS", "VALUE_IN_LC", "YEARMONTH", "PRICE_RANGE_IN_LC"])
            for row in [
                ("USA", "USD", "A", "M1", "LCD", 10, 1500, 202502, "A. 100 +"),
                ("USA", "USD", "A", "M1", "LCD", 5, 400, 202501, "B. 0 < 100"),
                ("USA", "USD", "B", "M2", "LCD", 10, 500, 202502, "B. 0 < 100"),
                ("USA", "USD", "B", "Old", "LCD", 5, 100, 202501, "B. 0 < 100"),
                ("USA", "USD", "B", "Older", "LCD", 5, 100, 202412, "B. 0 < 100"),
            ]:
                sheet.append(row)
            workbook.save(Path(directory) / "tv_monthly.xlsx")
            workbook.close()
            raw = analytics.DataStore(Path(directory)).run_query(sql)
        prepared, _, warnings = prepare_price_map(raw)
        mapped = {row[2]: row for row in prepared["rows"]}
        self.assertEqual(set(mapped), {"M1", "M2"})
        self.assertEqual(mapped["M1"][8], 100)
        self.assertAlmostEqual(mapped["M1"][9], 100 * 10 / 20 - 100 * 5 / 10)
        self.assertEqual(mapped["M1"][12], "band_changed")
        self.assertEqual(mapped["M2"][12], "new")
        self.assertEqual(mapped["M2"][8], None)
        self.assertTrue(any("1件" in warning for warning in warnings))


if __name__ == "__main__":
    unittest.main()
