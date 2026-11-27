# Databricks notebook source
# MAGIC %md
# MAGIC # 01_prepare_csv_replacement
# MAGIC
# MAGIC 月次または週次のCSVを一時テーブルに取り込み、Raw全件入れ替えの候補を作ります。
# MAGIC このNotebookはRawテーブルを更新しません。確認後、表示されたSQLを別途実行します。
# MAGIC
# MAGIC - CSVは1行目がヘッダー、カンマ区切り、二重引用符で囲む形式を想定します。
# MAGIC - 準備から反映まで、他のRaw更新とAIビューの列設定・マスタの変更を止めてください。
# MAGIC - 文字コードの自動判別が曖昧な場合は、ファイルの作成元に確認して指定します。
# MAGIC - 一時テーブルを作るため、RawスキーマのCREATE TABLE権限が必要です。

# COMMAND ----------

dbutils.widgets.dropdown("dataset_id", "未選択", ["未選択", "tv_monthly", "tv_weekly"], "データセット")
dbutils.widgets.text("csv_path", "", "CSVファイルの完全なパス")
dbutils.widgets.dropdown("encoding", "auto", ["auto", "UTF-8", "CP932"], "文字コード")

# COMMAND ----------

import codecs
import os
import posixpath
import re
import uuid


CATALOG = "dbw_gfkpoc_prod_jpe"
DATASET_ID = dbutils.widgets.get("dataset_id").strip()
CSV_PATH = dbutils.widgets.get("csv_path").strip()
REQUESTED_ENCODING = dbutils.widgets.get("encoding").strip()
SOURCE_FOLDERS = {"tv_monthly": "TV/Monthly", "tv_weekly": "TV/Weekly"}
if DATASET_ID not in SOURCE_FOLDERS:
    raise ValueError("dataset_id で tv_monthly または tv_weekly を選択してください。")
SOURCE_DIR = f"/Volumes/{CATALOG}/raw/landing/{SOURCE_FOLDERS[DATASET_ID]}"
if (
    not CSV_PATH
    or posixpath.dirname(posixpath.normpath(CSV_PATH)) != SOURCE_DIR
    or not CSV_PATH.lower().endswith(".csv")
):
    raise ValueError(f"{SOURCE_DIR} 直下にあるCSVファイルの完全なパスを指定してください。")
if REQUESTED_ENCODING not in {"auto", "UTF-8", "CP932"}:
    raise ValueError(f"未対応の文字コードです: {REQUESTED_ENCODING}")

RAW_TABLE = f"{CATALOG}.raw.{DATASET_ID}"
COLUMN_SETTINGS = f"{CATALOG}.knowledge.ai_view_columns"
PRICE_TIER_MASTER = f"{CATALOG}.master.price_tier_threshold"
SALES_COMPANY_MASTER = f"{CATALOG}.master.location_sales_company"
suffix = uuid.uuid4().hex[:12]
INPUT_TABLE = f"{CATALOG}.raw.csv_input_{DATASET_ID}_{suffix}"
READY_TABLE = f"{CATALOG}.raw.csv_ready_{DATASET_ID}_{suffix}"
METADATA_COLUMNS = {"_source_file", "_loaded_at"}
MEASURE_PREFIXES = ("UNITS", "VALUE_IN_", "RATE_IN_", "ASP_IN_")
# 実データは旧Excelから推定したDECIMALの桁数に収まらず、DISPLAY_SIZEには「77+」もあるため型を変えます。
STRING_COLUMNS = {"DISPLAY_SIZE"}

print(f"データセット: {DATASET_ID}")
print(f"CSV: {CSV_PATH}")
print(f"更新対象: {RAW_TABLE}（このNotebookでは更新しません）")

# COMMAND ----------

