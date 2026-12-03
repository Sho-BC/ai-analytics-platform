# Databricks notebook source
# MAGIC %md
# MAGIC # 02_build_ai_view
# MAGIC Rawテーブルから、AIが参照するビューを作ります。
# MAGIC
# MAGIC `dataset_id` で `tv_monthly` または `tv_weekly` を選び、対応するRawテーブルからAIビューを作ります。
# MAGIC `catalog` で本番・開発のカタログを指定します。Raw・マスタ・列設定・作成先はすべて同じカタログを使います。
# MAGIC
# MAGIC - ビューに出す列・型・説明は、ナレッジの列設定 `knowledge.ai_view_columns`（管理画面から編集）に従います。
# MAGIC   `enabled = true` の列だけを、`ordinal` の順に出します。
# MAGIC - 設定の列がRawにない、型が使えない、値を型に変換できない場合は、ビューを更新せずにエラーで止めます。

# COMMAND ----------

CATALOGS = ["dbw_gfkpoc_prod_jpe", "dbw_gfkpoc_dev"]
dbutils.widgets.dropdown("catalog", "dbw_gfkpoc_prod_jpe", CATALOGS, "カタログ")
CATALOG = dbutils.widgets.get("catalog").strip()
if CATALOG not in CATALOGS:
    raise ValueError(f"未対応のカタログです: {CATALOG}")
dbutils.widgets.dropdown("dataset_id", "tv_monthly", ["tv_monthly", "tv_weekly"], "データセット")
DATASET_ID = dbutils.widgets.get("dataset_id").strip()
VIEW_COMMENTS = {"tv_monthly": "TV市場の月次販売実績", "tv_weekly": "TV市場の週次販売実績"}
if DATASET_ID not in VIEW_COMMENTS:
    raise ValueError(f"未対応のデータセットです: {DATASET_ID}")
RAW_TABLE = f"{CATALOG}.raw.{DATASET_ID}"
AI_VIEW = f"{CATALOG}.ai.{DATASET_ID}"
COLUMN_SETTINGS = f"{CATALOG}.knowledge.ai_view_columns"
PRICE_TIER_MASTER = f"{CATALOG}.master.price_tier_threshold"
SALES_COMPANY_MASTER = f"{CATALOG}.master.location_sales_company"
VIEW_COMMENT = VIEW_COMMENTS[DATASET_ID]
print(f"データセット: {DATASET_ID} / 読み込み元: {RAW_TABLE} / 保存先: {AI_VIEW}")

# COMMAND ----------

# MAGIC %md
# MAGIC ## 列設定を読み込んでチェック

# COMMAND ----------

import re

from pyspark.sql import functions as F


def sql_text(value: str) -> str:
    return "'" + value.replace("\\", "\\\\").replace("'", "\\'") + "'"


def sql_name(name: str) -> str:
    return "`" + name.replace("`", "``") + "`"


settings = (
    spark.table(COLUMN_SETTINGS)
    .where((F.col("dataset_id") == DATASET_ID) & F.col("enabled"))
    .orderBy("ordinal")
    .collect()
)
COLUMNS = [
    (row["column_name"].strip(), re.sub(r"\s+", "", row["data_type"]).upper(), row["description"] or "")
    for row in settings
]
if not COLUMNS:
    raise ValueError(f"{COLUMN_SETTINGS} に {DATASET_ID} の有効な列がありません。")

TYPE_PATTERN = re.compile(r"STRING|INT|BIGINT|DOUBLE|BOOLEAN|DATE|TIMESTAMP|DECIMAL\(\d{1,2},\d{1,2}\)")
raw = spark.table(RAW_TABLE)
names = [name for name, _, _ in COLUMNS]
errors = [f"{name}: Rawにない列です" for name in names if name not in raw.columns]
errors += [f"{name}: 列が重複しています" for name in sorted({n for n in names if names.count(n) > 1})]
errors += [f"{name}: 使えない型です（{data_type}）" for name, data_type, _ in COLUMNS if not TYPE_PATTERN.fullmatch(data_type)]
if errors:
    raise ValueError("列設定に問題があります。\n- " + "\n- ".join(errors))

