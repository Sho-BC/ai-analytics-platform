# モデルマップ

- モデルマップは `model_map`。行区分の列名を `row_dimensions`、列区分の列名を `column_dimensions` に、外側から順に配列で指定する。各配列は1つ以上。行・列の区分はユーザーが変更できる。
- `model` はセル内に並べるモデル名の列。`y` はモデルに添える数値列で、`y_format` は数値なら `number`、0〜100のシェアなら `percent`。モデル名だけを指定された場合は `y` をnullとする。`context` に対象、期間、指標、価格帯の通貨、型番以外の集約区分を含む場合はその旨を記す。
- 指定がない場合の標準は行がサイズ帯・パネル、列が価格帯・ブランド、数値が販売数量。対象・期間・通貨など不明な条件は必要に応じて聞き返す。ユーザー指定の列・順序・指標・絞り込みを優先する。
- 価格帯・金額の通貨は現地通貨を標準とし、米ドル・円・ユーロを指定された場合は指定通貨の `PRICE_RANGE` / `VALUE` 列を使う。複数国の現地通貨が異なる場合は共通通貨を確認する。
- SQL結果は行区分・列区分・モデルの組み合わせにつき1行。実績が複数行に分かれる場合は元データから集計する。指定のないモデル数の制限や不明値の除外をしない。同じモデルが異なる区分にあれば各区分に表示する。NULLの区分と数値は0や空欄のデータなしと区別する。
- 型番の特殊値はデータ定義に従い、勝手に個別モデルとして扱わない。価格帯は販売時点の区分であり、複数期間にわたり同じモデルが複数価格帯に出ることもある。ASPは集計後の金額÷数量で求め、行単位のASPを単純平均しない。
- 行区分と列区分の組み合わせの表示順、セル内のモデルの順序はSQL結果の順序に従う。インチ帯・画面サイズを行にする場合、指定がなければ大きい順に上から並べる。文字列のインチ帯は先頭の数値を抽出して数値順にし、不明区分は最後にする。ユーザーの並び順指定は優先する。期間は時系列順にする。価格帯を列にする場合、指定がなければ価格の低い順に左から並べる。価格帯のアルファベットコード（A → 末尾）は価格の高い順なので、低い順にはコードの降順（例: O → A）を使う。高い順を指定された場合はコードの昇順にする。

```sql
-- 例: 月次のサイズ帯・パネル・価格帯・ブランドごとのモデルと販売数量。期間は説明用。
SELECT INCH_GROUP_BPT_FY18 AS size_band, PANEL_TYPE AS panel,
       PRICE_RANGE_IN_USD AS price_band, BRAND_MAIN AS brand,
       MODEL AS model, SUM(UNITS) AS units
FROM tv_monthly
WHERE YEARMONTH = 202502
GROUP BY INCH_GROUP_BPT_FY18, PANEL_TYPE, PRICE_RANGE_IN_USD, BRAND_MAIN, MODEL
ORDER BY TRY_CAST(NULLIF(REGEXP_EXTRACT(size_band, '^[ ]*([0-9]+([.][0-9]+)?)', 1), '') AS DOUBLE) DESC NULLS LAST,
         size_band, panel, price_band DESC, brand, units DESC, model
```

chart: `{"type":"model_map","row_dimensions":["size_band","panel"],"column_dimensions":["price_band","brand"],"model":"model","y":"units","y_format":"number","context":"2025年2月、サイズ帯・パネル別、米ドル価格帯・ブランド別のモデルと販売数量。集約型番を含む"}`

実際の順序は対象のサイズ帯・価格帯の区分値に合わせる。期間や地域、通貨などはユーザー指定に従う。