def detect_encoding(stream, requested, chunk_size=4 * 1024 * 1024):
    if requested not in {"auto", "UTF-8", "CP932"}:
        raise ValueError(f"未対応の文字コードです: {requested}")
    candidates = ("UTF-8", "CP932") if requested == "auto" else (requested,)
    decoders = {
        name: codecs.getincrementaldecoder("utf-8-sig" if name == "UTF-8" else "cp932")("strict")
        for name in candidates
    }
    prefix = b""
    ascii_only = True
    for chunk in iter(lambda: stream.read(chunk_size), b""):
        if len(prefix) < 3:
            prefix += chunk[:3 - len(prefix)]
        ascii_only = ascii_only and chunk.isascii()
        for name, decoder in list(decoders.items()):
            try:
                decoder.decode(chunk)
            except UnicodeDecodeError:
                del decoders[name]
    for name, decoder in list(decoders.items()):
        try:
            decoder.decode(b"", final=True)
        except UnicodeDecodeError:
            del decoders[name]

    if requested != "auto":
        if requested not in decoders:
            raise ValueError(f"CSVを {requested} で読み取れません。文字コードを確認してください。")
        return requested
    if prefix == b"\xef\xbb\xbf" and "UTF-8" in decoders:
        return "UTF-8"
    if len(decoders) == 1:
        return next(iter(decoders))
    if len(decoders) == 2 and ascii_only:
        return "UTF-8"
    if not decoders:
        raise ValueError("CSVをUTF-8またはCP932として読み取れません。文字コードを確認してください。")
    raise ValueError("UTF-8とCP932の両方で読み取れるため文字コードを特定できません。作成元に確認して指定してください。")


def file_signature(path):
    stat = os.stat(path)
    return stat.st_size, stat.st_mtime_ns


original_file_signature = file_signature(CSV_PATH)
with open(CSV_PATH, "rb") as source:
    ENCODING = detect_encoding(source, REQUESTED_ENCODING)
if file_signature(CSV_PATH) != original_file_signature:
    raise ValueError("文字コードの確認中にCSVが変更されました。最初からやり直してください。")
print(f"文字コード: {ENCODING} / ファイルサイズ: {original_file_signature[0]:,} bytes")

# COMMAND ----------

def target_type(name, raw_type):
    if name.startswith(MEASURE_PREFIXES):
        return "DOUBLE"
    if name in STRING_COLUMNS:
        return "STRING"
    return raw_type


def sql_name(name):
    return "`" + name.replace("`", "``") + "`"


def sql_text(value):
    return "'" + value.replace("\\", "\\\\").replace("'", "\\'") + "'"


def value_expression(name, raw_type):
    column = sql_name(name)
    raw_type = raw_type.upper()
    if raw_type == "STRING":
        return f"CASE WHEN {column} IS NULL OR TRIM({column}) = '' THEN 'n.a.' ELSE {column} END"
    if raw_type in {"TINYINT", "SMALLINT", "INT", "BIGINT"}:
        value = f"TRIM({column})"
        return (
            f"CASE WHEN REGEXP_EXTRACT({value}, '^[+-]?[0-9]+([.]0+)?$', 0) <> '' "
            f"THEN TRY_CAST(REGEXP_REPLACE({value}, '[.]0+$', '') AS {raw_type}) END"
        )
    decimal = re.fullmatch(r"DECIMAL\((\d{1,2}),(\d{1,2})\)", raw_type)
    if decimal:
        precision, scale = map(int, decimal.groups())
        if not 0 <= scale <= precision <= 38:
            raise ValueError(f"{name}: 使えないRawの型です: {raw_type}")
        value = f"TRIM({column})"
        fraction = f"REGEXP_REPLACE(REGEXP_EXTRACT({value}, '[.]([0-9]+)$', 1), '0+$', '')"
        return (
            f"CASE WHEN REGEXP_EXTRACT({value}, '^[+-]?([0-9]+([.][0-9]*)?|[.][0-9]+)$', 0) <> '' "
            f"AND LENGTH({fraction}) <= {scale} THEN TRY_CAST({value} AS {raw_type}) END"
        )
    if raw_type in {"FLOAT", "DOUBLE", "BOOLEAN", "DATE", "TIMESTAMP", "TIMESTAMP_NTZ"}:
        return f"TRY_CAST(TRIM({column}) AS {raw_type})"
    raise ValueError(f"{name}: 対応していないRawの型です: {raw_type}")