if any(name in {"FSMC", "IS_BF", "IS_SP"} for name, _, _ in COLUMNS):
    raise ValueError("FSMC・IS_BF・IS_SP はマスタから付与する列のため、列設定に登録できません。")

# 値があるのに指定した型に変換できない件数を数えます。
failures = raw.select([
    F.sum(
        F.when(
            F.expr(f"{sql_name(name)} IS NOT NULL AND TRY_CAST({sql_name(name)} AS {data_type}) IS NULL"), 1
        ).otherwise(0)
    ).alias(name)
    for name, data_type, _ in COLUMNS
]).first().asDict()
failures = {name: count for name, count in failures.items() if count}
if failures:
    raise ValueError(f"指定した型に変換できない値があります（列: 件数）: {failures}")

# BF/SP判定に必要な元列とマスタを検証します。
required_raw_columns = {"LOCATION", "CURRENCY", "MODEL", "ASP_IN_LC", "ASP_IN_USD"}
missing_raw_columns = sorted(required_raw_columns - set(raw.columns))
if missing_raw_columns:
    raise ValueError(f"{RAW_TABLE} にBF/SP判定用の列がありません: {missing_raw_columns}")

price_tier_master = spark.table(PRICE_TIER_MASTER)
required_master_columns = {"LOCATION", "BF_CURRENCY", "BF_MIN", "SP_CURRENCY", "SP_MIN"}
missing_master_columns = sorted(required_master_columns - set(price_tier_master.columns))
if missing_master_columns:
    raise ValueError(f"{PRICE_TIER_MASTER} に必要な列がありません: {missing_master_columns}")

duplicate_locations = (
    price_tier_master.groupBy("LOCATION")
    .count()
    .where((F.col("LOCATION").isNull()) | (F.col("count") > 1))
    .limit(10)
    .collect()
)
if duplicate_locations:
    raise ValueError(f"{PRICE_TIER_MASTER}.LOCATION は重複・NULLにできません: {duplicate_locations}")

invalid_thresholds = price_tier_master.where(
    F.col("BF_CURRENCY").isNull()
    | F.col("SP_CURRENCY").isNull()
    | F.col("BF_MIN").isNull()
    | F.col("SP_MIN").isNull()
    | (F.col("BF_MIN") < 0)
    | (F.col("SP_MIN") < 0)
).limit(10).collect()
if invalid_thresholds:
    raise ValueError(f"{PRICE_TIER_MASTER} にNULLまたは負の閾値があります: {invalid_thresholds}")

currency_mismatches = (
    raw.select("LOCATION", "CURRENCY").distinct()
    .join(price_tier_master, "LOCATION", "inner")
    .where(
        ((F.col("BF_CURRENCY") != "USD") & (F.coalesce(F.col("BF_CURRENCY") != F.col("CURRENCY"), F.lit(True))))
        | ((F.col("SP_CURRENCY") != "USD") & (F.coalesce(F.col("SP_CURRENCY") != F.col("CURRENCY"), F.lit(True))))
    )
    .select("LOCATION", "CURRENCY", "BF_CURRENCY", "SP_CURRENCY")
    .limit(10)
    .collect()
)
if currency_mismatches:
    raise ValueError(f"{PRICE_TIER_MASTER} の判定通貨とRawの通貨が一致しません: {currency_mismatches}")

# 販社付与に必要な元列とマスタを検証します。
if "AREA" not in raw.columns:
    raise ValueError(f"{RAW_TABLE} に販社付与用の列がありません: ['AREA']")

sales_company_master = spark.table(SALES_COMPANY_MASTER)
missing_company_columns = sorted({"AREA", "LOCATION", "FSMC"} - set(sales_company_master.columns))
if missing_company_columns:
    raise ValueError(f"{SALES_COMPANY_MASTER} に必要な列がありません: {missing_company_columns}")

invalid_companies = (
    sales_company_master.groupBy("AREA", "LOCATION")
    .agg(F.count(F.lit(1)).alias("count"), F.sum(F.when(F.col("FSMC").isNull(), 1).otherwise(0)).alias("null_fsmc"))
    .where(F.col("AREA").isNull() | F.col("LOCATION").isNull() | (F.col("count") > 1) | (F.col("null_fsmc") > 0))
    .limit(10)
    .collect()
)
if invalid_companies:
    raise ValueError(f"{SALES_COMPANY_MASTER} の AREA・LOCATION は重複・NULLにできず、FSMCも必須です: {invalid_companies}")

