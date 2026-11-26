# ヒットリスト

- `ヒットリスト` や売れ筋モデルのランキングは `hit_list`。国を必ず1つ指定する。国・期間・Monthly/Weeklyの粒度・数量か金額かが不明なら聞き返す。`rank_by` は販売数量なら `units`、売上金額なら `value`。`rank_limit` は指定がなければ10。期間ごとに順位を算出し、指定順位と同順位のモデルはすべて表示する。
- 固定表示は期間別の列、ブランド色、型番、販売数量、売上金額、数量・金額のシェア、ASP、パネル、解像度。各期間の市場合計と表示した上位モデルの合計も表示する。通貨は現地通貨が標準。米ドル・円・ユーロを指定された場合は、それぞれ `VALUE_IN_USD` / `VALUE_IN_JPY` / `VALUE_IN_EUR` を使い、`currency` に表示通貨の `USD` / `JPY` / `EUR` を返す。その他の通貨や対象スキーマにない通貨を指定された場合は、勝手に代用せず利用できないことを伝える。
- 分母は対象国・期間・商品などの対象条件を適用した市場全体。表示ブランドや型番を限定しても市場合計は絞り込む前に求める。`<Others>`、`<Tradebrand & Exclusive>`、`Suppressed` と型番不明はランキングから除外し、市場全体には含める。
- SQLの列は固定で `record_type, period, country, currency, brand, model, panel, resolution, units, value`。`period` は時系列順に並ぶ文字列（例: `2026-05`、週は `2026-W05`）。対象は1国・1通貨。
  - `market` 行: 各期間に1行、全ブランド・全型番を含む市場全体の数量と指定通貨の金額の合計を返す。
  - `model` 行: 各期間・ブランド・型番・パネル・解像度ごとに1行、同じ2つの合計を返す。ブランド等を表示限定する場合はこの行だけを絞り込む。
- 集計の元行に必要な数量または金額のNULLが含まれる場合、それぞれの合計をNULLにし、一部の行だけの合計を完全な値として扱わない。上位の絞り込みや集約型番の除外をSQLで行わない。順位、ASP（モデルの金額合計÷数量合計）、シェア、上位合計はアプリ側で算出する。数量・金額を単純平均しない。`context` に国・期間・対象・通貨・順位指標・市場全体を分母とすることを記す。

```sql
-- 例: 日本の月別ヒットリスト。期間は説明用。
WITH base AS (
  SELECT CONCAT(SUBSTRING(CAST(YEARMONTH AS STRING), 1, 4), '-',
                SUBSTRING(CAST(YEARMONTH AS STRING), 5, 2)) AS period,
         LOCATION AS country, CURRENCY AS currency, BRAND_MAIN AS brand,
         MODEL AS model, PANEL_TYPE AS panel, RESOLUTION AS resolution,
         UNITS AS units, VALUE_IN_LC AS value
  FROM tv_monthly
  WHERE LOCATION = 'Japan' AND YEARMONTH BETWEEN 202605 AND 202607
),
market AS (
  SELECT period, country, currency,
         CASE WHEN COUNT(units) = COUNT(*) THEN SUM(units) END AS units,
         CASE WHEN COUNT(value) = COUNT(*) THEN SUM(value) END AS value
  FROM base GROUP BY period, country, currency
),
models AS (
  SELECT period, country, currency, brand, model, panel, resolution,
         CASE WHEN COUNT(units) = COUNT(*) THEN SUM(units) END AS units,
         CASE WHEN COUNT(value) = COUNT(*) THEN SUM(value) END AS value
  FROM base GROUP BY period, country, currency, brand, model, panel, resolution
)
SELECT 'market' AS record_type, period, country, currency,
       CAST(NULL AS STRING) AS brand, CAST(NULL AS STRING) AS model,
       CAST(NULL AS STRING) AS panel, CAST(NULL AS STRING) AS resolution, units, value
FROM market
UNION ALL
SELECT 'model', period, country, currency, brand, model, panel, resolution, units, value
FROM models
ORDER BY period, record_type, brand, model, panel, resolution
```

chart: `{"type":"hit_list","rank_by":"units","rank_limit":10,"context":"日本、2026年5〜7月、販売数量上位。シェアの分母は各月のTV市場全体"}`

表示ブランドを限定する場合は `models` から選ぶ最後のSELECTだけに条件を加える。期間、国、粒度、指標、表示順位はユーザー指定に合わせる。WeeklyにはMonthlyに収録されない国があることに注意する。

```sql
-- 例: 日本の米ドル建て月別ヒットリスト。期間は説明用。
WITH base AS (
  SELECT CONCAT(SUBSTRING(CAST(YEARMONTH AS STRING), 1, 4), '-',
                SUBSTRING(CAST(YEARMONTH AS STRING), 5, 2)) AS period,
         LOCATION AS country, 'USD' AS currency, BRAND_MAIN AS brand,
         MODEL AS model, PANEL_TYPE AS panel, RESOLUTION AS resolution,
         UNITS AS units, VALUE_IN_USD AS value
  FROM tv_monthly
  WHERE LOCATION = 'Japan' AND YEARMONTH BETWEEN 202605 AND 202607
),
market AS (
  SELECT period, country, currency,
         CASE WHEN COUNT(units) = COUNT(*) THEN SUM(units) END AS units,
         CASE WHEN COUNT(value) = COUNT(*) THEN SUM(value) END AS value
  FROM base GROUP BY period, country, currency
),
models AS (
  SELECT period, country, currency, brand, model, panel, resolution,
         CASE WHEN COUNT(units) = COUNT(*) THEN SUM(units) END AS units,
         CASE WHEN COUNT(value) = COUNT(*) THEN SUM(value) END AS value
  FROM base GROUP BY period, country, currency, brand, model, panel, resolution
)
SELECT 'market' AS record_type, period, country, currency,
       CAST(NULL AS STRING) AS brand, CAST(NULL AS STRING) AS model,
       CAST(NULL AS STRING) AS panel, CAST(NULL AS STRING) AS resolution, units, value
FROM market
UNION ALL
SELECT 'model', period, country, currency, brand, model, panel, resolution, units, value
FROM models
ORDER BY period, record_type, brand, model, panel, resolution
```

chart: `{"type":"hit_list","rank_by":"value","rank_limit":10,"context":"日本、2026年5〜7月、米ドルの売上金額上位。シェアの分母は各月のTV市場全体"}`
