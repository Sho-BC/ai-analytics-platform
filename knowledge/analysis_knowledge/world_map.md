# 世界地図チャート

- 国・地域別や広域別の規模を世界地図上に示す場合は `map` を使う。国別か広域別か不明な場合は確認する。単なる地図上の規模は `map_mode: "bubble"`、ブランドなどの内訳を円グラフで示す場合は `map_mode: "pie"`。
- `x` は地図上の集計単位（LOCATIONまたはAREA）、`location` はその単位に属するLOCATION、`y` はその単位の全体の値。国別なら `x` と `location` に同じ列を指定できる。広域別は対象となるすべてのLOCATIONの行を返す。国・地域名はデータの値をそのまま使い、推測で変換しない。
- pieの `series` は内訳区分、`slice` は内訳の加算可能な実数。総量 `y` と内訳は同じ指標・単位とし、割合そのものを足し合わせない。指定された内訳だけを表示するときも、`y` は絞り込む前の全体を使う。画面は非表示の残余を「その他（非表示）」として示す。
- 広域別は同じ広域に属するLOCATIONごとに、その広域全体の同一の `y` と系列別 `slice` を繰り返す。`x`・`location`・`series` の組み合わせに重複行を作らない。バブルは `series` と `slice` をnullとし、`x`・`location` ごとに1行返す。
- 値には非負の実数を使う。通貨混在の `VALUE_IN_LC` を国横断で合計しない。ユーザーの指定した指標・通貨・期間・フィルターを優先する。`context` にそれらと内訳の分母を記載する。
- 広域の位置は対象LOCATIONの代表点の平均による概算。対応できない国名は地図に配置できず一覧に表示される。

```sql
-- 例: 国・地域別の数量バブル。期間は説明用。
SELECT LOCATION AS location, SUM(UNITS) AS units
FROM tv_monthly
WHERE YEARMONTH = 202502
GROUP BY LOCATION
ORDER BY units DESC
```

chart: `{"type":"map","map_mode":"bubble","x":"location","location":"location","y":"units","series":null,"slice":null,"y_format":"number","context":"2025年2月、国・地域別数量"}`

```sql
-- 例: 広域別の数量と全ブランドの内訳。期間は説明用。
WITH base AS (
  SELECT AREA AS area, LOCATION AS location, BRAND_MAIN AS brand, UNITS AS units
  FROM tv_monthly
  WHERE YEARMONTH = 202502
),
countries AS (
  SELECT DISTINCT area, location FROM base
),
parts AS (
  SELECT area, brand, SUM(units) AS brand_units
  FROM base
  GROUP BY area, brand
),
parts_with_totals AS (
  SELECT area, brand, brand_units,
         SUM(brand_units) OVER (PARTITION BY area) AS total_units
  FROM parts
)
SELECT c.area, c.location, p.brand, p.total_units, p.brand_units
FROM countries c
JOIN parts_with_totals p ON c.area IS NOT DISTINCT FROM p.area
ORDER BY c.area, c.location, p.brand
```

chart: `{"type":"map","map_mode":"pie","x":"area","location":"location","y":"total_units","series":"brand","slice":"brand_units","y_format":"number","context":"2025年2月、広域別数量とブランドの内訳。分母は各広域の全ブランドの数量"}`

内訳を選択する場合、全体の計算後に絞り込み、選択した内訳が存在しない広域も、内訳0の行を返して総量を落とさない。広域別バブルも、LOCATIONの行ごとに広域全体の値を返す。
