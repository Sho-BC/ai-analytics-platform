import logging
import math
from typing import Any

from fastapi import HTTPException

logger = logging.getLogger(__name__)

REQUIRED_COLUMNS = ("record_type", "period", "country", "currency", "brand", "model",
                    "panel", "resolution", "units", "value")
RESULT_COLUMNS = ["period", "rank", "brand", "model", "panel", "resolution",
                  "units", "value", "asp", "unit_share", "value_share"]
EXCLUDED_MODELS = {"<others>", "<tradebrand & exclusive>", "suppressed"}


def prepare_hit_list(result: dict[str, Any], rank_by: str, rank_limit: int) -> tuple[dict[str, Any], list[dict[str, Any]], list[str]]:
    lookup = {name.lower(): index for index, name in enumerate(result["columns"])}
    if any(name not in lookup for name in REQUIRED_COLUMNS):
        logger.warning("Hit list result is missing required columns.")
        raise HTTPException(status_code=502, detail="ヒットリストの集計列を確認できませんでした。")
    indices = [lookup[name] for name in REQUIRED_COLUMNS]
    countries: set[str] = set()
    currencies: set[str] = set()
    markets: dict[str, tuple[float | None, float | None]] = {}
    groups: dict[tuple[str, str | None, str], dict[str, Any]] = {}
    seen: set[tuple[str, str | None, str, str | None, str | None]] = set()
    model_periods: set[str] = set()
    excluded = 0

    def valid_number(value: Any) -> bool:
        return value is None or (not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(value))

    def add(left: float | None, right: float | None) -> float | None:
        return left + right if left is not None and right is not None else None

    for row in result["rows"]:
        if len(row) <= max(indices):
            logger.warning("Hit list result row is incomplete.")
            raise HTTPException(status_code=502, detail="ヒットリストの集計結果を確認できませんでした。")
        kind, period, country, currency, brand, model, panel, resolution, units, value = (row[index] for index in indices)
        if (kind not in ("market", "model")
                or not isinstance(period, str) or not period.strip()
                or not isinstance(country, str) or not country.strip()
                or not isinstance(currency, str) or not currency.strip()
                or not valid_number(units) or not valid_number(value)):
            logger.warning("Invalid hit list result row.")
            raise HTTPException(status_code=502, detail="ヒットリストの期間・国・通貨または集計値を確認できませんでした。")
        countries.add(country)
        currencies.add(currency)
        if kind == "market":
            if period in markets:
                logger.warning("Duplicate hit list market total.")
                raise HTTPException(status_code=502, detail="ヒットリストの市場合計が重複しています。")
            markets[period] = (units, value)
            continue
        if any(item is not None and not isinstance(item, str) for item in (brand, model, panel, resolution)):
            logger.warning("Invalid hit list model row.")
            raise HTTPException(status_code=502, detail="ヒットリストのモデル別集計を確認できませんでした。")
        model_periods.add(period)
        if model is None or not model.strip() or model.strip().casefold() in EXCLUDED_MODELS:
            excluded += 1
            continue
        key = (period, brand, model, panel, resolution)
        if key in seen:
            logger.warning("Duplicate hit list model row.")
            raise HTTPException(status_code=502, detail="ヒットリストのモデル別集計が重複しています。")
        seen.add(key)
        group = groups.setdefault((period, brand, model), {"units": 0, "value": 0, "panels": set(), "resolutions": set()})
        group["units"] = add(group["units"], units)
        group["value"] = add(group["value"], value)
        group["panels"].add(panel)
        group["resolutions"].add(resolution)

    if len(countries) != 1 or len(currencies) != 1 or not markets or not model_periods.issubset(markets):
        logger.warning("Hit list must contain one country, currency and market total per period.")
        raise HTTPException(status_code=502, detail="ヒットリストは1つの国・通貨で集計し、各期間の市場合計を取得してください。")

    def format_attributes(values: set[str | None]) -> str:
        ordered = sorted(values, key=lambda value: (value is None, value or ""))
        return " / ".join(value if value not in (None, "") else "（不明）" for value in ordered)

    warnings = []
    if excluded:
        warnings.append("集約型番・型番非公開・型番不明をランキングから除外しました。市場合計には含みます。")
    missing_count = 0
    output = []
    summaries = []
    max_rows = 0
    for period in sorted(markets):
        total_units, total_value = markets[period]
        candidates = []
        for (group_period, brand, model), group in groups.items():
            if group_period != period:
                continue
            if any(value is not None and not math.isfinite(value) for value in (group["units"], group["value"])):
                logger.warning("Hit list aggregation produced a non-finite value.")
                raise HTTPException(status_code=502, detail="ヒットリストの数値を計算できませんでした。")
            if group[rank_by] is None:
                missing_count += 1
                continue
            candidates.append((brand, model, group))
        candidates.sort(key=lambda item: (-item[2][rank_by], item[0] is None, item[0] or "", item[1]))
        selected = []
        previous = None
        current_rank = 0
        for index, (brand, model, group) in enumerate(candidates):
            metric = group[rank_by]
            if index == 0 or metric != previous:
                current_rank = index + 1
            previous = metric
            if current_rank > rank_limit:
                break
            units, value = group["units"], group["value"]
            asp = value / units if value is not None and units not in (None, 0) else None
            unit_share = 100 * units / total_units if units is not None and total_units not in (None, 0) else None
            value_share = 100 * value / total_value if value is not None and total_value not in (None, 0) else None
            if any(item is not None and not math.isfinite(item) for item in (asp, unit_share, value_share)):
                logger.warning("Hit list calculation produced a non-finite value.")
                raise HTTPException(status_code=502, detail="ヒットリストの数値を計算できませんでした。")
            row = [period, current_rank, brand, model, format_attributes(group["panels"]),
                   format_attributes(group["resolutions"]), units, value, asp, unit_share, value_share]
            output.append(row)
            selected.append(row)
        max_rows = max(max_rows, len(selected))
        top_units = sum(row[6] for row in selected) if all(row[6] is not None for row in selected) else None
        top_value = sum(row[7] for row in selected) if all(row[7] is not None for row in selected) else None
        if any(value is not None and not math.isfinite(value) for value in (top_units, top_value)):
            logger.warning("Hit list total produced a non-finite value.")
            raise HTTPException(status_code=502, detail="ヒットリストの上位合計を計算できませんでした。")
        summaries.append({"period": period, "units": total_units, "value": total_value,
                          "top_units": top_units, "top_value": top_value})
    if missing_count:
        warnings.append(f"順位の指標が不明なモデルを{missing_count}件除外しました。")
    if any(units in (None, 0) or value in (None, 0) for units, value in markets.values()):
        warnings.append("市場全体の数量または金額が0・不明の期間は、対応するシェアを算出できません。")
    if len(markets) * max_rows > 10000:
        raise HTTPException(status_code=422, detail="ヒットリストの表示件数が多すぎます。条件を絞って再送信してください。")
    prepared = {**result, "columns": RESULT_COLUMNS, "rows": output, "row_count": len(output),
                "hit_country": next(iter(countries)), "hit_currency": next(iter(currencies)),
                "hit_periods": summaries, "hit_warnings": warnings}
    return prepared, summaries, warnings