def raw_cast_error(name, raw_type):
    if raw_type.upper() == "STRING":
        return None
    column = sql_name(name)
    value = value_expression(name, raw_type)
    invalid = f"({value}) IS NULL"
    if raw_type.upper() in {"FLOAT", "DOUBLE"}:
        invalid += f" OR ISNAN({value}) OR ABS({value}) = CAST('Infinity' AS DOUBLE)"
    if raw_type.upper() == "FLOAT":
        invalid += f" OR TRY_CAST(TRIM({column}) AS DOUBLE) <> CAST({value} AS DOUBLE)"
    return f"{column} IS NOT NULL AND TRIM({column}) <> '' AND ({invalid})"


def configured_cast_error(name, raw_type, configured_type):
    value = value_expression(name, raw_type)
    converted = f"TRY_CAST(({value}) AS {configured_type})"
    invalid = f"{converted} IS NULL"
    if configured_type in {"INT", "BIGINT"}:
        invalid += f" OR TRY_CAST(({value}) AS DOUBLE) <> CAST({converted} AS DOUBLE)"
        if raw_type.upper() == "STRING":
            invalid += f" OR REGEXP_EXTRACT(TRIM({value}), '^[+-]?[0-9]+$', 0) = ''"
    if configured_type in {"DOUBLE", "FLOAT"}:
        invalid += f" OR ISNAN({converted}) OR ABS({converted}) = CAST('Infinity' AS DOUBLE)"
    if configured_type.startswith("DECIMAL("):
        invalid += f" OR ({value_expression(name, configured_type)}) IS NULL"
    return f"({value}) IS NOT NULL AND ({invalid})"


def stage_query(stage_table, input_table, fields, source_path):
    selections = []
    for name, raw_type in fields:
        if name == "_source_file":
            value = sql_text(source_path)
        elif name == "_loaded_at":
            value = "CAST(current_timestamp() AS TIMESTAMP)"
        else:
            value = value_expression(name, raw_type)
        selections.append(f"{value} AS {sql_name(name)}")
    # The CSV is detail-level: identical rows are separate sales records, so keep every row.
    return f"CREATE TABLE {stage_table} AS SELECT " + ", ".join(selections) + f" FROM {input_table}"


def count_errors(checks, input_table):
    if not checks:
        return {}
    expressions = [
        f"SUM(CASE WHEN {condition} THEN 1 ELSE 0 END) AS `check_{i}`"
        for i, (_, condition) in enumerate(checks)
    ]
    counts = spark.sql(f"SELECT {', '.join(expressions)} FROM {input_table}").first().asDict()
    return {name: counts[f"check_{i}"] for i, (name, _) in enumerate(checks) if counts[f"check_{i}"]}


def latest_version(table):
    return spark.sql(f"DESCRIBE HISTORY {table} LIMIT 1").first()["version"]


raw_detail = spark.sql(f"DESCRIBE DETAIL {RAW_TABLE}").first()
if raw_detail["format"].lower() != "delta":
    raise ValueError(f"{RAW_TABLE} はDeltaテーブルではありません。")
raw_version = latest_version(RAW_TABLE)
raw = spark.table(RAW_TABLE)
fields = [(field.name, field.dataType.simpleString().upper()) for field in raw.schema.fields]
raw_types = dict(fields)
if raw_types.get("_source_file") != "STRING" or raw_types.get("_loaded_at") != "TIMESTAMP":
    raise ValueError(f"{RAW_TABLE} の取込元・取込日時の列が想定と異なります。")