unmatched_locations = (
    raw.select("AREA", "LOCATION").distinct()
    .join(sales_company_master.select("AREA", "LOCATION"), ["AREA", "LOCATION"], "left_anti")
    .orderBy("AREA", "LOCATION")
    .collect()
)
if unmatched_locations:
    print(f"注意: {SALES_COMPANY_MASTER} にない地域・国は FSMC が NULL になります: "
          f"{[(row['AREA'], row['LOCATION']) for row in unmatched_locations]}")

print("チェックOK")

# COMMAND ----------

# MAGIC %md
# MAGIC ## ビューを作成

# COMMAND ----------

column_comments = ",\n  ".join(
    [f"{sql_name(name)} COMMENT {sql_text(description)}" for name, _, description in COLUMNS]
    + [
        "`FSMC` COMMENT '担当販社。AREA・LOCATIONから販社マスタで付与'",
        "`IS_BF` COMMENT 'Battlefieldの価格閾値以上'",
        "`IS_SP` COMMENT 'Super Premiumの価格閾値以上。IS_BFにも含む'",
    ]
)
source_columns = list(COLUMNS)
configured_names = {name for name, _, _ in COLUMNS}
source_columns.extend(
    (name, data_type, "")
    for name, data_type in (
        ("AREA", "STRING"),
        ("LOCATION", "STRING"),
        ("CURRENCY", "STRING"),
        ("MODEL", "STRING"),
        ("ASP_IN_LC", "DOUBLE"),
        ("ASP_IN_USD", "DOUBLE"),
    )
    if name not in configured_names
)
source_select = ",\n  ".join(
    f"TRY_CAST({sql_name(name)} AS {data_type}) AS {sql_name(name)}"
    for name, data_type, _ in source_columns
)
select_list = ",\n  ".join(f"s.{sql_name(name)}" for name, _, _ in COLUMNS)
bf_match = "(CASE WHEN m.BF_CURRENCY = 'USD' THEN s.ASP_IN_USD ELSE s.ASP_IN_LC END) >= m.BF_MIN"
sp_match = "(CASE WHEN m.SP_CURRENCY = 'USD' THEN s.ASP_IN_USD ELSE s.ASP_IN_LC END) >= m.SP_MIN"
eligible_model = (
    f"s.{sql_name('MODEL')} IS NOT NULL AND "
    f"s.{sql_name('MODEL')} NOT IN "
    f"({', '.join(sql_text(value) for value in ('<Others>', '<Tradebrand & Exclusive>', 'Suppressed'))})"
)

view_exists = spark.catalog.tableExists(AI_VIEW)
create_view = "CREATE OR REPLACE VIEW" if view_exists else "CREATE VIEW"
copy_metadata = "\nCOPY *" if view_exists else ""
view_sql = f"""{create_view} {AI_VIEW} (
  {column_comments}
)
COMMENT {sql_text(VIEW_COMMENT)}{copy_metadata}
AS WITH source AS (
  SELECT
  {source_select}
  FROM {RAW_TABLE}
)
SELECT
  {select_list},
  c.`FSMC` AS `FSMC`,
  CASE WHEN m.LOCATION IS NOT NULL AND ({eligible_model}) AND (({bf_match}) OR ({sp_match})) THEN TRUE ELSE FALSE END AS `IS_BF`,
  CASE WHEN m.LOCATION IS NOT NULL AND ({eligible_model}) AND ({sp_match}) THEN TRUE ELSE FALSE END AS `IS_SP`
FROM source s
LEFT JOIN {PRICE_TIER_MASTER} m
  ON s.`LOCATION` = m.`LOCATION`
LEFT JOIN {SALES_COMPANY_MASTER} c
  ON s.`AREA` = c.`AREA` AND s.`LOCATION` = c.`LOCATION`"""

print(view_sql)
spark.sql(view_sql)

# COMMAND ----------

display(spark.table(AI_VIEW).limit(10))
