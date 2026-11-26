import tempfile
import unittest
from pathlib import Path

from fastapi import HTTPException
from openpyxl import Workbook

import analytics
import main
from hit_list import REQUIRED_COLUMNS, prepare_hit_list


def result(rows: list[list]) -> dict:
    return {"columns": list(REQUIRED_COLUMNS), "rows": rows, "row_count": len(rows),
            "truncated": False, "sql": "SELECT example"}


def market(period: str, units: int | None, value: int | None) -> list:
    return ["market", period, "Japan", "JPY", None, None, None, None, units, value]


def model(period: str, brand: str, name: str | None, panel: str, resolution: str,
          units: int | None, value: int | None) -> list:
    return ["model", period, "Japan", "JPY", brand, name, panel, resolution, units, value]


class HitListTests(unittest.TestCase):
    def test_quantity_ranking_keeps_ties_and_market_denominator(self) -> None:
        rows = [
            market("2026-05", 200, 20000), market("2026-06", 100, 10000),
            model("2026-05", "A", "A1", "LCD", "4K", 20, 2000),
            model("2026-05", "A", "A1", "OLED", "4K", 20, 2000),
            model("2026-05", "B", "B1", "LCD", "2K", 30, 6000),
            model("2026-05", "C", "C1", "LCD", "2K", 30, 3000),
            model("2026-05", "A", "<Others>", "LCD", "2K", 100, 7000),
            model("2026-06", "B", "B1", "LCD", "2K", 10, 1000),
        ]
        prepared, periods, warnings = prepare_hit_list(result(rows), "units", 2)
        first = [row for row in prepared["rows"] if row[0] == "2026-05"]
        self.assertEqual([(row[1], row[3]) for row in first], [(1, "A1"), (2, "B1"), (2, "C1")])
        self.assertEqual(first[0][4:], ["LCD / OLED", "4K", 40, 4000, 100, 20, 20])
        self.assertEqual(periods[0], {"period": "2026-05", "units": 200, "value": 20000,
                                      "top_units": 100, "top_value": 13000})
        self.assertTrue(any("市場合計には含みます" in warning for warning in warnings))
        value_result, _, _ = prepare_hit_list(result(rows), "value", 1)
        self.assertEqual(value_result["rows"][0][3], "B1")

    def test_missing_values_and_excluded_models_do_not_become_zero(self) -> None:
        rows = [market("2026-05", 0, 0), model("2026-05", "A", "A1", "LCD", "2K", None, 10),
                model("2026-05", "A", "Suppressed", "LCD", "2K", 3, 10),
                model("2026-05", "A", None, "LCD", "2K", 2, 20)]
        prepared, periods, warnings = prepare_hit_list(result(rows), "units", 10)
        self.assertEqual(prepared["rows"], [])
        self.assertEqual(periods[0]["top_units"], 0)
        self.assertTrue(any("指標が不明" in warning for warning in warnings))
        self.assertTrue(any("シェアを算出できません" in warning for warning in warnings))

    def test_missing_panel_value_does_not_rank_a_partial_total(self) -> None:
        rows = [market("2026-05", 10, None),
                model("2026-05", "A", "M1", "LCD", "2K", 5, 100),
                model("2026-05", "A", "M1", "OLED", "2K", 5, None)]
        prepared, _, warnings = prepare_hit_list(result(rows), "value", 10)
        self.assertEqual(prepared["rows"], [])
        self.assertTrue(any("指標が不明" in warning for warning in warnings))
        prepared, _, _ = prepare_hit_list(result(rows), "units", 10)
        self.assertEqual(prepared["rows"][0][6:11], [10, None, None, 100, None])

    def test_rejects_mixed_currency_missing_market_and_duplicates(self) -> None:
        item = model("2026-05", "A", "A1", "LCD", "2K", 10, 100)
        cases = [
            [market("2026-05", 10, 100), [*item[:2], "USA", "USD", *item[4:]]],
            [market("2026-06", 10, 100), item],
            [market("2026-05", 10, 100), market("2026-05", 10, 100), item],
            [market("2026-05", 10, 100), item, item],
            [market("2026-05", 10, 100), model("2026-05", "A", "A1", "LCD", "2K", float("nan"), 100)],
        ]
        for rows in cases:
            with self.subTest(rows=rows), self.assertRaises(HTTPException):
                prepare_hit_list(result(rows), "units", 10)

    def test_display_limit_accepts_10000_cards_and_rejects_more(self) -> None:
        rows = [market(f"2026-0{i}", 3000, 3000) for i in range(1, 5)]
        rows.extend(model("2026-01", "A", f"M{i}", "LCD", "2K", 1, 1) for i in range(2500))
        prepared, _, _ = prepare_hit_list(result(rows), "units", 5000)
        self.assertEqual(len(prepared["rows"]), 2500)
        rows.append(model("2026-01", "A", "M2500", "LCD", "2K", 1, 1))
        with self.assertRaises(HTTPException) as error:
            prepare_hit_list(result(rows), "units", 5000)
        self.assertEqual(error.exception.status_code, 422)

    def test_knowledge_sql_aggregates_and_keeps_all_models_in_market(self) -> None:
        knowledge = (main.KNOWLEDGE_DIR / "analysis_knowledge" / "hit_list.md").read_text(encoding="utf-8")
        sql = knowledge.split("-- 例: 日本の月別ヒットリスト。期間は説明用。", 1)[1].split("```", 1)[0].strip()
        with tempfile.TemporaryDirectory() as directory:
            workbook = Workbook()
            sheet = workbook.active
            assert sheet is not None
            sheet.append(["YEARMONTH", "LOCATION", "CURRENCY", "BRAND_MAIN", "MODEL",
                          "PANEL_TYPE", "RESOLUTION", "UNITS", "VALUE_IN_LC"])
            for row in [
                (202605, "Japan", "JPY", "A", "M1", "LCD", "2K", 10, 1000),
                (202605, "Japan", "JPY", "A", "M1", "LCD", "2K", 5, 500),
                (202605, "Japan", "JPY", "B", "M2", "OLED", "4K", 15, 3000),
                (202605, "Japan", "JPY", "C", "<Others>", "LCD", "2K", 70, 5500),
                (202606, "Japan", "JPY", "B", "M2", "OLED", "4K", 20, 4000),
            ]:
                sheet.append(row)
            workbook.save(Path(directory) / "tv_monthly.xlsx")
            workbook.close()
            raw = analytics.DataStore(Path(directory)).run_query(sql)
        prepared, periods, _ = prepare_hit_list(raw, "units", 1)
        may = [row for row in prepared["rows"] if row[0] == "2026-05"]
        self.assertEqual([(row[1], row[3], row[6]) for row in may], [(1, "M1", 15), (1, "M2", 15)])
        self.assertEqual(periods[0]["units"], 100)
        self.assertEqual(periods[0]["top_units"], 30)
        self.assertEqual(periods[0]["value"], 10000)
        self.assertEqual(may[0][9], 15)

    def test_knowledge_usd_example_ranks_converted_values(self) -> None:
        knowledge = (main.KNOWLEDGE_DIR / "analysis_knowledge" / "hit_list.md").read_text(encoding="utf-8")
        sql = knowledge.split("-- 例: 日本の米ドル建て月別ヒットリスト。期間は説明用。", 1)[1].split("```", 1)[0].strip()
        with tempfile.TemporaryDirectory() as directory:
            workbook = Workbook()
            sheet = workbook.active
            assert sheet is not None
            sheet.append(["YEARMONTH", "LOCATION", "CURRENCY", "BRAND_MAIN", "MODEL",
                          "PANEL_TYPE", "RESOLUTION", "UNITS", "VALUE_IN_LC", "VALUE_IN_USD"])
            for row in [
                (202605, "Japan", "JPY", "A", "M1", "LCD", "2K", 10, 1000, 10),
                (202605, "Japan", "JPY", "A", "M1", "OLED", "2K", 5, 500, 5),
                (202605, "Japan", "JPY", "B", "M2", "OLED", "4K", 15, 3000, 30),
                (202605, "Japan", "JPY", "C", "<Others>", "LCD", "2K", 70, 5500, 55),
                (202606, "Japan", "JPY", "A", "Missing", "LCD", "2K", 5, 500, None),
                (202606, "Japan", "JPY", "A", "Missing", "OLED", "2K", 5, 500, 5),
            ]:
                sheet.append(row)
            workbook.save(Path(directory) / "tv_monthly.xlsx")
            workbook.close()
            raw = analytics.DataStore(Path(directory)).run_query(sql)
        prepared, periods, warnings = prepare_hit_list(raw, "value", 1)
        self.assertEqual(prepared["hit_currency"], "USD")
        self.assertEqual([(row[1], row[3], row[7], row[8]) for row in prepared["rows"]], [(1, "M2", 30, 2)])
        self.assertEqual(periods[0]["value"], 100)
        self.assertEqual(prepared["rows"][0][10], 30)
        self.assertIsNone(periods[1]["value"])
        self.assertTrue(any("指標が不明" in warning for warning in warnings))


if __name__ == "__main__":
    unittest.main()