target_fields = [(name, target_type(name, data_type)) for name, data_type in fields]
target_types = dict(target_fields)
data_fields = [(name, data_type) for name, data_type in target_fields if name not in METADATA_COLUMNS]
required = {"AREA", "LOCATION", "CURRENCY", "MODEL", "ASP_IN_LC", "ASP_IN_USD", "YEARMONTH", "UNITS"}
if DATASET_ID == "tv_weekly":
    required |= {"WEEK", "YEARWEEK", "PRODUCTGROUP"}
missing = sorted(required - set(raw_types))
if missing:
    raise ValueError(f"{RAW_TABLE} に必要な列がありません: {missing}")
for name in ("AREA", "LOCATION", "CURRENCY", "MODEL"):
    if raw_types[name] != "STRING":
        raise ValueError(f"{RAW_TABLE}.{name} はSTRING型である必要があります: {raw_types[name]}")
for name, data_type in data_fields:
    value_expression(name, data_type)

settings = spark.sql(
    f"SELECT column_name, data_type FROM {COLUMN_SETTINGS} "
    f"WHERE dataset_id = {sql_text(DATASET_ID)} AND enabled"
).collect()
configured = [(row["column_name"].strip(), re.sub(r"\s+", "", row["data_type"]).upper()) for row in settings]
if not configured:
    raise ValueError(f"{COLUMN_SETTINGS} に {DATASET_ID} の有効な列がありません。")
configured_names = [name for name, _ in configured]
if len(configured_names) != len(set(configured_names)):
    raise ValueError("AIビューの列設定に重複があります。")
if set(configured_names) & {"FSMC", "IS_BF", "IS_SP"}:
    raise ValueError("FSMC・IS_BF・IS_SPは自動付与列のため、列設定に登録できません。")
type_pattern = re.compile(r"STRING|INT|BIGINT|DOUBLE|BOOLEAN|DATE|TIMESTAMP|DECIMAL\(\d{1,2},\d{1,2}\)")
for name, data_type in configured:
    if name not in raw_types or name in METADATA_COLUMNS or not type_pattern.fullmatch(data_type):
        raise ValueError(f"AIビューの列設定を確認してください: {name} / {data_type}")
    if target_types[name] == "STRING" and data_type != "STRING":
        raise ValueError(f"先に列設定の {DATASET_ID}.{name} の型を STRING に変更してください（現在: {data_type}）。")

print(f"入れ替え前のRawバージョン: {raw_version}")
changed_types = {name: f"{raw_types[name]} → {data_type}" for name, data_type in target_fields if raw_types[name] != data_type}
print(f"Rawで型を変更する列: {changed_types or 'なし'}")

# COMMAND ----------

csv = (
    spark.read.format("csv")
    .option("header", "true")
    .option("inferSchema", "false")
    .option("mode", "FAILFAST")
    .option("encoding", "UTF-8" if ENCODING == "UTF-8" else "windows-31j")
    .option("quote", '"')
    .option("escape", '"')
    .option("multiLine", "true")
    .option("unescapedQuoteHandling", "RAISE_ERROR")
    .load(CSV_PATH)
)
csv_columns = csv.columns
expected_columns = [name for name, _ in data_fields]
missing = sorted(set(expected_columns) - set(csv_columns))
extra = sorted(set(csv_columns) - set(expected_columns))
if len(csv_columns) != len(set(csv_columns)) or missing or extra:
    raise ValueError(f"CSVとRawの列が一致しません。CSVにない列: {missing} / 余分な列: {extra}")

csv.writeTo(INPUT_TABLE).create()
print(f"CSVの一時テーブル: {INPUT_TABLE}")
if file_signature(CSV_PATH) != original_file_signature:
    raise ValueError("取込中にCSVが変更されました。一時テーブルを使わず最初からやり直してください。")
input_count = spark.table(INPUT_TABLE).count()
if input_count == 0:
    raise ValueError("CSVにデータ行がありません。Rawは更新していません。")

