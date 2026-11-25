# Databricks notebook source
# MAGIC %md
# MAGIC # 01_load_raw
# MAGIC landing Volumeにある最新版Excelを読み込み、Rawテーブルを置き換えます。
# MAGIC
# MAGIC 1. `ops.raw_datasets` から対象のフォルダとテーブル名を取得
# MAGIC 2. `<source_dir>/` に置かれた `.xlsx`（1つだけ）を選択。前回と内容が同じならスキップ
# MAGIC 3. 先頭シート（またはシート名指定）を全列文字列のまま読み込み、`raw.<raw_table>` を上書き
# MAGIC 4. 前回との差分（列の追加・削除・順序・値の種類、行数、データの期間、欠けている月）を `ops.raw_schema_changes` に記録
# MAGIC
# MAGIC 型変換・列の選択・名前の変更はここでは行いません。`02_build_ai_views` で、公開済みのカラム設定に従って行います。

# COMMAND ----------

# MAGIC %pip install openpyxl==3.1.5

# COMMAND ----------

dbutils.library.restartPython()

# COMMAND ----------

dbutils.widgets.text("catalog", "hemk_ai_platform", "カタログ")
dbutils.widgets.text("dataset_id", "tv_monthly", "データセットID")
dbutils.widgets.dropdown("force", "false", ["false", "true"], "内容が同じでも再取り込み")

catalog = dbutils.widgets.get("catalog").strip()
dataset_id = dbutils.widgets.get("dataset_id").strip()
force = dbutils.widgets.get("force") == "true"

# COMMAND ----------

import os
import shutil
import sys
import tempfile
import uuid
from datetime import datetime, timezone

from pyspark.sql import functions as F
from pyspark.sql.types import StringType, StructField, StructType

sys.path.insert(0, os.getcwd())
from pipeline_utils import (
    diff_snapshots,
    excel_to_csv,
    find_source_file,
    missing_months,
    quote_identifier,
    quote_name,
    sha256_file,
)

ops = quote_name(catalog, "ops")
load_id = str(uuid.uuid4())
started_at = datetime.now(timezone.utc)


def append_row(table: str, values: dict) -> None:
    schema = spark.table(table).schema
    row = tuple(values.get(field.name) for field in schema.fields)
    spark.createDataFrame([row], schema).write.mode("append").saveAsTable(table)


def write_log(status: str, **values) -> None:
    append_row(f"{ops}.raw_load_log", {
        "load_id": load_id,
        "dataset_id": dataset_id,
        "status": status,
        "started_at": started_at,
        "finished_at": datetime.now(timezone.utc),
        **values,
    })


datasets = (
    spark.table(f"{ops}.raw_datasets")
    .where((F.col("dataset_id") == dataset_id) & F.col("enabled"))
    .collect()
)
if not datasets:
    raise ValueError(f"{dataset_id}: ops.raw_datasets に有効なデータセットがありません。")
dataset = datasets[0].asDict()
raw_table = quote_name(catalog, "raw", dataset["raw_table"])
source_dir = f"/Volumes/{catalog}/raw/landing/{dataset['source_dir'].strip('/')}"

# COMMAND ----------

previous_rows = (
    spark.table(f"{ops}.raw_load_log")
    .where((F.col("dataset_id") == dataset_id) & (F.col("status") == "succeeded"))
    .orderBy(F.col("finished_at").desc())
    .limit(1)
    .collect()
)
previous = previous_rows[0].asDict() if previous_rows else None

source_values = {}


def load_raw() -> str:
    source_file = find_source_file(source_dir)
    stat = os.stat(source_file)
    source_values.update({
        "source_file": source_file,
        "source_modified_at": datetime.fromtimestamp(stat.st_mtime, timezone.utc),
        "source_size": stat.st_size,
        "source_sha256": sha256_file(source_file),
    })

    if previous and previous["source_sha256"] == source_values["source_sha256"] and not force:
        write_log("skipped", **source_values, message="前回の取り込みと同じ内容のためスキップしました。")
        return "skipped"

    # Excel is read sequentially on local disk, then Spark reads the CSV from the staging volume.
    local_xlsx = os.path.join(work_dir, "source.xlsx")
    local_csv = os.path.join(work_dir, "source.csv")
    shutil.copyfile(source_file, local_xlsx)
    extract = excel_to_csv(local_xlsx, local_csv, dataset["sheet_name"])
    shutil.copyfile(local_csv, staging_csv)

    schema = StructType([StructField(column, StringType(), True) for column in extract.columns])
    raw_df = (
        spark.read.option("header", "true")
        .option("multiLine", "true")
        .option("escape", '"')
        .option("encoding", "UTF-8")
        .option("mode", "FAILFAST")
        .schema(schema)
        .csv(staging_csv)
        .withColumn("_load_id", F.lit(load_id))
        .withColumn("_source_file", F.lit(source_file))
    )
    raw_df.write.mode("overwrite").option("overwriteSchema", "true").saveAsTable(raw_table)

    loaded = spark.table(raw_table)
    row_count = loaded.count()
    if row_count != extract.row_count:
        raise ValueError(f"行数が一致しません（Excel: {extract.row_count} / テーブル: {row_count}）。")

    period_min = period_max = None
    gaps = []
    period_column = dataset["period_column"]
    if period_column and period_column in extract.columns:
        period = F.expr(f"TRY_CAST(NULLIF(TRIM({quote_identifier(period_column)}), '') AS INT)")
        stats = loaded.select(F.min(period).alias("min"), F.max(period).alias("max")).first()
        period_min = None if stats["min"] is None else str(stats["min"])
        period_max = None if stats["max"] is None else str(stats["max"])
        if dataset["period_type"] == "month":
            gaps = missing_months([row[0] for row in loaded.select(period).distinct().collect()])

    snapshot = {
        "columns": extract.columns,
        "column_types": extract.column_types,
        "row_count": row_count,
        "period_min": period_min,
        "period_max": period_max,
        "missing_periods": gaps,
    }
    changes = diff_snapshots(previous, snapshot)
    detected_at = datetime.now(timezone.utc)
    for change in changes:
        append_row(f"{ops}.raw_schema_changes", {
            "load_id": load_id,
            "dataset_id": dataset_id,
            "detected_at": detected_at,
            **change,
        })

    write_log(
        "succeeded",
        **source_values,
        **snapshot,
        sheet_name=extract.sheet_name,
        raw_table_version=spark.sql(f"DESCRIBE HISTORY {raw_table} LIMIT 1").first()["version"],
        message=f"{row_count}行を取り込みました。記録した変化: {len(changes)}件",
    )
    return "succeeded"


work_dir = tempfile.mkdtemp(prefix=f"raw_{dataset_id}_")
staging_csv = f"/Volumes/{catalog}/ops/staging/{load_id}.csv"
try:
    status = load_raw()
except Exception as error:
    write_log("failed", **source_values, message=f"{type(error).__name__}: {error}"[:4000])
    raise
finally:
    shutil.rmtree(work_dir, ignore_errors=True)
    if os.path.exists(staging_csv):
        os.remove(staging_csv)

dbutils.jobs.taskValues.set("raw_changed", status == "succeeded")
print(f"{dataset_id}: {status}（load_id={load_id}）")

# COMMAND ----------

display(spark.table(f"{ops}.raw_load_log").where(F.col("load_id") == load_id))
display(spark.table(f"{ops}.raw_schema_changes").where(F.col("load_id") == load_id))
