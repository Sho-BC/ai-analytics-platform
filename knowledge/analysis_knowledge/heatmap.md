# ヒートマップ

- ヒートマップは `heatmap` を使う。列区分を `x`、行区分を `series`、表示値を `y` に指定する。増減の表示を求められない場合は `color_mode: value` とし、非負の値を青の濃淡で示す。数量、金額、シェアなどは質問に従う。マイナス値を値そのものとして表示する場合は表で返す。
- 増減表示を求められた場合は `color_mode: change` とし、増減の列を `change` に指定する。比較期間が質問や会話から判断できない場合は前月比か前年比などを聞き返す。データが存在しない比較期間を別の期間で代用しない。
- シェアの分母はユーザーの指定を優先し、指定がない場合は市場シェアの既存ルールを使う。増減表示の場合、色は `change` に連動する。
- シェア差は当期シェアから比較期シェアを引いたパーセントポイント（`change_format: point`）。シェアの相対変化率を明示された場合は `(当期シェア - 比較期シェア) / 比較期シェア * 100`（`change_format: percent`）を使う。分母がゼロや比較データがない場合はNULLにする。
- `context` に対象、指標、実際の2期間、シェアの分母、色が示す指標を記載する。期間を推測できない場合は質問する。
- 結果は区分の組み合わせにつき1行の縦持ち。`__heatmap_total_row` は行区分を合計したとき1、それ以外は0。`__heatmap_total_column` は列区分を合計したとき1、それ以外は0。両方1が総合計。合計した区分の値はNULLにする。
- すべての行合計・列合計・総合計を返す。それぞれ元データを集計してシェア・増減を計算し、セルのシェアや増減率を単純に合算しない。比較期にだけ存在する区分も保持し、欠損と0を区別する。
- SQLの並び順が行・列の表示順になる。インチ帯・画面サイズを行にする場合、指定がなければ大きい順に上から並べる。文字列のインチ帯は先頭の数値を抽出して数値順にし、不明区分は最後にする。ユーザーの並び順指定は優先する。価格帯は適切な数値順にする。

```sql
-- 例: 1期間の数量を青の濃淡で表示。期間は説明用。
SELECT PRICE_RANGE_IN_USD AS price_band, INCH_GROUP_BPT_FY18 AS size_band,
       SUM(UNITS) AS units,
       GROUPING(INCH_GROUP_BPT_FY18) AS __heatmap_total_row,
       GROUPING(PRICE_RANGE_IN_USD) AS __heatmap_total_column
FROM tv_monthly
WHERE YEARMONTH = 202502
GROUP BY GROUPING SETS (
  (PRICE_RANGE_IN_USD, INCH_GROUP_BPT_FY18),
  (PRICE_RANGE_IN_USD),
  (INCH_GROUP_BPT_FY18),
  ()
)
ORDER BY __heatmap_total_row,
         TRY_CAST(NULLIF(REGEXP_EXTRACT(size_band, '^[ ]*([0-9]+([.][0-9]+)?)', 1), '') AS DOUBLE) DESC NULLS LAST,
         size_band, __heatmap_total_column, price_band
```

chart: `{"type":"heatmap","x":"price_band","series":"size_band","y":"units","y_format":"number","color_mode":"value","change":null,"change_format":null,"context":"2025年2月、数量"}`

```sql
-- 例: 全市場に対する数量シェアと前月との差。期間は説明用。
WITH grouped AS (
  SELECT YEARMONTH, PRICE_RANGE_IN_USD AS price_band, INCH_GROUP_BPT_FY18 AS size_band,
         GROUPING(INCH_GROUP_BPT_FY18) AS __heatmap_total_row,
         GROUPING(PRICE_RANGE_IN_USD) AS __heatmap_total_column,
         SUM(UNITS) AS units
  FROM tv_monthly
  WHERE YEARMONTH IN (202501, 202502)
  GROUP BY GROUPING SETS (
    (YEARMONTH, PRICE_RANGE_IN_USD, INCH_GROUP_BPT_FY18),
    (YEARMONTH, PRICE_RANGE_IN_USD),
    (YEARMONTH, INCH_GROUP_BPT_FY18),
    (YEARMONTH)
  )
),
shares AS (
  SELECT *, 100.0 * units / NULLIF(
    MAX(CASE WHEN __heatmap_total_row = 1 AND __heatmap_total_column = 1 THEN units END)
      OVER (PARTITION BY YEARMONTH), 0
  ) AS share_pct
  FROM grouped
),
current_period AS (SELECT * FROM shares WHERE YEARMONTH = 202502),
previous_period AS (SELECT * FROM shares WHERE YEARMONTH = 202501)
SELECT
  COALESCE(c.price_band, p.price_band) AS price_band,
  COALESCE(c.size_band, p.size_band) AS size_band,
  c.share_pct AS share_pct,
  c.share_pct - p.share_pct AS change_pt,
  COALESCE(c.__heatmap_total_row, p.__heatmap_total_row) AS __heatmap_total_row,
  COALESCE(c.__heatmap_total_column, p.__heatmap_total_column) AS __heatmap_total_column
FROM current_period c
FULL OUTER JOIN previous_period p
  ON c.price_band IS NOT DISTINCT FROM p.price_band
 AND c.size_band IS NOT DISTINCT FROM p.size_band
 AND c.__heatmap_total_row = p.__heatmap_total_row
 AND c.__heatmap_total_column = p.__heatmap_total_column
ORDER BY __heatmap_total_row,
         TRY_CAST(NULLIF(REGEXP_EXTRACT(COALESCE(c.size_band, p.size_band), '^[ ]*([0-9]+([.][0-9]+)?)', 1), '') AS DOUBLE) DESC NULLS LAST,
         size_band, __heatmap_total_column, price_band
```

chart: `{"type":"heatmap","x":"price_band","series":"size_band","y":"share_pct","y_format":"percent","color_mode":"change","change":"change_pt","change_format":"point","context":"数量シェア（分母：対象市場全体）、2025年2月と2025年1月の差（pt）"}`

上記の例はサイズ帯を先頭の数値の降順で並べる。実際の区分値やSQLエンジンの構文に合わせて指定する。
