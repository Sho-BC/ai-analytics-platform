# Databricks notebook source
# MAGIC %md
# MAGIC # 01_load_raw
# MAGIC landing に置いた最新版のExcelを読み込み、Rawテーブルに積み上げます。
# MAGIC
# MAGIC `dataset_id` で `tv_monthly` または `tv_weekly` を選びます。
# MAGIC `raw.landing/TV/Monthly` または `TV/Weekly` のExcel 1ファイルを、対応するRawテーブルへ取り込みます。
# MAGIC
# MAGIC - 文字列の列の空欄は `n.a.` で埋めます（数値の列の空欄はそのまま）。
# MAGIC - 集計値（`UNITS` / `VALUE_IN_*` / `RATE_IN_*` / `ASP_IN_*`）以外の全列を重複判定のキーにします。
# MAGIC   Rawに同じキーの行があれば、新しいファイルの値で置き換えます（過去分の修正も反映されます）。
# MAGIC - 同じファイルで再実行しても、行は増えません。

# COMMAND ----------

CATALOG = "dbw_gfkpoc_prod_jpe"
dbutils.widgets.dropdown("dataset_id", "tv_monthly", ["tv_monthly", "tv_weekly"], "データセット")
DATASET_ID = dbutils.widgets.get("dataset_id").strip()
SOURCE_FOLDERS = {"tv_monthly": "TV/Monthly", "tv_weekly": "TV/Weekly"}
if DATASET_ID not in SOURCE_FOLDERS:
    raise ValueError(f"未対応のデータセットです: {DATASET_ID}")
SOURCE_DIR = f"/Volumes/{CATALOG}/raw/landing/{SOURCE_FOLDERS[DATASET_ID]}"
RAW_TABLE = f"{CATALOG}.raw.{DATASET_ID}"
MEASURE_PREFIXES = ("UNITS", "VALUE_IN_", "RATE_IN_", "ASP_IN_")
METADATA_COLUMNS = ("_source_file", "_loaded_at")
FILL_VALUE = "n.a."
print(f"データセット: {DATASET_ID} / 読み込み元: {SOURCE_DIR} / 保存先: {RAW_TABLE}")

# COMMAND ----------

# フォルダ内のExcelが1つだけか確認します（2つあるとどちらを使うか決められないため）。
files = [f.path for f in dbutils.fs.ls(SOURCE_DIR) if f.name.lower().endswith(".xlsx")]
if len(files) != 1:
    raise ValueError(f"{SOURCE_DIR} にはExcelを1つだけ置いてください（見つかったファイル: {files}）")
source_file = files[0]
print(source_file)

# COMMAND ----------

from functools import reduce

from pyspark.sql import functions as F
from pyspark.sql.types import NumericType, StringType


def fill_text_blanks(df):
    """文字列の列の NULL・空白だけの値を n.a. にします。"""
    return df.select([
        F.when(F.trim(F.col(f"`{c}`")) == "", F.lit(FILL_VALUE)).otherwise(F.coalesce(F.col(f"`{c}`"), F.lit(FILL_VALUE))).alias(c)
        if isinstance(t, StringType) and c not in METADATA_COLUMNS else F.col(f"`{c}`")
        for c, t in ((field.name, field.dataType) for field in df.schema.fields)
    ])


def as_text(column):
    """数値を文字列にそろえます。整数の値は 2024.0 ではなく 2024 にします。"""
    number = column.cast("double")
    return F.when(number == F.floor(number), number.cast("bigint").cast("string")).otherwise(column.cast("string"))


def align_types(existing, new):
    """前回と今回で列の型が違う場合に、両方を同じ型にそろえます。"""
    old_types = {f.name: f.dataType for f in existing.schema.fields}
    for field in new.schema.fields:
        old_type = old_types.get(field.name)
        if old_type is None or old_type == field.dataType:
            continue
        if isinstance(old_type, NumericType) and isinstance(field.dataType, NumericType):
            target = lambda c: F.col(f"`{c}`").cast("double")
        else:
            target = lambda c: as_text(F.col(f"`{c}`"))
        print(f"型が前回と異なるためそろえます: {field.name}（前回 {old_type.simpleString()} / 今回 {field.dataType.simpleString()}）")
        existing = existing.withColumn(field.name, target(field.name))
        new = new.withColumn(field.name, target(field.name))
    return existing, new


