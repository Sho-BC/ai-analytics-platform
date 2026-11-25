# Databricks notebook source
# MAGIC %md
# MAGIC # 02_build_ai_views
# MAGIC `ops.ai_view_columns` の**公開済み（published）**カラム設定に従い、Rawテーブルから `ai.<ai_view>` を作成・更新します。
# MAGIC
# MAGIC - 設定にある列だけを、設定した名前・型・説明でViewに出します。
# MAGIC - 次のどれかに当てはまる場合は、Viewを更新せずにエラーにします。結果は `ops.ai_view_builds` に記録されます。
# MAGIC   - 元カラムがRawにない／AI用カラム名が不正・重複／使えない型
# MAGIC   - 空でないRawの値が、設定した型に変換できない
# MAGIC - Rawの値の更新だけなら、Viewを作り直さなくても最新データが反映されます。このNotebookは取り込み後の検証も兼ねて毎回実行します。

# COMMAND ----------

dbutils.widgets.text("catalog", "hemk_ai_platform", "カタログ")
dbutils.widgets.text("dataset_id", "tv_monthly", "データセットID")

catalog = dbutils.widgets.get("catalog").strip()
dataset_id = dbutils.widgets.get("dataset_id").strip()

# COMMAND ----------

import os
import sys
import uuid
from datetime import datetime, timezone

from pyspark.sql import functions as F

sys.path.insert(0, os.getcwd())
from pipeline_utils import (
    METADATA_COLUMNS,
    build_cast_check_sql,
    build_view_sql,
    mapping_fingerprint,
    quote_name,
    validate_mapping,
)

ops = quote_name(catalog, "ops")
build_id = str(uuid.uuid4())

datasets = (
    spark.table(f"{ops}.raw_datasets")
    .where((F.col("dataset_id") == dataset_id) & F.col("enabled"))
    .collect()
)
if not datasets:
    raise ValueError(f"{dataset_id}: ops.raw_datasets に有効なデータセットがありません。")
dataset = datasets[0].asDict()
raw_table = quote_name(catalog, "raw", dataset["raw_table"])
view_name = quote_name(catalog, "ai", dataset["ai_view"])

mapping = [
    row.asDict()
    for row in spark.table(f"{ops}.ai_view_columns")
    .where((F.col("dataset_id") == dataset_id) & (F.col("status") == "published"))
    .collect()
]
fingerprint = mapping_fingerprint(mapping) if mapping else None


def record_build(status: str, message: str) -> None:
    schema = spark.table(f"{ops}.ai_view_builds").schema
    values = {
        "build_id": build_id,
        "dataset_id": dataset_id,
        "status": status,
        "view_name": view_name,
        "mapping_fingerprint": fingerprint,
        "column_count": len(mapping),
        "message": message[:4000],
        "built_at": datetime.now(timezone.utc),
    }
    row = tuple(values.get(field.name) for field in schema.fields)
    spark.createDataFrame([row], schema).write.mode("append").saveAsTable(f"{ops}.ai_view_builds")

# COMMAND ----------

try:
    raw_columns = [column for column in spark.table(raw_table).columns if column not in METADATA_COLUMNS]
    errors = validate_mapping(mapping, raw_columns)

    if not errors:
        check_sql = build_cast_check_sql(raw_table, mapping)
        if check_sql:
            failures = spark.sql(check_sql).first().asDict()
            errors += [
                f"{column}: 設定した型に変換できない値が {count:,} 件あります。"
                for column, count in failures.items()
                if count
            ]

    if errors:
        raise ValueError("AI用Viewを更新できません。\n- " + "\n- ".join(errors))

    view_sql = build_view_sql(view_name, raw_table, mapping, dataset["description"])
    spark.sql(view_sql)
except Exception as error:
    record_build("failed", f"{type(error).__name__}: {error}")
    raise

record_build("succeeded", f"{len(mapping)}列のViewを作成しました。")
print(view_sql)

# COMMAND ----------

display(spark.table(view_name).limit(20))
