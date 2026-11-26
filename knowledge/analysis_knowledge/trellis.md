# トレリスチャート

- 「トレリスチャート」「スモールマルチプル」「区分ごとの小さな棒グラフ」を指定されたときは `trellis` を使う。列区分は `x`、行区分は `facet_row`、棒を色分けする区分は `series`、棒の数値は `y` に指定する。区分と指標はユーザーの指定に従い、ブランドや価格帯に固定しない。
- 棒の値には数量・金額・シェアなど数値を使い、`y_format` は数値なら `number`、0〜100のシェア等なら `percent`。全セルの棒は共通の縦尺度で描画される。
- `context` に対象、期間、指標、系列、およびシェアの分母を明記する。棒の系列を限定する指示がなければすべての系列を表示する。背景には色を付けない。
- 結果は行区分・列区分・系列ごとに1行の縦持ち。整数0/1の `__trellis_total_row` と `__trellis_total_column` を含める。前者は行区分を合計したとき1、後者は列区分を合計したとき1。両方1が総合計。合計した区分の値はNULLにする。
- 行合計・列合計・総合計は各系列について元データを集計し、それぞれの尺度でシェアを計算する。シェアや平均値を合算・単純平均しない。
- シェアの分母はユーザーが指定した場合はそれを優先する。指定がなければ各セルの全系列の数量または金額の合計を分母とする。系列を限定する場合も、その絞り込みは分母の計算後に行う。Othersや不明区分を勝手に分母から除外しない。
- データがない組み合わせとゼロは区別する。0でない棒を欠損として扱わない。データがない組み合わせを勝手に作り、実績があったかのように表示しない。
- SQLの並び順が行・系列の表示順になる。インチ帯・画面サイズを行にする場合、指定がなければ大きい順に上から並べる。文字列のインチ帯は先頭の数値を抽出して数値順にし、不明区分は最後にする。
- 横軸が価格帯の場合、指定がなければ価格の低い順に左から並べる。`chart.x_order` は低い順なら `price_asc`、高い順なら `price_desc`、それ以外の明示的な順序指定なら `result` とし、その場合の順序はSQLで指定する。価格帯以外は `null`。価格帯は区分コードのアルファベット順が高い順なので、コードの昇順を低い順と取り違えない。不明区分は最後にする。ユーザーの並び順指定を優先する。

```sql
-- 例: ブランド別の数量シェア。期間は説明用。
WITH grouped AS (
  SELECT PRICE_RANGE_IN_USD AS price_band, INCH_GROUP_BPT_FY18 AS size_band,
         BRAND_MAIN AS brand, SUM(UNITS) AS units,
         GROUPING(INCH_GROUP_BPT_FY18) AS __trellis_total_row,
         GROUPING(PRICE_RANGE_IN_USD) AS __trellis_total_column
  FROM tv_monthly
  WHERE YEARMONTH = 202502
  GROUP BY GROUPING SETS (
    (PRICE_RANGE_IN_USD, INCH_GROUP_BPT_FY18, BRAND_MAIN),
    (PRICE_RANGE_IN_USD, BRAND_MAIN),
    (INCH_GROUP_BPT_FY18, BRAND_MAIN),
    (BRAND_MAIN)
  )
)
SELECT price_band, size_band, brand, units,
       100.0 * units / NULLIF(SUM(units) OVER (
         PARTITION BY __trellis_total_row, __trellis_total_column, price_band, size_band
       ), 0) AS share_pct,
       __trellis_total_row, __trellis_total_column
FROM grouped
ORDER BY __trellis_total_row,
         TRY_CAST(NULLIF(REGEXP_EXTRACT(size_band, '^[ ]*([0-9]+([.][0-9]+)?)', 1), '') AS DOUBLE) DESC NULLS LAST,
         size_band, __trellis_total_column,
         TRY_CAST(NULLIF(REPLACE(REGEXP_EXTRACT(price_band, '^[A-Za-z]+[.][ ]*([0-9][0-9,.]*)', 1), ',', ''), '') AS DOUBLE) ASC NULLS LAST,
         price_band, brand
```

chart: `{"type":"trellis","x":"price_band","x_order":"price_asc","facet_row":"size_band","series":"brand","y":"share_pct","y_format":"percent","context":"2025年2月、ブランド別数量シェア。分母は各サイズ帯・価格帯の全ブランドの数量"}`

上記の例はサイズ帯を先頭の数値の降順で並べる。実際の区分値やSQLエンジンの構文に合わせて指定する。