def validate_weekly_columns(df, source):
    required = {"WEEK", "YEARWEEK", "PRODUCTGROUP"}
    missing = sorted(required - set(df.columns))
    if missing:
        raise ValueError(f"{source} に週次データの必須列がありません: {', '.join(missing)}")
    invalid = df.where(F.expr(
        "TRY_CAST(`WEEK` AS BIGINT) IS NULL OR TRY_CAST(`YEARWEEK` AS BIGINT) IS NULL "
        "OR TRY_CAST(`WEEK` AS DOUBLE) <> TRY_CAST(`WEEK` AS BIGINT) "
        "OR TRY_CAST(`YEARWEEK` AS DOUBLE) <> TRY_CAST(`YEARWEEK` AS BIGINT)"
    )).limit(1).count()
    if invalid:
        raise ValueError(f"{source} に週番号を整数に変換できない行があります。")


new = (
    spark.read.format("excel")
    .option("headerRows", 1)
    .load(source_file)
    .withColumn("_source_file", F.lit(source_file))
    .withColumn("_loaded_at", F.current_timestamp())
)
if DATASET_ID == "tv_weekly":
    validate_weekly_columns(new, "Excel")
new = fill_text_blanks(new).dropDuplicates([c for c in new.columns if c not in METADATA_COLUMNS])

key_columns = [c for c in new.columns if c not in METADATA_COLUMNS and not c.startswith(MEASURE_PREFIXES)]
print(f"重複判定のキー（{len(key_columns)}列）: {key_columns}")

duplicated = new.groupBy([F.col(f"`{c}`") for c in key_columns]).count().where("count > 1").count()
if duplicated:
    raise ValueError(f"Excelの中に、キーが同じで集計値が異なる行が {duplicated:,} 組あります。どちらを使うか決められないため中止します。")

# COMMAND ----------

# 列の変化を検知します（Rawとの比較・ナレッジ未登録の列）。取り込みは止めずに表示だけします。
excel_columns = [c for c in new.columns if c not in METADATA_COLUMNS]
if spark.catalog.tableExists(RAW_TABLE):
    raw_columns = [c for c in spark.table(RAW_TABLE).columns if c not in METADATA_COLUMNS]
    added = [c for c in excel_columns if c not in raw_columns]
    removed = [c for c in raw_columns if c not in excel_columns]
    print(f"Excelで増えた列: {added or 'なし'}")
    print(f"Excelから無くなった列: {removed or 'なし'}（Rawには残り、今回の行は空欄になります）")

registered = {r.column_name for r in spark.sql(
    f"SELECT column_name FROM {CATALOG}.knowledge.ai_view_columns WHERE dataset_id = '{DATASET_ID}'"
).collect()}
unregistered = [c for c in excel_columns if c not in registered]
print(f"ナレッジ未登録の列: {unregistered or 'なし'}（AIビューには出ません。必要なら ai_view_columns に追加）")

# COMMAND ----------

if spark.catalog.tableExists(RAW_TABLE):
    existing = spark.table(RAW_TABLE)
    if DATASET_ID == "tv_weekly":
        validate_weekly_columns(existing, "既存Rawテーブル")
    existing, new = align_types(existing, new)
    # 増えた列は既存行に値が無いため、前回と今回の両方にあるキー列だけで照合します。
    match_columns = [c for c in key_columns if c in existing.columns]
    # NULL同士も同じ値とみなして、今回のファイルと同じキーの既存行を除きます。
    new_keys = new.select([F.col(f"`{c}`").alias(f"_key_{i}") for i, c in enumerate(match_columns)]).distinct()
    match = reduce(
        lambda left, right: left & right,
        [F.col(f"`{c}`").eqNullSafe(F.col(f"_key_{i}")) for i, c in enumerate(match_columns)],
    )
    kept = existing.join(new_keys, match, "left_anti")
    result = fill_text_blanks(kept.unionByName(new, allowMissingColumns=True))
    existing_count, kept_count = existing.count(), kept.count()
else:
    result = new
    existing_count = kept_count = 0

new_count = new.count()
result.write.mode("overwrite").option("overwriteSchema", "true").saveAsTable(RAW_TABLE)

# COMMAND ----------

raw = spark.table(RAW_TABLE)
print(f"取り込み前: {existing_count:,} 行")
print(f"今回のファイル: {new_count:,} 行（うち既存行の置き換え: {existing_count - kept_count:,} 行）")
print(f"取り込み後: {raw.count():,} 行")
raw.printSchema()
display(raw.limit(10))
