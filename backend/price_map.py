import logging
import math
import re
from typing import Any

from fastapi import HTTPException

logger = logging.getLogger(__name__)

REQUIRED_COLUMNS = ("record_type", "country", "currency", "price_band", "brand", "model", "panel", "units", "value")
RESULT_COLUMNS = ["price_band", "brand", "model", "panel", "asp", "units", "unit_share", "value_share"]
PRICE_BAND = re.compile(r"^\s*[A-Za-z]+\.\s*(\d[\d,]*(?:\.\d+)?)\s*(\+|<)\s*(\d[\d,]*(?:\.\d+)?)?\s*$")


def parse_price_band(label: str) -> tuple[float, float | None] | None:
    match = PRICE_BAND.fullmatch(label)
    if not match:
        return None
    lower = float(match.group(1).replace(",", ""))
    upper = float(match.group(3).replace(",", "")) if match.group(3) else None
    if not math.isfinite(lower) or (upper is not None and (not math.isfinite(upper) or upper <= lower)):
        return None
    if (match.group(2) == "+") != (upper is None):
        return None
    return lower, upper


def prepare_price_map(result: dict[str, Any]) -> tuple[dict[str, Any], list[str], list[str]]:
    lookup = {name.lower(): index for index, name in enumerate(result["columns"])}
    if any(name not in lookup for name in REQUIRED_COLUMNS):
        logger.warning("Price map result is missing required columns.")
        raise HTTPException(status_code=502, detail="PriceMapの集計列を確認できませんでした。条件を明確にして再送信してください。")
    indices = [lookup[name] for name in REQUIRED_COLUMNS]
    countries: set[str] = set()
    currencies: set[str] = set()
    labels: set[str] = set()
    groups: dict[tuple[str | None, str | None], dict[str, Any]] = {}
    seen: set[tuple[str | None, str | None, str | None]] = set()
    market = None

    def valid_number(value: Any) -> bool:
        return value is None or (not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(value))

    def add(left: float | None, right: float | None) -> float | None:
        return left + right if left is not None and right is not None else None

    for row in result["rows"]:
        if len(row) <= max(indices):
            logger.warning("Price map result row is incomplete.")
            raise HTTPException(status_code=502, detail="PriceMapの集計結果を確認できませんでした。")
        kind, country, currency, band, brand, model, panel, units, value = (row[index] for index in indices)
        if (kind not in ("market", "model", "band")
                or not isinstance(country, str) or not country.strip()
                or not isinstance(currency, str) or not currency.strip()):
            logger.warning("Invalid price map result row.")
            raise HTTPException(status_code=502, detail="PriceMapの国・通貨または集計結果を確認できませんでした。")
        countries.add(country)
        currencies.add(currency)
        if kind == "band":
            if band is not None and not isinstance(band, str):
                logger.warning("Invalid price map band.")
                raise HTTPException(status_code=502, detail="PriceMapの価格帯を確認できませんでした。")
            if band:
                labels.add(band)
        elif kind == "market":
            if market is not None or not valid_number(units) or not valid_number(value):
                logger.warning("Invalid price map market totals.")
                raise HTTPException(status_code=502, detail="PriceMapの市場全体の集計を確認できませんでした。")
            market = (units, value)
        else:
            if (any(item is not None and not isinstance(item, str) for item in (brand, model, panel))
                    or not valid_number(units) or not valid_number(value)):
                logger.warning("Invalid price map model row.")
                raise HTTPException(status_code=502, detail="PriceMapのモデル別集計を確認できませんでした。")
            key = (brand, model, panel)
            if key in seen:
                logger.warning("Duplicate price map model row.")
                raise HTTPException(status_code=502, detail="PriceMapのモデル別集計が重複しています。")
            seen.add(key)
            group = groups.setdefault((brand, model), {"units": 0, "value": 0, "panels": set()})
            group["units"] = add(group["units"], units)
            group["value"] = add(group["value"], value)
            group["panels"].add(panel)

    if len(countries) != 1 or len(currencies) != 1 or market is None:
        logger.warning("Price map must contain one country, currency and market total.")
        raise HTTPException(status_code=502, detail="PriceMapは1つの国・通貨で集計してください。市場全体の合計も必要です。")

    intervals = [(label, bounds) for label in labels if (bounds := parse_price_band(label)) is not None]
    intervals.sort(key=lambda item: (-item[1][0], item[0]))
    warnings = []
    if len(intervals) < len(labels):
        warnings.append("解釈できない価格帯ラベルがあり、価格帯の判定に使用していません。")
    market_units, market_value = market
    output = []
    unknown = 0
    for (brand, model), group in groups.items():
        units, value = group["units"], group["value"]
        asp = value / units if value is not None and units not in (None, 0) else None
        matches = [label for label, (lower, upper) in intervals
                   if asp is not None and lower <= asp and (upper is None or asp < upper)]
        band = matches[0] if len(matches) == 1 else None
        if band is None:
            unknown += 1
        panels = sorted(group["panels"], key=lambda panel: (panel is None, panel or ""))
        panel_text = " / ".join(panel if panel not in (None, "") else "（不明）" for panel in panels)
        unit_share = 100 * units / market_units if units is not None and market_units not in (None, 0) else None
        value_share = 100 * value / market_value if value is not None and market_value not in (None, 0) else None
        if any(value is not None and not math.isfinite(value) for value in (asp, units, value, unit_share, value_share)):
            logger.warning("Price map calculation produced a non-finite value.")
            raise HTTPException(status_code=502, detail="PriceMapの数値を計算できませんでした。")
        output.append([band, brand, model, panel_text, asp, units, unit_share, value_share])
    if unknown:
        warnings.append(f"{unknown}件のモデルは価格帯を特定できないため「価格帯不明」に表示します。")
    if market_units in (None, 0) or market_value in (None, 0):
        warnings.append("市場全体の数量または金額が0・不明のため、対応するシェアを算出できません。")
    output.sort(key=lambda row: (row[0] is None, row[0] or "", row[1] is None, row[1] or "",
                                 row[5] is None, -(row[5] or 0), row[2] is None, row[2] or ""))
    brands = {row[1] for row in output}
    counts: dict[tuple[str | None, str | None], int] = {}
    for row in output:
        key = (row[0], row[1])
        counts[key] = counts.get(key, 0) + 1
    displayed_bands = [label for label, _ in intervals] + ([None] if unknown else [])
    slots = sum(max((counts.get((band, brand), 0) for brand in brands), default=0) or 1 for band in displayed_bands)
    cell_count = slots * len(brands) * 6 + len(displayed_bands) + len(brands) * 7 + 1
    if cell_count > 30000:
        raise HTTPException(status_code=422, detail="PriceMapの表示区分が多すぎます。条件を絞って再送信してください。")
    prepared = {**result, "columns": RESULT_COLUMNS, "rows": output, "row_count": len(output),
                "price_map_country": next(iter(countries)), "price_map_currency": next(iter(currencies))}
    return prepared, [label for label, _ in intervals], warnings
