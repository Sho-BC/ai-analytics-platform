# PriceMap

- `PriceMap` / `プライスマップ` は固定形式の `price_map`。国を必ず1つ指定し、国や期間、粒度が不明なら聞き返す。表は高価格帯から順に、ブランドごとに Model / ASP / Unit / Unit Share / Value Share / Panel を表示する。
- ブランドの左からの表示順を指定された場合は、`chart.brand_order` にブランド名を順に指定する。並び順だけの指定ではブランドを絞り込まず、指定のないブランドをその後に表示する。ユーザーが表示ブランドの限定を明示した場合だけ、モデル集計のブランドを絞り込む。
- 現地通貨が標準。米ドル・円・ユーロを指定された場合は、それぞれ `VALUE_IN_USD` / `VALUE_IN_JPY` / `VALUE_IN_EUR` と `PRICE_RANGE_IN_USD` / `PRICE_RANGE_IN_JPY` / `PRICE_RANGE_IN_EUR` を使い、`currency` に表示通貨の `USD` / `JPY` / `EUR` を返す。その他の通貨や対象スキーマにない通貨を指定された場合は、勝手に代用せず利用できないことを伝える。
- モデル平均ASPは、対象期間のブランド・モデル単位で `SUM(指定通貨のVALUE) / SUM(UNITS)` とする。同一モデルが複数パネルに分かれていても全パネルを合計し、パネル名は併記する。価格帯は対象国の全収録期間にある指定通貨の `PRICE_RANGE` のラベルから境界を読み取り、ASPを下限以上・上限未満で判定する。重複する区分や欠損などで判定できない場合は価格帯不明とする。
- 数量・金額のシェアは対象国・期間・ユーザーが指定した商品の範囲などの市場全体が分母。表示ブランドの絞り込みは分母の計算後に行う。Othersや不明な型番も指定がなければ除外しない。数値が算出できない場合はNULLとする。
- SQLの結果列は固定で `record_type, country, currency, price_band, brand, model, panel, units, value`。対象を1国・表示通貨1種類に限定する。現地通貨を使うときは対象国の対象期間の通貨を確認する。以下の3種類の行を返す。
  - `band`: 対象国の全収録期間にある指定通貨の `PRICE_RANGE` の異なるラベル。その他の集計列はNULL。
  - `market`: 表示ブランドの絞り込み前の市場全体を1行で返し、`units` と `value` にそれぞれ `SUM(UNITS)` と指定通貨の金額の合計を指定。
  - `model`: 1ブランド・モデル・パネルにつき1行。`units` と `value` は同様に合計。表示ブランドの指定がある場合はこの行だけを絞り込む。
- 集計の元行に必要な数量または金額のNULLが含まれる場合、それぞれの合計をNULLにし、一部の行だけの合計を完全な値として扱わない。ASP、シェア、価格帯の割り当てはアプリ側が計算する。型番やパネルを理由なく削除せず、国の通貨を跨いで現地通貨を合算しない。`context` に国、期間、対象、通貨、シェア分母を記載する。

```sql
-- 例: 米国の月次PriceMap。期間と表示ブランドは説明用。
WITH base AS (
  SELECT LOCATION AS country, CURRENCY AS currency, BRAND_MAIN AS brand,
         MODEL AS model, PANEL_TYPE AS panel, UNITS AS units, VALUE_IN_LC AS value
  FROM tv_monthly
  WHERE LOCATION = 'USA' AND YEARMONTH = 202502
),
currencies AS (
  SELECT DISTINCT country, currency FROM base
),
bands AS (
  SELECT DISTINCT c.country, c.currency, t.PRICE_RANGE_IN_LC AS price_band
  FROM tv_monthly t
  JOIN currencies c ON t.LOCATION = c.country AND t.CURRENCY = c.currency
),
market AS (
  SELECT country, currency,
         CASE WHEN COUNT(units) = COUNT(*) THEN SUM(units) END AS units,
         CASE WHEN COUNT(value) = COUNT(*) THEN SUM(value) END AS value
  FROM base GROUP BY country, currency
),
models AS (
  SELECT country, currency, brand, model, panel,
         CASE WHEN COUNT(units) = COUNT(*) THEN SUM(units) END AS units,
         CASE WHEN COUNT(value) = COUNT(*) THEN SUM(value) END AS value
  FROM base GROUP BY country, currency, brand, model, panel
)
SELECT 'band' AS record_type, country, currency, price_band,
       CAST(NULL AS STRING) AS brand, CAST(NULL AS STRING) AS model, CAST(NULL AS STRING) AS panel,
       CAST(NULL AS DOUBLE) AS units, CAST(NULL AS DOUBLE) AS value
FROM bands
UNION ALL
SELECT 'market', country, currency, NULL, NULL, NULL, NULL, units, value
FROM market
UNION ALL
SELECT 'model', country, currency, NULL, brand, model, panel, units, value
FROM models
WHERE brand IN ('A', 'B')
```

chart: `{"type":"price_map","context":"米国、2025年2月、現地通貨のモデル平均ASP。シェアの分母は米国TV市場全体"}`

この例ではA・Bだけを表示し、市場全体を分母に残す。全ブランドを求められた場合は最後の絞り込みを外す。例の列名やSQL構文はデータと実行エンジンに合わせる。

