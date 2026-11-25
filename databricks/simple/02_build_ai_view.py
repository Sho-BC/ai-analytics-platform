# Databricks notebook source
# MAGIC %md
# MAGIC # 02_build_ai_view
# MAGIC Rawテーブルから、AIが参照するビューを作ります。
# MAGIC
# MAGIC `dataset_id` で `tv_monthly` または `tv_weekly` を選び、対応するRawテーブルからAIビューを作ります。
# MAGIC
# MAGIC - ビューに出す列・型・説明は、ナレッジの列設定 `knowledge.ai_view_columns`（管理画面から編集）に従います。
# MAGIC   `enabled = true` の列だけを、`ordinal` の順に出します。
# MAGIC - 設定の列がRawにない、型が使えない、値を型に変換できない場合は、ビューを更新せずにエラーで止めます。

# COMMAND ----------

CATALOG = "dbw_gfkpoc_prod_jpe"
dbutils.widgets.dropdown("dataset_id", "tv_monthly", ["tv_monthly", "tv_weekly"], "データセット")
DATASET_ID = dbutils.widgets.get("dataset_id").strip()
VIEW_COMMENTS = {"tv_monthly": "TV市場の月次販売実績", "tv_weekly": "TV市場の週次販売実績"}
if DATASET_ID not in VIEW_COMMENTS:
    raise ValueError(f"未対応のデータセットです: {DATASET_ID}")
RAW_TABLE = f"{CATALOG}.raw.{DATASET_ID}"
AI_VIEW = f"{CATALOG}.ai.{DATASET_ID}"
COLUMN_SETTINGS = f"{CATALOG}.knowledge.ai_view_columns"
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

print("チェックOK")

# COMMAND ----------

# MAGIC %md
# MAGIC ## ビューを作成

# COMMAND ----------

column_comments = ",\n  ".join(f"{sql_name(name)} COMMENT {sql_text(description)}" for name, _, description in COLUMNS)
select_list = ",\n  ".join(
    f"TRY_CAST({sql_name(name)} AS {data_type}) AS {sql_name(name)}" for name, data_type, _ in COLUMNS
)

view_exists = spark.catalog.tableExists(AI_VIEW)
create_view = "CREATE OR REPLACE VIEW" if view_exists else "CREATE VIEW"
copy_metadata = "\nCOPY *" if view_exists else ""
view_sql = f"""{create_view} {AI_VIEW} (
  {column_comments}
)
COMMENT {sql_text(VIEW_COMMENT)}{copy_metadata}
AS SELECT
  {select_list}
FROM {RAW_TABLE}"""

print(view_sql)
spark.sql(view_sql)

# COMMAND ----------

display(spark.table(AI_VIEW).limit(10))