raw_checks = [(name, raw_cast_error(name, data_type)) for name, data_type in data_fields]
raw_errors = count_errors([(name, condition) for name, condition in raw_checks if condition], INPUT_TABLE)
if raw_errors:
    raise ValueError(f"Rawの型に変換できない、または値が失われるCSVの列と件数: {raw_errors}")

view_checks = list(configured)
for required_asp in ("ASP_IN_LC", "ASP_IN_USD"):
    if (required_asp, "DOUBLE") not in view_checks:
        view_checks.append((required_asp, "DOUBLE"))
view_errors = count_errors(
    [(f"{name} ({data_type})", configured_cast_error(name, target_types[name], data_type)) for name, data_type in view_checks],
    INPUT_TABLE,
)
if view_errors:
    raise ValueError(f"AIビューの型に変換できないCSVの列と件数: {view_errors}")

if DATASET_ID == "tv_weekly":
    week_checks = []
    for name in ("WEEK", "YEARWEEK"):
        value = value_expression(name, target_types[name])
        integer = f"TRY_CAST(({value}) AS BIGINT)"
        week_checks.append((name, f"({value}) IS NULL OR {integer} IS NULL OR TRY_CAST(({value}) AS DOUBLE) <> {integer}"))
    week_errors = count_errors(week_checks, INPUT_TABLE)
    if week_errors:
        raise ValueError(f"週番号がNULLまたは整数でない行があります: {week_errors}")

spark.sql(stage_query(READY_TABLE, INPUT_TABLE, target_fields, CSV_PATH))
print(f"検証中の候補テーブル: {READY_TABLE}")
ready = spark.table(READY_TABLE)
ready_types = {field.name: field.dataType.simpleString().upper() for field in ready.schema.fields}
if ready_types != target_types:
    raise ValueError(f"候補テーブルの型が想定と一致しません: 想定={target_types} / 候補={ready_types}")
ready_count = ready.count()
if ready_count != input_count:
    raise ValueError(f"候補の行数がCSVと一致しません: CSV={input_count:,} / 候補={ready_count:,}")
key_columns = [
    name for name, _ in data_fields if not name.startswith(MEASURE_PREFIXES)
]
if not key_columns:
    raise ValueError("重複判定に使えるキー列がありません。")
keys = ", ".join(sql_name(name) for name in key_columns)
duplicate_keys = spark.sql(
    f"SELECT COUNT(*) AS n FROM (SELECT 1 FROM {READY_TABLE} GROUP BY {keys} HAVING COUNT(*) > 1)"
).first()["n"]

# COMMAND ----------

bad_prices = spark.sql(f"""
SELECT LOCATION, COUNT(*) AS n
FROM {PRICE_TIER_MASTER}
GROUP BY LOCATION
HAVING LOCATION IS NULL OR COUNT(*) > 1
LIMIT 10
""").collect()
if bad_prices:
    raise ValueError(f"{PRICE_TIER_MASTER} の国がNULLまたは重複しています: {bad_prices}")
invalid_prices = spark.sql(f"""
SELECT LOCATION
FROM {PRICE_TIER_MASTER}
WHERE BF_CURRENCY IS NULL OR SP_CURRENCY IS NULL OR BF_MIN IS NULL OR SP_MIN IS NULL
   OR BF_MIN < 0 OR SP_MIN < 0
LIMIT 10
""").collect()
if invalid_prices:
    raise ValueError(f"{PRICE_TIER_MASTER} に不正な閾値があります: {invalid_prices}")
bad_companies = spark.sql(f"""
SELECT AREA, LOCATION, COUNT(*) AS n
FROM {SALES_COMPANY_MASTER}
GROUP BY AREA, LOCATION
HAVING AREA IS NULL OR LOCATION IS NULL OR COUNT(*) > 1
    OR SUM(CASE WHEN FSMC IS NULL THEN 1 ELSE 0 END) > 0
LIMIT 10
""").collect()
if bad_companies:
    raise ValueError(f"{SALES_COMPANY_MASTER} のキーまたは販社に不正があります: {bad_companies}")