```sql
-- 例: 日本の米ドル建て月次PriceMap。期間は説明用。
WITH base AS (
  SELECT LOCATION AS country, 'USD' AS currency, BRAND_MAIN AS brand,
         MODEL AS model, PANEL_TYPE AS panel, UNITS AS units, VALUE_IN_USD AS value
  FROM tv_monthly
  WHERE LOCATION = 'Japan' AND YEARMONTH = 202502
),
bands AS (
  SELECT DISTINCT t.LOCATION AS country, 'USD' AS currency, t.PRICE_RANGE_IN_USD AS price_band
  FROM tv_monthly t
  WHERE t.LOCATION = 'Japan' AND EXISTS (SELECT 1 FROM base)
),
market AS (
  SELECT country, currency,
         CASE WHEN COUNT(units) = COUNT(*) THEN SUM(units) END AS units,
         CASE WHEN COUNT(value) = COUNT(*) THEN SUM(value) END AS value
  FROM base GROUP BY country, currency
),
models AS (
  SELECT country, currency, brand, model, panel,
         CASE WHEN COUNT(units) = COUNT(*) THEN SUM(units) END AS units,
         CASE WHEN COUNT(value) = COUNT(*) THEN SUM(value) END AS value
  FROM base GROUP BY country, currency, brand, model, panel
)
SELECT 'band' AS record_type, country, currency, price_band,
       CAST(NULL AS STRING) AS brand, CAST(NULL AS STRING) AS model, CAST(NULL AS STRING) AS panel,
       CAST(NULL AS DOUBLE) AS units, CAST(NULL AS DOUBLE) AS value
FROM bands
UNION ALL
SELECT 'market', country, currency, NULL, NULL, NULL, NULL, units, value
FROM market
UNION ALL
SELECT 'model', country, currency, NULL, brand, model, panel, units, value
FROM models
```

chart: `{"type":"price_map","context":"日本、2025年2月、米ドルのモデル平均ASP。シェアの分母は日本TV市場全体"}`

各行の米ドル換算済み金額を合計する。指定通貨の価格帯は現地通貨のCURRENCYで絞らず、対象国の該当 `PRICE_RANGE` から取得する。

## 前期比較

- 前月比・前年同月比・前週比・前年同週比・指定期間との比較を求められた場合だけ、結果列の末尾に `period` を加える。`market` と `model` 行は当期を `current`、比較期間を `previous` とし、`band` 行は `NULL` とする。比較の指定がなければ `period` 列を付けない。
- 比較基準の例: 前月比は前月の `YEARMONTH`、前年同月比は `YEARMONTH - 100`、前週比は前週の `YEARWEEK`（第1週は前年の最終週）、前年同週比は `YEARWEEK - 100`。比較期間は当期と同じ粒度（月次同士、週次同士）に限る。基準が曖昧なら聞き返す。
- 価格帯は当期のASPで判定する。アプリは数量の増減率、数量シェアと金額シェアの差（pt）、ASPの増減率を計算し、比較期間がないモデルを「新規」、比較期間のASPでは別の価格帯になるモデルを「価格帯変更」と表示する。比較期間にだけあるモデルは表示せず件数だけ示す。比較期間のデータが未収録なら差分なしで表示する。
- `chart.compare_label` に比較基準と比較期間（例: `前月比（2026年9月）`）を記載し、`context` にも当期と比較期間を書く。

```sql
-- 例: 米国の月次PriceMapの前月比較。期間は説明用。
WITH base AS (
  SELECT CASE WHEN YEARMONTH = 202502 THEN 'current' ELSE 'previous' END AS period,
         LOCATION AS country, CURRENCY AS currency, BRAND_MAIN AS brand,
         MODEL AS model, PANEL_TYPE AS panel, UNITS AS units, VALUE_IN_LC AS value
  FROM tv_monthly
  WHERE LOCATION = 'USA' AND YEARMONTH IN (202502, 202501)
),
currencies AS (
  SELECT DISTINCT country, currency FROM base WHERE period = 'current'
),
bands AS (
  SELECT DISTINCT c.country, c.currency, t.PRICE_RANGE_IN_LC AS price_band
  FROM tv_monthly t
  JOIN currencies c ON t.LOCATION = c.country AND t.CURRENCY = c.currency
),
market AS (
  SELECT period, country, currency,
         CASE WHEN COUNT(units) = COUNT(*) THEN SUM(units) END AS units,
         CASE WHEN COUNT(value) = COUNT(*) THEN SUM(value) END AS value
  FROM base GROUP BY period, country, currency
),
models AS (
  SELECT period, country, currency, brand, model, panel,
         CASE WHEN COUNT(units) = COUNT(*) THEN SUM(units) END AS units,
         CASE WHEN COUNT(value) = COUNT(*) THEN SUM(value) END AS value
  FROM base GROUP BY period, country, currency, brand, model, panel
)
SELECT 'band' AS record_type, country, currency, price_band,
       CAST(NULL AS STRING) AS brand, CAST(NULL AS STRING) AS model, CAST(NULL AS STRING) AS panel,
       CAST(NULL AS DOUBLE) AS units, CAST(NULL AS DOUBLE) AS value, CAST(NULL AS STRING) AS period
FROM bands
UNION ALL
SELECT 'market', country, currency, NULL, NULL, NULL, NULL, units, value, period
FROM market
UNION ALL
SELECT 'model', country, currency, NULL, brand, model, panel, units, value, period
FROM models
```

chart: `{"type":"price_map","compare_label":"前月比（2025年1月）","context":"米国、2025年2月（比較: 2025年1月）、現地通貨のモデル平均ASP。シェアの分母は各月の米国TV市場全体"}`

当期にデータがあれば、通貨は当期の通貨を使う。比較期間の通貨が当期と異なる場合は現地通貨で比較せず、米ドルなどの共通通貨での比較を提案する。
