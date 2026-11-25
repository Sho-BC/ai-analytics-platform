# Databricks notebook source
# MAGIC %md
# MAGIC # 90_seed_ai_view_columns
# MAGIC 初回だけ実行します。Rawテーブルの列から、TVデータ用の初期カラム設定を `ops.ai_view_columns` に登録します。
# MAGIC
# MAGIC - 対象データセットに設定が1件でもある場合は何もしません（管理画面などで編集した設定を上書きしません）。
# MAGIC - 列名はRawと同じ名前、型と説明は現在のアプリのナレッジ（`knowledge/data_knowledge/TV/market_data.md`）に合わせています。
# MAGIC - 下記の定義にない列は STRING・説明なしで登録します。不要な列は削除するか、`status` を `draft` にしてください。

# COMMAND ----------

dbutils.widgets.text("catalog", "hemk_ai_platform", "カタログ")
dbutils.widgets.text("dataset_id", "tv_monthly", "データセットID")

catalog = dbutils.widgets.get("catalog").strip()
dataset_id = dbutils.widgets.get("dataset_id").strip()

# COMMAND ----------

import os
import sys
from datetime import datetime, timezone

from pyspark.sql import functions as F

sys.path.insert(0, os.getcwd())
from pipeline_utils import METADATA_COLUMNS, quote_name

INT_COLUMNS = {"YEAR", "MONTH_NUMBER", "YEARMONTH", "FY_YEAR", "WEEK", "YEARWEEK"}
DOUBLE_PREFIXES = ("VALUE_IN_", "RATE_IN_", "ASP_IN_")
DOUBLE_COLUMNS = {"UNITS", "DISPLAY_SIZE"}

DESCRIPTIONS = {
    "PERIOD": "販売年月（英語月略称＋西暦）。週次でも週が属する年月",
    "YEAR": "販売年（暦年）",
    "MONTH": "販売月（英語月略称）",
    "MONTH_NUMBER": "販売月（1〜12）",
    "WEEK": "その年の週番号（年ごとに1から振り直す）",
    "YEARWEEK": "年＋週番号（YYYYWW）。週の並び順に使う",
    "QUARTER": "会計年度基準の四半期（4〜6月=1Q、1〜3月=4Q）",
    "YEARMONTH": "販売年月（YYYYMM）。月の並び順に使う",
    "YEARQUARTER": "会計年度＋四半期",
    "FY_YEAR": "会計年度（4月始まり、年度開始年）",
    "AREA": "販売地域",
    "LOCATION": "販売国・地域",
    "PRODUCTGROUP": "商品グループ。指定がなければ絞り込まず合計する",
    "PANEL_TYPE": "ディスプレイ表示技術（LCD、OLED、Mini LEDなど）",
    "BRAND_MAIN": "主要ブランド。小規模ブランドはOthers",
    "BRAND_ALL": "型番に対応するブランド。TRADEBRAND=小規模・非メジャーブランド",
    "MODEL": "型番。<Others>・<Tradebrand & Exclusive>・Suppressedは集約・非公開区分",
    "SERIES": "製品シリーズ名称。n.a.=不明",
    "LINE_UP_YEAR": "モデルのリリース年。n.a.=不明",
    "LINE_UP_MONTH": "モデルのリリース月（英語月略称）。n.a.=不明",
    "CURVED": "画面の形状（NOT CURVED / CURVED / BENDABLE）",
    "RESOLUTION": "画面解像度（2K / 4K / 8K、n.a.=不明）",
    "DISPLAY_SIZE": "画面サイズ（インチ）",
    "INCH_GROUP_BPT_FY18": "画面サイズの区分",
    "REFRESH_RATE": "リフレッシュレート（例: 120Hz）",
    "ON_OFF": "販売チャネル（online / offline / n.a.）",
    "UNITS": "販売台数。SUMで集計する",
    "CURRENCY": "現地通貨コード",
    "VALUE_IN_LC": "現地通貨建ての販売金額。国をまたいだ合計は通貨が混在する",
    "VALUE_IN_USD": "米ドル建ての販売金額",
    "VALUE_IN_EUR": "ユーロ建ての販売金額",
    "VALUE_IN_JPY": "日本円建ての販売金額",
    "RATE_IN_JPY": "現地通貨1単位あたりの日本円額",
    "RATE_IN_USD": "1米ドルあたりの日本円額",
    "RATE_IN_EUR": "1ユーロあたりの日本円額",
    "ASP_IN_LC": "行単位の平均単価（現地通貨）。集計時はSUM(VALUE)/SUM(UNITS)で再計算",
    "ASP_IN_USD": "行単位の平均単価（米ドル）。集計時はSUM(VALUE)/SUM(UNITS)で再計算",
    "ASP_IN_EUR": "行単位の平均単価（ユーロ）。集計時はSUM(VALUE)/SUM(UNITS)で再計算",
    "ASP_IN_JPY": "行単位の平均単価（日本円）。集計時はSUM(VALUE)/SUM(UNITS)で再計算",
    "PRICE_RANGE_IN_LC": "価格帯区分（現地通貨）。先頭アルファベット順が高価格順",
    "PRICE_RANGE_IN_USD": "価格帯区分（米ドル）。先頭アルファベット順が高価格順",
    "PRICE_RANGE_IN_JPY": "価格帯区分（日本円）。先頭アルファベット順が高価格順",
    "PRICE_RANGE_IN_EUR": "価格帯区分（ユーロ）。先頭アルファベット順が高価格順",
}


def default_type(column: str) -> str:
    if column in INT_COLUMNS:
        return "INT"
    if column in DOUBLE_COLUMNS or column.startswith(DOUBLE_PREFIXES):
        return "DOUBLE"
    return "STRING"

# COMMAND ----------

ops = quote_name(catalog, "ops")
settings = f"{ops}.ai_view_columns"

if spark.table(settings).where(F.col("dataset_id") == dataset_id).limit(1).count():
    print(f"{dataset_id}: カラム設定が既にあるため、何もしません。")
else:
    dataset = spark.table(f"{ops}.raw_datasets").where(F.col("dataset_id") == dataset_id).first()
    if dataset is None:
        raise ValueError(f"{dataset_id}: ops.raw_datasets にデータセットがありません。")
    raw_table = quote_name(catalog, "raw", dataset["raw_table"])
    columns = [column for column in spark.table(raw_table).columns if column not in METADATA_COLUMNS]
    now = datetime.now(timezone.utc)
    user = spark.sql("SELECT current_user()").first()[0]
    schema = spark.table(settings).schema
    rows = [
        {
            "dataset_id": dataset_id,
            "ordinal": index,
            "source_column": column,
            "target_column": column,
            "data_type": default_type(column),
            "description": DESCRIPTIONS.get(column),
            "status": "published",
            "updated_at": now,
            "updated_by": user,
        }
        for index, column in enumerate(columns, start=1)
    ]
    spark.createDataFrame(
        [tuple(row.get(field.name) for field in schema.fields) for row in rows], schema
    ).write.mode("append").saveAsTable(settings)
    print(f"{dataset_id}: {len(rows)}列の設定を登録しました。")

display(spark.table(settings).where(F.col("dataset_id") == dataset_id).orderBy("ordinal"))
