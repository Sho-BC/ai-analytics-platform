# Databricks notebook source
# MAGIC %md
# MAGIC # 00_setup
# MAGIC 分析基盤のスキーマ、Volume、管理テーブルを作成します。何度実行しても既存データは消えません。
# MAGIC
# MAGIC | スキーマ | 用途 |
# MAGIC |---|---|
# MAGIC | `raw` | 最新版Rawテーブル（全列を文字列で保持）と、Excelを置く `landing` Volume |
# MAGIC | `ai` | AIが参照するView |
# MAGIC | `knowledge` | AIが参照するデータ・分析ナレッジ |
# MAGIC | `ops` | データセット定義、取り込み履歴、構造の変化、AI用カラム設定 |
# MAGIC
# MAGIC - `landing_storage_url` に `abfss://<コンテナー>@<ストレージ>.dfs.core.windows.net/<パス>` を指定すると、ADLSを参照する外部Volumeを作ります。
# MAGIC   事前にExternal Locationの登録が必要です。空欄なら動作確認用の管理Volumeを作ります。
# MAGIC - カタログは事前にCatalog画面で作成しておいてください。

# COMMAND ----------

dbutils.widgets.text("catalog", "hemk_ai_platform", "カタログ")
dbutils.widgets.text("landing_storage_url", "", "Raw置き場のADLSパス（任意）")

catalog = dbutils.widgets.get("catalog").strip()
landing_storage_url = dbutils.widgets.get("landing_storage_url").strip()

if not catalog:
    raise ValueError("catalog を指定してください。")

# COMMAND ----------

import os
import sys

sys.path.insert(0, os.getcwd())
from pipeline_utils import quote_identifier, quote_name, sql_string

spark.sql(f"USE CATALOG {quote_identifier(catalog)}")
for schema, comment in (
    ("raw", "最新版Rawデータ（加工なし）"),
    ("ai", "AI・アプリが参照する分析用View"),
    ("knowledge", "AIが参照するデータ・分析ナレッジ"),
    ("ops", "パイプラインの設定と実行履歴"),
):
    spark.sql(f"CREATE SCHEMA IF NOT EXISTS {quote_name(catalog, schema)} COMMENT {sql_string(comment)}")

landing = quote_name(catalog, "raw", "landing")
if landing_storage_url:
    spark.sql(
        f"CREATE EXTERNAL VOLUME IF NOT EXISTS {landing} LOCATION {sql_string(landing_storage_url)} "
        "COMMENT 'Blob/ADLS上の最新版Rawファイル'"
    )
else:
    spark.sql(f"CREATE VOLUME IF NOT EXISTS {landing} COMMENT '動作確認用のRawファイル置き場'")
spark.sql(f"CREATE VOLUME IF NOT EXISTS {quote_name(catalog, 'ops', 'staging')} COMMENT '取り込み処理の一時ファイル'")

# COMMAND ----------

ops = quote_name(catalog, "ops")

spark.sql(f"""
CREATE TABLE IF NOT EXISTS {ops}.raw_datasets (
  dataset_id STRING NOT NULL COMMENT 'データセットID（例: tv_monthly）',
  product STRING COMMENT '商品',
  granularity STRING COMMENT '粒度（monthly / weekly）',
  source_dir STRING NOT NULL COMMENT 'landing Volume内のフォルダ（例: TV/Monthly）。最新版のファイルを1つだけ置く',
  sheet_name STRING COMMENT '読み込むシート名。NULLなら先頭シート',
  raw_table STRING NOT NULL COMMENT 'rawスキーマのテーブル名',
  ai_view STRING NOT NULL COMMENT 'aiスキーマのView名',
  period_column STRING COMMENT '期間の列（YYYYMM / YYYYWW）',
  period_type STRING NOT NULL COMMENT '期間列の形式。month = YYYYMM / week = YYYYWW',
  description STRING COMMENT 'AI用Viewの説明',
  enabled BOOLEAN NOT NULL
) COMMENT '取り込み対象のデータセット'
""")