currency_mismatches = spark.sql(f"""
SELECT DISTINCT s.LOCATION, s.CURRENCY, m.BF_CURRENCY, m.SP_CURRENCY
FROM {READY_TABLE} s
JOIN {PRICE_TIER_MASTER} m ON s.LOCATION = m.LOCATION
WHERE (m.BF_CURRENCY <> 'USD' AND COALESCE(m.BF_CURRENCY <> s.CURRENCY, TRUE))
   OR (m.SP_CURRENCY <> 'USD' AND COALESCE(m.SP_CURRENCY <> s.CURRENCY, TRUE))
LIMIT 10
""").collect()
if currency_mismatches:
    raise ValueError(f"Rawの通貨とBF/SPマスタの判定通貨が一致しません: {currency_mismatches}")

unmatched_company = spark.sql(f"""
SELECT s.AREA, s.LOCATION, COUNT(*) AS n
FROM {READY_TABLE} s
LEFT JOIN {SALES_COMPANY_MASTER} m ON s.AREA = m.AREA AND s.LOCATION = m.LOCATION
WHERE m.LOCATION IS NULL
GROUP BY s.AREA, s.LOCATION
ORDER BY n DESC, s.AREA, s.LOCATION
LIMIT 20
""").collect()
if unmatched_company:
    print(f"注意: 販社マスタにない地域・国はFSMCがNULLになります（最大20件）: {unmatched_company}")
unmatched_price = spark.sql(f"""
SELECT s.LOCATION, COUNT(*) AS n
FROM {READY_TABLE} s
LEFT JOIN {PRICE_TIER_MASTER} m ON s.LOCATION = m.LOCATION
WHERE m.LOCATION IS NULL
GROUP BY s.LOCATION
ORDER BY n DESC, s.LOCATION
LIMIT 20
""").collect()
if unmatched_price:
    print(f"注意: BF/SPマスタにない国は両フラグがfalseになります（最大20件）: {unmatched_price}")

if latest_version(RAW_TABLE) != raw_version:
    raise ValueError("準備中にRawが更新されました。候補を使わず最初からやり直してください。")
ready_version = latest_version(READY_TABLE)
period_column = "YEARWEEK" if DATASET_ID == "tv_weekly" else "YEARMONTH"
summary = spark.sql(f"""
SELECT MIN(TRY_CAST({sql_name(period_column)} AS BIGINT)) AS first_period,
       MAX(TRY_CAST({sql_name(period_column)} AS BIGINT)) AS last_period,
       SUM(TRY_CAST(UNITS AS DOUBLE)) AS total_units
FROM {READY_TABLE}
""").first()
print(f"CSVの行数: {input_count:,}")
print(f"反映候補の行数: {ready_count:,}")
print(f"集計値以外が同じで複数行ある組（明細データのため正常、全行を取り込みます）: {duplicate_keys:,}")
print(f"{period_column}: {summary['first_period']} ～ {summary['last_period']} / 台数合計: {summary['total_units']}")
print(f"Rawのバージョン: {raw_version} / 候補のバージョン: {ready_version}")
print("件数・期間・台数合計・上記の注意を確認し、反映直前に両テーブルのバージョンが変わっていないことを確認してください。")
print("CSVにない既存の期間・行はすべて削除され、Rawの列の型も候補に合わせて変わります。")
print("問題なければSQLエディタで次を実行してください（REPLACEは履歴と権限を保持します）。")
print(f"CREATE OR REPLACE TABLE {RAW_TABLE} AS SELECT * FROM {READY_TABLE};")
print(f"確認後に削除できる一時テーブル: {INPUT_TABLE}, {READY_TABLE}")