spark.sql(f"""
CREATE TABLE IF NOT EXISTS {ops}.raw_load_log (
  load_id STRING NOT NULL,
  dataset_id STRING NOT NULL,
  status STRING NOT NULL COMMENT 'succeeded / skipped / failed',
  source_file STRING,
  source_modified_at TIMESTAMP,
  source_size BIGINT,
  source_sha256 STRING,
  sheet_name STRING,
  columns ARRAY<STRING>,
  column_types MAP<STRING, STRING> COMMENT 'Excelセルの値の種類（number / text など）',
  row_count BIGINT,
  period_min STRING,
  period_max STRING,
  missing_periods ARRAY<STRING>,
  raw_table_version BIGINT,
  message STRING,
  started_at TIMESTAMP NOT NULL,
  finished_at TIMESTAMP
) COMMENT 'Raw取り込みの実行履歴'
""")

spark.sql(f"""
CREATE TABLE IF NOT EXISTS {ops}.raw_schema_changes (
  load_id STRING NOT NULL,
  dataset_id STRING NOT NULL,
  change_type STRING NOT NULL,
  column_name STRING,
  previous_value STRING,
  current_value STRING,
  detected_at TIMESTAMP NOT NULL
) COMMENT '前回取り込みからのRawの変化（記録のみ。ナレッジは自動更新しない）'
""")

spark.sql(f"""
CREATE TABLE IF NOT EXISTS {ops}.ai_view_columns (
  dataset_id STRING NOT NULL,
  ordinal INT NOT NULL COMMENT 'View内の並び順',
  source_column STRING NOT NULL COMMENT 'Rawの列名',
  target_column STRING NOT NULL COMMENT 'AI用Viewの列名',
  data_type STRING NOT NULL COMMENT 'STRING / INT / BIGINT / DOUBLE / DECIMAL(p,s) / BOOLEAN / DATE / TIMESTAMP',
  description STRING COMMENT 'AI向けの列の説明',
  status STRING NOT NULL COMMENT 'draft / published。Viewにはpublishedだけを使う',
  updated_at TIMESTAMP NOT NULL,
  updated_by STRING
) COMMENT 'AI用Viewのカラム設定（管理画面から更新予定）'
""")

spark.sql(f"""
CREATE TABLE IF NOT EXISTS {ops}.ai_view_builds (
  build_id STRING NOT NULL,
  dataset_id STRING NOT NULL,
  status STRING NOT NULL COMMENT 'succeeded / failed',
  view_name STRING,
  mapping_fingerprint STRING,
  column_count INT,
  message STRING,
  built_at TIMESTAMP NOT NULL
) COMMENT 'AI用Viewの生成履歴'
""")

# COMMAND ----------

# MAGIC %md
# MAGIC 初期データセットを登録します。既に登録済みのデータセットは変更しません。

# COMMAND ----------

spark.sql(f"""
MERGE INTO {ops}.raw_datasets AS target
USING (
  SELECT * FROM VALUES
    ('tv_monthly', 'TV', 'monthly', 'TV/Monthly', CAST(NULL AS STRING), 'tv_monthly', 'tv_monthly',
     'YEARMONTH', 'month', 'TV市場の月次販売実績', true),
    ('tv_weekly', 'TV', 'weekly', 'TV/Weekly', CAST(NULL AS STRING), 'tv_weekly', 'tv_weekly',
     'YEARWEEK', 'week', 'TV市場の週次販売実績（月次実績を週に按分）', true)
  AS source(dataset_id, product, granularity, source_dir, sheet_name, raw_table, ai_view,
            period_column, period_type, description, enabled)
) AS source
ON target.dataset_id = source.dataset_id
WHEN NOT MATCHED THEN INSERT *
""")

display(spark.table(f"{ops}.raw_datasets"))
print(f"Excelの置き場所: /Volumes/{catalog}/raw/landing/<source_dir>/<ファイル>.xlsx（最新版を1つだけ）")
