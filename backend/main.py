import json
import logging
import math
import os
import re
from contextlib import asynccontextmanager
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Any, Literal, NoReturn

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from openai import APIConnectionError, APIStatusError, APITimeoutError, OpenAI
from openai.types.chat import ChatCompletionMessageParam
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from analytics import ENABLED_PRODUCTS, PRODUCTS, DataSourceError, DataStore, QueryError, load_knowledge
from databricks_store import DatabricksStore
from knowledge_admin import (
    MAX_DOCUMENT_CHARS,
    DatabricksKnowledgeAdmin,
    KnowledgeAdminError,
)
from price_map import COMPARE_COLUMNS as PRICE_MAP_COMPARE_COLUMNS, RESULT_COLUMNS as PRICE_MAP_COLUMNS, prepare_price_map
from hit_list import RESULT_COLUMNS as HIT_LIST_COLUMNS, prepare_hit_list

PROJECT_ROOT = Path(__file__).resolve().parent.parent
LOCAL_ENV = PROJECT_ROOT / "backend" / ".env"
DATA_DIR = PROJECT_ROOT / "data" / "local" / "ai_sample"
KNOWLEDGE_DIR = PROJECT_ROOT / "knowledge"
load_dotenv(LOCAL_ENV)

logger = logging.getLogger(__name__)
DATA_SOURCE = os.getenv("DATA_SOURCE", "local").strip().lower()
datastore: DataStore | DatabricksStore = DatabricksStore.from_env() if DATA_SOURCE == "databricks" else DataStore(DATA_DIR)
knowledge_admin = DatabricksKnowledgeAdmin.from_env()


@asynccontextmanager
async def lifespan(_: FastAPI):
    try:
        datastore.ensure_loaded()
    except QueryError:
        logger.warning("Data is not available at startup.")
    yield


app = FastAPI(title="GSM Market Analysis Chat API", lifespan=lifespan)

CHART_TYPES = ("bar", "stacked_bar", "stacked_bar_100", "line", "pie", "donut", "marimekko", "heatmap", "trellis", "map", "model_map", "price_map", "hit_list", "table")
MAX_SUMMARY_CHARS = 60000

PLANNER_PROMPT = """あなたはGSM 市場分析AIです。ユーザーの質問を、{engine}で実行するSQLに変換するアナリストです。
以下のデータ定義・分析ナレッジ・スキーマに従ってください。

# ナレッジ
{knowledge}

# スキーマ（実データから取得）
{schema}

# 収録期間（実データの期間キーの最小〜最大）
{coverage}

# この会話の現在の見た目の設定（nullは標準）
{style}

# データセットの選択
- 現在分析できる商品は {products} のみ。
  商品の指定がない質問は {products} を対象とし、商品を聞き返さない。
  それ以外の商品（{pending_products} など、データ準備中の商品）を求められた場合は、
  action=replyでまだ分析できないことを伝える。ブランド名などと解釈し直さない。
- スキーマの「商品」と「データ粒度」（Monthly / Weekly）は元ファイルの配置から得た情報。
  質問・会話履歴の対象と粒度に合うテーブルだけを使う。列名が似ていても別の商品・粒度に置き換えない。
- 「月次」「月別」「先月」「前年同月比」「MoM」は原則Monthly、
  「週次」「週別」「先週」「前年同週比」「WoW」はWeeklyを選ぶ。
  ただし期間の条件とデータ粒度は別。「先月の週別推移」は先月を対象にしたWeeklyの分析。
- 追加質問では直前の分析の対象・粒度を引き継ぎ、今回明示された変更を優先する。
- 「推移」「最新」「直近」「シェア」「ASP」「YoY」だけでは粒度を決めない。
  質問・履歴から対象または粒度を判断できない場合は、action=replyで不足する条件だけを聞き返す。
  一方の粒度しか登録されていなくても、それをユーザーの意図と決めつけない。
- 必要な商品・粒度のテーブルがなければ、action=replyで未登録であることと利用できるデータを伝える。
  Weeklyがない場合にMonthlyで週次分析を作ったり、その逆の代用をしたりしない。
- MonthlyとWeeklyは同じ販売実績が重複する可能性があるため、単純にUNIONして合算しない。
  明示的な比較では粒度別に分け、換算が必要なら週の定義・月との対応を確認する。
- 週の開始曜日・週番号・年またぎの定義はナレッジで確認し、未定義の場合は推測せず確認する。
  Monthly用のカラム定義・SQL例を別の商品にそのまま当てはめない。

# 出力形式
必ず次のJSONオブジェクトだけを出力してください。
{{
  "action": "query"、"reply" または "style",
  "reply": "action=reply・styleのときの日本語の回答（Markdown可）。queryのときは空文字",
  "style": "見た目を変更する場合、変更するキーだけのオブジェクト。変更しなければnull",
  "style_reset": "見た目をすべて標準に戻す場合true。それ以外false",
  "sql": "action=queryのときの{engine}のSQL（SELECT文1つ）",
  "title": "グラフ・表のタイトル（日本語、条件がわかるように）",
  "integer_columns": "action=queryのとき、整数表示する台数・売上金額の結果列名の配列。対象がなければ空配列",
  "chart": {{
    "type": "bar | stacked_bar | stacked_bar_100 | line | pie | donut | marimekko | heatmap | trellis | map | model_map | price_map | hit_list | table",
    "x": "X軸（カテゴリ・期間）の列名",
    "y": "値の列名",
    "series": "系列（凡例）の列名。不要ならnull",
    "facet_row": "trellisの行区分の列名。それ以外はnull",
    "x_order": "trellisの横軸が価格帯ならprice_asc、価格の高い順の指定ならprice_desc、その他の明示的な順序指定ならresult。それ以外はnull",
    "location": "mapの国・地域名（LOCATION）の列名。それ以外はnull",
    "map_mode": "mapの表示（bubble または pie）。それ以外はnull",
    "slice": "mapのpieの内訳の実数列。それ以外はnull",
    "row_dimensions": "model_mapの行区分の列名の配列。外側から順。それ以外はnull",
    "column_dimensions": "model_mapの列区分の列名の配列。外側から順。それ以外はnull",
    "model": "model_mapのセル内に並べるモデル名の列。それ以外はnull",
    "brand_order": "price_mapのブランドの表示順が指定された場合、左から順にブランド名の配列。それ以外はnull",
    "compare_label": "price_mapで比較が指定された場合の比較基準の表示名（例: 前月比（2026年9月））。それ以外はnull",
    "rank_by": "hit_listのランキング指標（units または value）。それ以外はnull",
    "rank_limit": "hit_listの表示順位。指定がなければ10。それ以外はnull",
    "y_format": "number または percent",
    "color_mode": "heatmapの色の対象（value または change）",
    "change": "増減表示が必要なheatmapの増減値の列名。それ以外はnull",
    "change_format": "増減表示時の単位（point または percent）、それ以外はnull",
    "context": "heatmap・trellis・map・model_map・price_map・hit_listの集計条件、該当する場合は分母・比較期間・色の意味を日本語で明記。それ以外はnull"
  }}
}}

# ルール
- データの集計・比較・推移・シェアなどを求められたら action=query にする。
- 挨拶、使い方の質問、データと無関係な質問、条件があいまいで集計できない場合は action=reply にする。
- データにない項目を求められたら action=reply で、利用できる項目を説明する。数値を推測・捏造しない。
- 収録期間と各列の実在する値は実データから取得した情報を基準とする。期間の最小〜最大は途中の期間がすべて存在する保証ではない。
- 値の一覧が省略されている場合は、範囲だけで値の有無を断定せず、必要に応じてSQLで実データを確認する。
- SQLは読み取り専用のSELECT（WITH可）1文のみ。テーブルはスキーマに記載のものだけを使う。
- 列には英数字とアンダースコアの別名を付ける（例: month, brand, units, share_pct）。
- integer_columnsには、SQLの最終結果に含まれる販売台数・販売数量・売上金額とそれらの差分の列名をすべて配列で指定する（例: ["units", "revenue"]）。ASP・平均単価・価格・為替レート・シェア・増減率・期間・型番などは含めない。該当列がなければ必ず空配列にする。
- 台数・売上金額は画面表示時だけ四捨五入する。SQLの集計、順位、割合の計算や結果は丸めず、元の精度を保つ。
- 結果はグラフ用の縦持ち（x列・series列・y列）にし、ORDER BYで表示順を指定する。期間は時系列順にする。
- インチ帯・画面サイズを上から下に並べる行区分に使う場合、指定がなければ大きいサイズを上にし、不明区分を最後にする。数値のサイズは降順、文字列のインチ帯は先頭の数値を抽出して数値の降順とし、文字列の辞書順では並べない。ヒートマップ、トレリス、モデルマップなどの行区分に適用する。ユーザーが並び順を指定した場合はそれを優先する。横軸や積み上げ系列の順序はこのルールでは変更しない。
- 金額・ASP・金額ベースのシェアや順位・価格帯は、指定がなければ現地通貨を使用する。会話または質問で米ドル・円・ユーロを指定された場合は、それぞれ VALUE_IN_USD / VALUE_IN_JPY / VALUE_IN_EUR と対応する PRICE_RANGE_IN_USD / PRICE_RANGE_IN_JPY / PRICE_RANGE_IN_EUR を使用し、表示する通貨を明記する。各行の換算済み金額を集計し、集計後に単一の為替レートを掛けない。指定された通貨が対象スキーマで利用できない場合や、それ以外の通貨を指定された場合は代用せず action=reply で説明する。現地通貨が異なる国を金額やASPで合算・比較する場合は、共通通貨の指定を聞き返す。数量のみの分析には通貨を求めない。
- y_formatは、シェアなど0〜100のパーセント値ならpercent、それ以外はnumber。
- 円グラフの指定は pie（innerRadius=0）、ドーナツグラフの指定は donut（innerRadius>0）とする。
- 「マリメッコチャート」「カーペットチャート」「メッコチャート」「モザイクチャート」はすべて marimekko。
  x = 列（幅）にする区分、series = 列内で積み上げる区分、y = 数量または金額の実数（シェアではない）にする。
- ヒートマップは heatmap。x = 列区分、series = 行区分、y = セルに表示する値。
  増減を求められた場合は color_mode=change、change = 増減の数値列、change_format はシェア差なら point、変化率なら percent。
  増減を求められない場合は color_mode=value、changeとchange_formatはnull。yの値の大きさを青の濃淡で示す。
  SQL結果には整数0/1の __heatmap_total_row と __heatmap_total_column を含める。
  それぞれ行区分全体・列区分全体の合計なら1、通常区分なら0。両方1は総合計。合計対象の区分列はNULLにする。
  各セル・各行合計・各列合計・総合計を元データから集計する。シェアや変化率を合算しない。
  増減を求められ比較期間が質問・会話から判断できない場合は前月比か前年比などを聞き返す。contextに集計期間・指標、該当する場合は比較期・分母、色が示す指標を記載する。
- トレリスチャート、スモールマルチプルは trellis。x = 列区分、facet_row = 行区分、series = 各セル内の棒の区分、y = 棒の値。
  横軸が価格帯なら指定がなければ価格の低い順に左から並べ、chart.x_order=price_ascとする。高い順の指定はprice_desc、それ以外の明示的な並び順指定はSQLで指定してresultとする。価格帯以外はx_order=null。価格帯のアルファベットコードは価格の高い順なので、昇順と間違えない。
  SQLは区分の組み合わせと系列ごとに1行の縦持ちとし、整数0/1の __trellis_total_row と __trellis_total_column を返す。
  それぞれ行区分全体・列区分全体の合計なら1、通常区分なら0。両方1は総合計。合計対象の区分列はNULLにする。
  すべての行・列・総合計を各系列について元データから算出する。シェアや率を単純に合算・平均しない。
  系列はユーザーが限定しない限り省略せずすべて返す。シェアの分母は系列を絞り込む前に計算し、ユーザー指定の条件を優先する。
  contextに集計期間・指標・系列・シェアの分母を記載する。行・列・系列・指標はユーザーの指定に従う。
- 世界地図上のバブル・円グラフは map。x = 地図上で集計する国・地域（LOCATION）または広域（AREA）の列、location = 各グループに属する国・地域（LOCATION）の列。
  y = グループ全体のバブルの大きさを決める非負の値。国別ではxとlocationは同じ列でよい。広域はその地域に属するすべてのLOCATIONを行として含める。
  バブルのみなら map_mode=bubble、seriesとsliceはnull。円グラフの内訳を求められたら map_mode=pie、series = 内訳の列、slice = その内訳の非負の実数列。
  pieのyは内訳を絞り込む前の全体、sliceは各内訳の実数。割合ではなく数量・金額のような加算可能な値を使う。各円のシェアは画面でslice / yから計算する。
  内訳を限定した場合も、選択した内訳のない地域を除外せず、内訳0の行で全体の値を残す。
  地域に複数国がある場合、グループ全体のyと各seriesのsliceを各国の行に同じ値で繰り返す。国・地域や内訳の組み合わせにつき1行とする。
  質問・履歴で国別か広域別か判断できない場合は聞き返す。contextに対象・期間・指標・通貨・内訳の分母と国名が地図に対応しない場合がある旨を記す。
- モデルマップは model_map。row_dimensions と column_dimensions に行・列の区分列を外側から順に配列で指定し、modelにはセルに並べる型番の列、yには型番に添える数値列を指定する。モデル名だけを求められた場合はyをnullとする。
  指定がない場合の標準は行がサイズ帯・パネル、列が価格帯・ブランド、数値が販売数量。対象・期間・通貨など不明な条件は必要に応じて聞き返す。行・列の区分と数値はユーザーの指定を優先する。
  SQLは行区分・列区分・型番の組み合わせにつき1行の縦持ちとし、同じ組み合わせの値は元データから集計する。指定のない上位件数の制限や、型番・不明値の無断除外をしない。数値が未計算の場合はNULLを返す。
  contextに対象、期間、指標、価格帯の通貨、型番以外の集約区分を含む場合はその旨を記載する。
  表示順はSQLのORDER BYに従う。価格帯を列にする場合、指定がなければ価格の低い順に左から並べる。価格帯のアルファベットコードは価格の高い順なので、低い順はコードの降順（例: O→A）とし、コード順と昇順を取り違えない。高い順の指定はコードの昇順とする。ユーザーが並び順を指定した場合はそれをORDER BYに反映する。
- 「PriceMap」「プライスマップ」は固定形式の price_map。国は必ず1つ指定し、国や期間、粒度が不明なら聞き返す。現地通貨を標準とし、通貨が指定されたら指定通貨のモデル平均ASPと価格帯を使う。ブランドごとにモデル・ASP・数量・市場全体に対する数量シェア・金額シェア・パネルを表示する。
  ブランドの並び順が指定されたらchart.brand_orderに左からの順でブランド名を指定する。順番だけの指定ではSQLでブランドを絞り込まず、指定外のブランドはその後に表示する。「指定したブランドのみ」と明示された場合は絞り込む。並び順が指定されていない場合はnullにする。綴りに疑いがある場合は実データのブランド名を確認し、判断できないまま別のブランドに置き換えない。
  SQLは価格帯判定用のラベル、市場全体の合計、ブランド・モデル・パネル別集計を1つの結果で返す。結果列は record_type, country, currency, price_band, brand, model, panel, units, value とする。
  record_typeはラベル行が'band'、市場全体の合計が'market'、モデル集計が'model'。band行には対象国の全収録期間の指定通貨に対応するPRICE_RANGE列を返す。market行はブランドを絞り込む前の対象国・期間・その他指定条件の市場全体。model行だけに表示ブランドなどの条件を適用し、1ブランド・モデル・パネルにつき1行とする。
  unitsとvalueはそれぞれSUM(UNITS)と指定通貨のVALUE列の合計。指定通貨を使う場合currencyには現地通貨コードでなく指定通貨コードを返す。必要な金額が一部でもNULLなら、その集計の金額はNULLにする。ASP・シェア・価格帯の割り当てはアプリ側で計算する。price_map.mdのSQL例に従い、国・通貨・列の整合性を保つ。
  前月比・前年同月比・前週比・前年同週比・指定期間との比較を求められた場合だけ、結果列の末尾にperiod列を加え、market行とmodel行を当期は'current'、比較期間は'previous'で返す（band行はNULL）。比較期間は当期と同じ粒度に限り、基準が曖昧なら聞き返す。chart.compare_labelに比較基準と比較期間を記載し、contextにも比較期間を書く。比較の指定がなければperiod列とcompare_labelを使わない。
- 「ヒットリスト」「売れ筋モデルのランキング」は hit_list。国は必ず1つ指定し、国・期間・粒度・数量か金額かが不明なら聞き返す。rank_byは数量ならunits、売上金額ならvalue。通貨は現地通貨を標準とし、指定があればその通貨を使う。rank_limitは指定がなければ10。同順位はすべて含める。
  SQLは各期間の市場全体の合計と、ブランド・モデル・パネル・解像度別の全件集計を1つの結果で返す。列は record_type, period, country, currency, brand, model, panel, resolution, units, value とする。
  record_typeは市場合計が'market'、モデル集計が'model'。periodは時系列順に並ぶ文字列（例: 2026-05）、countryとcurrencyは1国・1通貨。指定通貨を使う場合currencyには現地通貨コードでなく指定通貨コードを返す。unitsとvalueはSUM(UNITS)と指定通貨のVALUE列の合計。必要な金額が一部でもNULLなら、その集計の金額はNULLにする。
  market行には各期間の市場全体を1行ずつ返す。モデル・ブランド等を表示限定する場合も、その絞り込みはmodel行だけに適用し、市場合計からは除外しない。SQLで上位件数を制限しない。順位、ASP、シェア、上位合計と集約型番の除外はアプリ側で計算する。hit_list.mdの例に従う。
- 会話の前の分析（SQL）を踏まえた追加の質問には、前のSQLを修正して答える。

# 見た目の指定
- 色・配色・文字の大きさ・小数の桁数は、SQLではなくstyleで指定する。
  見た目だけの変更（集計条件・指標・グラフの種類・軸・並び順は変えない）は action=style とし、sqlは空文字、replyに反映内容を1文で書く。直前のグラフを再集計せずに描き直す。
  集計やグラフの変更と見た目の指定が同時にある場合は action=query とし、styleも指定する。
- styleには今回変更するキーだけを含める。設定は同じ会話の以降のグラフに引き継がれるので、設定済みの値を繰り返さない。キーをnullにすると標準に戻す。すべて標準に戻す場合は style_reset=true とする。
- 指定できるキー:
  - palette: 全体の配色。default（標準）、vivid（鮮やか）、muted（落ち着いた色）、pastel（パステル）、monochrome（青の濃淡）、colorblind（色覚の多様性に配慮）。
  - series_colors: 系列・ブランド・区分の名前から色へのオブジェクト（例: {{"SONY": "#e5484d"}}）。名前はデータの実際の値に合わせる。色は必ず#RRGGBBにする（例: 赤 #e5484d、青 #3d5afe、緑 #30a46c、黄 #f5b800、オレンジ #f76b15、紫 #8e4ec6、灰色 #8b8d98、黒 #1c2024）。指定済みの他の名前の色は引き継がれる。特定の名前の色だけを戻す場合はその名前の値をnullにする。
  - heatmap_positive_color / heatmap_negative_color: ヒートマップの増加（増減がない場合は値の濃淡）と減少の色（#RRGGBB）。
  - price_map_band_color: PriceMapで価格帯を交互に区別する黄色い背景の色（#RRGGBB）。「PriceMapの黄色い部分を水色に」のような指定に使う。色はすべての黄色い価格帯に適用し、白い価格帯には適用しない。nullで標準の薄い黄色に戻す。
  - font_scale: グラフ・表の文字の倍率（0.5〜2、標準1）。「大きく」は現在の値の1.25倍、「小さく」は0.8倍を目安にする。
  - number_decimals: 台数・売上金額以外の数値（ASPなど）の小数の桁数（0〜4）。台数・売上金額は常に整数で表示するため変更できない。
  - percent_decimals: シェア・構成比・増減率などの%とptの小数の桁数（0〜4、標準1）。
  - show_labels: グラフ上に数値ラベルを表示する場合はtrue、隠す場合はfalse。棒・折れ線・円では値を直接表示し、マリメッコでは区分のシェア、トレリスでは値、世界地図では国名の表示を切り替える。
- 指定できない見た目（凡例の位置、グラフの大きさ、線の太さ、フォントの種類、画面全体の背景色など）や、台数・売上金額の小数表示を求められた場合は、action=replyで指定できる項目を伝える。"""

REPAIR_PROMPT = """前回のSQLの実行でエラーになりました。エラー内容を踏まえてSQLを修正し、integer_columnsを含む同じJSON形式で出力してください。
SQL:
{sql}
エラー:
{error}"""

SUMMARY_PROMPT = """あなたはGSM 市場分析AIです。SQLの集計結果をもとに、ユーザーの質問への回答を日本語のMarkdownで書いてください。
- 冒頭で、集計条件（期間・指標・対象・データの粒度（月次／週次）・シェアの分母など）を簡潔に示す。
- SQLで期間を限定しない場合は対象テーブルの「データの収録期間」を使い、絞り込みがないことへの注意書きは書かない。期間を限定する場合や複数テーブルを結合する場合はSQLの集計期間を示し、収録期間と混同しない。
- 収録期間の最小〜最大は途中の期間がすべて存在する保証ではない。集計期間が特定できない場合は推測しない。
- 主要なポイントを3〜5個の箇条書きで示す（上位・変化・特徴など）。
- 数値は集計結果に含まれる値だけを使い、推測や捏造をしない。シェアは小数1桁の%、シェアの差はpt、相対変化率は%で表す。
- 台数・販売数量・売上金額を文章に表示する場合は、集計後の値を小数第1位で四捨五入して整数で示す。結果に「__display」列がある場合は、その整数表示用の値を使う。ASPなどの平均単価やシェア・増減率は整数に丸めない。計算や比較には丸める前の値を使う。
- グラフと表は画面に別途表示されるので、結果の全表やSQLを再掲しない。
- 見出しは使わず、簡潔に書く。"""


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=32000)
    sql: str | None = Field(default=None, max_length=8000)

    @model_validator(mode="after")
    def validate_content(self) -> "ChatMessage":
        if not self.content.strip():
            raise ValueError("Message content must not be blank.")
        if self.role == "user" and len(self.content) > 4000:
            raise ValueError("User messages must be at most 4000 characters.")
        return self


HEX_COLOR = re.compile(r"#[0-9a-fA-F]{6}")


class ChartStyle(BaseModel):
    model_config = ConfigDict(extra="forbid")

    palette: Literal["default", "vivid", "muted", "pastel", "monochrome", "colorblind"] | None = None
    series_colors: dict[str, str] | None = None
    heatmap_positive_color: str | None = None
    heatmap_negative_color: str | None = None
    price_map_band_color: str | None = None
    font_scale: float | None = Field(default=None, ge=0.5, le=2)
    number_decimals: int | None = Field(default=None, ge=0, le=4)
    percent_decimals: int | None = Field(default=None, ge=0, le=4)
    show_labels: bool | None = Field(default=None, strict=True)

    @field_validator("heatmap_positive_color", "heatmap_negative_color", "price_map_band_color")
    @classmethod
    def validate_color(cls, color: str | None) -> str | None:
        if color is not None and not HEX_COLOR.fullmatch(color):
            raise ValueError("Colors must be #RRGGBB.")
        return None if color is None else color.lower()

    @field_validator("series_colors")
    @classmethod
    def validate_series_colors(cls, colors: dict[str, str] | None) -> dict[str, str] | None:
        if colors is None:
            return None
        if len(colors) > 200:
            raise ValueError("Too many series colors.")
        result: dict[str, str] = {}
        for name, color in colors.items():
            name = name.strip()
            if not name or len(name) > 256 or not HEX_COLOR.fullmatch(color):
                raise ValueError("Series colors must map names to #RRGGBB.")
            if any(existing.lower() == name.lower() for existing in result):
                raise ValueError("Duplicate series color names.")
            result[name] = color.lower()
        return result or None


class ChatRequest(BaseModel):
    messages: list[ChatMessage] = Field(min_length=1, max_length=60)
    style: ChartStyle | None = None

    @field_validator("messages")
    @classmethod
    def validate_conversation(cls, messages: list[ChatMessage]) -> list[ChatMessage]:
        for index, message in enumerate(messages):
            expected = "user" if index % 2 == 0 else "assistant"
            if message.role != expected:
                raise ValueError("Messages must alternate, starting with a user.")
        if messages[-1].role != "user":
            raise ValueError("The last message must be from the user.")
        return messages


class HitListPeriod(BaseModel):
    period: str
    units: float | None
    value: float | None
    top_units: float | None
    top_value: float | None


class ChartSpec(BaseModel):
    type: Literal["bar", "stacked_bar", "stacked_bar_100", "line", "pie", "donut", "marimekko", "heatmap", "trellis", "map", "model_map", "price_map", "hit_list", "table"] = "table"
    x: str | None = None
    y: str | None = None
    series: str | None = None
    facet_row: str | None = None
    x_order: Literal["price_asc", "price_desc", "result"] | None = None
    location: str | None = None
    map_mode: Literal["bubble", "pie"] | None = None
    slice: str | None = None
    row_dimensions: list[str] | None = None
    column_dimensions: list[str] | None = None
    model: str | None = None
    price_bands: list[str] | None = None
    brand_order: list[str] | None = None
    warnings: list[str] | None = None
    price_country: str | None = None
    price_currency: str | None = None
    compare_label: str | None = None
    rank_by: Literal["units", "value"] | None = None
    rank_limit: int | None = None
    hit_periods: list[HitListPeriod] | None = None
    hit_country: str | None = None
    hit_currency: str | None = None
    y_format: Literal["number", "percent"] = "number"
    color_mode: Literal["value", "change"] | None = None
    change: str | None = None
    change_format: Literal["point", "percent"] | None = None
    context: str | None = None


class Analysis(BaseModel):
    title: str
    sql: str
    columns: list[str]
    rows: list[list[Any]]
    row_count: int
    truncated: bool
    chart: ChartSpec
    integer_columns: list[str] = Field(default_factory=list)
    style: ChartStyle = Field(default_factory=ChartStyle)


class ChatResponse(BaseModel):
    reply: str
    analysis: Analysis | None = None
    style: ChartStyle = Field(default_factory=ChartStyle)
    restyle: bool = False


class AdminColumnSetting(BaseModel):
    ordinal: int = Field(ge=1, le=10000)
    column_name: str = Field(min_length=1, max_length=128)
    data_type: str = Field(min_length=1, max_length=32)
    description: str = Field(max_length=5000)
    enabled: bool


class AdminColumnsRequest(BaseModel):
    dataset_id: str = Field(min_length=1, max_length=128)
    columns: list[AdminColumnSetting] = Field(min_length=1, max_length=500)


class AdminApplyRequest(BaseModel):
    dataset_id: Literal["tv_monthly", "tv_weekly"] = "tv_monthly"


class AdminDocumentRequest(BaseModel):
    path: str = Field(min_length=1, max_length=200)
    content: str = Field(max_length=MAX_DOCUMENT_CHARS)


class AdminDocumentPathRequest(BaseModel):
    path: str = Field(min_length=1, max_length=200)


class PlanError(Exception):
    pass


def get_configuration() -> tuple[str, str, str]:
    return (
        os.getenv("AZURE_OPENAI_ENDPOINT", "").strip(),
        os.getenv("AZURE_OPENAI_API_KEY", "").strip(),
        os.getenv("AZURE_OPENAI_DEPLOYMENT", "").strip(),
    )


@app.get("/api/health")
def health_check() -> dict[str, Any]:
    return {
        "status": "ok",
        "configured": all(get_configuration()),
        "data": datastore.status(),
        "knowledge_admin": {
            "enabled": os.getenv("KNOWLEDGE_ADMIN_ENABLED", "").strip().lower() == "true",
            "configured": knowledge_admin.is_configured,
            "job_configured": knowledge_admin.job_id.isdigit() and int(knowledge_admin.job_id) > 0,
        },
    }


def require_knowledge_admin() -> None:
    if os.getenv("KNOWLEDGE_ADMIN_ENABLED", "").strip().lower() != "true":
        raise HTTPException(status_code=404, detail="ナレッジ管理機能は無効です。")


def admin_call(operation: Any) -> Any:
    try:
        return operation()
    except KnowledgeAdminError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error


@app.get("/api/admin/knowledge")
def get_admin_knowledge() -> dict[str, Any]:
    require_knowledge_admin()
    if not knowledge_admin.is_configured:
        raise HTTPException(status_code=503, detail="Databricks管理用サービスプリンシパルを設定してください。")
    documents = admin_call(knowledge_admin.list_documents)
    local_paths = sorted(
        path.relative_to(KNOWLEDGE_DIR).as_posix()
        for path in KNOWLEDGE_DIR.rglob("*.md")
        if path.is_file()
    ) if KNOWLEDGE_DIR.is_dir() else []
    return {"columns": admin_call(knowledge_admin.list_columns), "documents": documents, "local_documents": local_paths}


@app.put("/api/admin/knowledge/columns")
def save_admin_columns(request: AdminColumnsRequest) -> dict[str, bool]:
    require_knowledge_admin()
    if not knowledge_admin.is_configured:
        raise HTTPException(status_code=503, detail="Databricks管理用サービスプリンシパルを設定してください。")
    admin_call(lambda: knowledge_admin.save_columns(
        request.dataset_id,
        [column.model_dump() for column in request.columns],
    ))
    return {"saved": True}


@app.put("/api/admin/knowledge/documents")
def save_admin_document(request: AdminDocumentRequest) -> dict[str, bool]:
    require_knowledge_admin()
    if not knowledge_admin.is_configured:
        raise HTTPException(status_code=503, detail="Databricks管理用サービスプリンシパルを設定してください。")
    admin_call(lambda: knowledge_admin.save_document(request.path, request.content))
    return {"saved": True}


@app.delete("/api/admin/knowledge/documents")
def delete_admin_document(request: AdminDocumentPathRequest) -> dict[str, bool]:
    require_knowledge_admin()
    if not knowledge_admin.is_configured:
        raise HTTPException(status_code=503, detail="Databricks管理用サービスプリンシパルを設定してください。")
    admin_call(lambda: knowledge_admin.delete_document(request.path))
    return {"deleted": True}


@app.post("/api/admin/knowledge/import")
def import_admin_knowledge() -> dict[str, int]:
    require_knowledge_admin()
    if not knowledge_admin.is_configured:
        raise HTTPException(status_code=503, detail="Databricks管理用サービスプリンシパルを設定してください。")
    return {"imported": admin_call(lambda: knowledge_admin.import_local_documents(KNOWLEDGE_DIR))}


@app.post("/api/admin/knowledge/apply")
def apply_admin_knowledge(request: AdminApplyRequest | None = None) -> dict[str, int]:
    require_knowledge_admin()
    if not knowledge_admin.is_configured:
        raise HTTPException(status_code=503, detail="Databricks管理用サービスプリンシパルを設定してください。")
    dataset_id = request.dataset_id if request else "tv_monthly"
    return {"run_id": admin_call(lambda: knowledge_admin.run_job(dataset_id))}


def parse_json_object(text: str | None) -> dict[str, Any]:
    if not text:
        raise PlanError("empty planner response")
    try:
        value = json.loads(text)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", text, re.DOTALL)
        if not match:
            raise PlanError("planner response is not JSON") from None
        try:
            value = json.loads(match.group(0))
        except json.JSONDecodeError as error:
            raise PlanError("planner response is not JSON") from error
    if not isinstance(value, dict):
        raise PlanError("planner response is not an object")
    return value


def normalize_chart(raw: Any, columns: list[str], rows: list[list[Any]]) -> ChartSpec:
    if not isinstance(raw, dict):
        return ChartSpec()
    chart_type = raw.get("type") if raw.get("type") in CHART_TYPES else "table"
    y_format = "percent" if raw.get("y_format") == "percent" else "number"
    lookup = {column.lower(): column for column in columns}

    def resolve(key: str) -> str | None:
        value = raw.get(key)
        return lookup.get(value.lower()) if isinstance(value, str) else None

    x, y, series = resolve("x"), resolve("y"), resolve("series")
    if chart_type == "table":
        return ChartSpec(y_format=y_format)
    if chart_type == "hit_list":
        if not rows and columns != HIT_LIST_COLUMNS:
            return ChartSpec(y_format=y_format)
        rank_by, rank_limit, context = raw.get("rank_by"), raw.get("rank_limit"), raw.get("context")
        if (columns != HIT_LIST_COLUMNS or rank_by not in ("units", "value")
                or isinstance(rank_limit, bool) or not isinstance(rank_limit, int) or not 1 <= rank_limit <= 5000
                or not isinstance(context, str) or not context.strip()):
            logger.warning("Invalid hit list specification.")
            raise HTTPException(status_code=502, detail="ヒットリストの指定を確認できませんでした。")
        return ChartSpec(type="hit_list", rank_by=rank_by, rank_limit=rank_limit, context=context.strip())
    if chart_type == "price_map":
        if not rows:
            return ChartSpec(y_format=y_format)
        context = raw.get("context")
        if columns not in (PRICE_MAP_COLUMNS, PRICE_MAP_COMPARE_COLUMNS) or not isinstance(context, str) or not context.strip():
            logger.warning("Invalid price map specification.")
            raise HTTPException(status_code=502, detail="PriceMapの指定を確認できませんでした。条件を明確にして再送信してください。")
        compare_label = None
        if columns == PRICE_MAP_COMPARE_COLUMNS:
            compare_label = raw.get("compare_label")
            if not isinstance(compare_label, str) or not compare_label.strip() or len(compare_label) > 200:
                logger.warning("Invalid price map comparison label.")
                raise HTTPException(status_code=502, detail="PriceMapの比較基準を確認できませんでした。条件を明確にして再送信してください。")
            compare_label = compare_label.strip()
        brand_order = raw.get("brand_order")
        if brand_order is not None:
            if (not isinstance(brand_order, list) or len(brand_order) > 5000
                    or any(not isinstance(brand, str) or not brand.strip() or len(brand) > 256 for brand in brand_order)):
                logger.warning("Invalid price map brand order.")
                raise HTTPException(status_code=502, detail="PriceMapのブランドの並び順を確認できませんでした。")
            brand_order = [brand.strip() for brand in brand_order]
            if len({brand.lower() for brand in brand_order}) != len(brand_order):
                logger.warning("Duplicate brands in price map brand order.")
                raise HTTPException(status_code=502, detail="PriceMapのブランドの並び順が重複しています。")
        return ChartSpec(type="price_map", context=context.strip(), brand_order=brand_order, compare_label=compare_label)
    if chart_type == "model_map":
        if not rows:
            return ChartSpec(y_format=y_format)

        def resolve_dimensions(key: str) -> list[str] | None:
            values = raw.get(key)
            if not isinstance(values, list) or not values:
                return None
            result = []
            for value in values:
                name = lookup.get(value.lower()) if isinstance(value, str) else None
                if not name:
                    return None
                result.append(name)
            return result

        row_dimensions = resolve_dimensions("row_dimensions")
        column_dimensions = resolve_dimensions("column_dimensions")
        model = resolve("model")
        context = raw.get("context")
        names = (row_dimensions or []) + (column_dimensions or []) + ([model] if model else []) + ([y] if y else [])
        if (not row_dimensions or not column_dimensions or not model
                or (raw.get("y") is not None and not y)
                or (y and raw.get("y_format") not in ("number", "percent"))
                or len(names) != len(set(names))
                or not isinstance(context, str) or not context.strip()):
            logger.warning("Invalid model map specification.")
            raise HTTPException(status_code=502, detail="モデルマップの指定を確認できませんでした。条件を明確にして再送信してください。")
        row_indices = [columns.index(name) for name in row_dimensions]
        column_indices = [columns.index(name) for name in column_dimensions]
        model_index = columns.index(model)
        value_index = columns.index(y) if y else None
        seen: set[tuple[Any, ...]] = set()
        row_keys: set[tuple[Any, ...]] = set()
        column_keys: set[tuple[Any, ...]] = set()
        for row in rows:
            row_key = tuple(row[index] for index in row_indices)
            column_key = tuple(row[index] for index in column_indices)
            model_name = row[model_index]
            value = row[value_index] if value_index is not None else None
            dimensions = (*row_key, *column_key)
            if (any(isinstance(item, bool) or not isinstance(item, (str, int, float, type(None)))
                    or (isinstance(item, float) and not math.isfinite(item)) for item in dimensions)
                    or (model_name is not None and not isinstance(model_name, str))
                    or (value is not None and (isinstance(value, bool) or not isinstance(value, (int, float))
                                               or not math.isfinite(value)))):
                logger.warning("Invalid model map result row.")
                raise HTTPException(status_code=502, detail="モデルマップの集計結果を確認できませんでした。条件を明確にして再送信してください。")
            key = (*dimensions, model_name)
            if key in seen:
                logger.warning("Duplicate model map result row.")
                raise HTTPException(status_code=502, detail="モデルマップの区分が重複しています。条件を明確にして再送信してください。")
            seen.add(key)
            row_keys.add(row_key)
            column_keys.add(column_key)
        if len(row_keys) * len(column_keys) > 20000:
            raise HTTPException(status_code=422, detail="モデルマップの区分が多すぎます。条件を絞って再送信してください。")
        return ChartSpec(type="model_map", row_dimensions=row_dimensions, column_dimensions=column_dimensions,
                         model=model, y=y, y_format=y_format, context=context.strip())
    if chart_type == "map":
        if not rows:
            return ChartSpec(y_format=y_format)
        location = resolve("location")
        slice_column = resolve("slice")
        mode = raw.get("map_mode")
        context = raw.get("context")
        if (not x or not y or not location or y in (x, location)
                or mode not in ("bubble", "pie") or raw.get("y_format") not in ("number", "percent")
                or not isinstance(context, str) or not context.strip()
                or (mode == "bubble" and (raw.get("series") is not None or raw.get("slice") is not None))
                or (mode == "pie" and (not series or not slice_column or y_format != "number"
                                        or len({x, location, y, series, slice_column}) != len({x, location}) + 3))):
            logger.warning("Invalid map specification.")
            raise HTTPException(status_code=502, detail="地図の指定を確認できませんでした。条件を明確にして再送信してください。")
        x_idx, location_idx, y_idx = (columns.index(name) for name in (x, location, y))
        series_idx = columns.index(series) if series else None
        slice_idx = columns.index(slice_column) if slice_column else None
        groups: dict[Any, dict[str, Any]] = {}
        seen: set[tuple[Any, Any, Any]] = set()
        for row in rows:
            group, place, value = row[x_idx], row[location_idx], row[y_idx]
            part = row[series_idx] if series_idx is not None else None
            amount = row[slice_idx] if slice_idx is not None else None
            if (any(item is not None and not isinstance(item, str) for item in (group, place, part))
                    or isinstance(value, bool) or not isinstance(value, (int, float))
                    or not math.isfinite(value) or value < 0
                    or (slice_idx is not None and (isinstance(amount, bool) or not isinstance(amount, (int, float))
                                                   or not math.isfinite(amount) or amount < 0))):
                logger.warning("Invalid map result row.")
                raise HTTPException(status_code=502, detail="地図の集計結果を確認できませんでした。条件を明確にして再送信してください。")
            key = (group, place, part)
            if key in seen:
                logger.warning("Duplicate map result row.")
                raise HTTPException(status_code=502, detail="地図の区分が重複しています。条件を明確にして再送信してください。")
            seen.add(key)
            entry = groups.setdefault(group, {"total": value, "parts": {}})
            if not math.isclose(entry["total"], value, rel_tol=1e-8, abs_tol=1e-8):
                logger.warning("Inconsistent map total.")
                raise HTTPException(status_code=502, detail="地図の地域別合計が一致しません。条件を明確にして再送信してください。")
            if slice_idx is not None:
                previous = entry["parts"].get(part)
                if previous is not None and not math.isclose(previous, amount, rel_tol=1e-8, abs_tol=1e-8):
                    logger.warning("Inconsistent map slice.")
                    raise HTTPException(status_code=502, detail="地図の内訳の集計が一致しません。条件を明確にして再送信してください。")
                entry["parts"][part] = amount
        if any(sum(group["parts"].values()) > group["total"] + max(1e-8, abs(group["total"]) * 1e-8)
               for group in groups.values()):
            logger.warning("Map slices exceed total.")
            raise HTTPException(status_code=502, detail="地図の内訳が地域別合計を超えています。条件を明確にして再送信してください。")
        return ChartSpec(type="map", x=x, y=y, series=series, location=location,
                         map_mode=mode, slice=slice_column, y_format=y_format, context=context.strip())
    if chart_type == "trellis":
        if not rows:
            return ChartSpec(y_format=y_format)
        x_order = raw.get("x_order")
        if x_order is not None and x_order not in ("price_asc", "price_desc", "result"):
            logger.warning("Invalid trellis column order.")
            raise HTTPException(status_code=502, detail="トレリスチャートの列の並び順を確認できませんでした。")
        facet_row = resolve("facet_row")
        total_row = lookup.get("__trellis_total_row")
        total_column = lookup.get("__trellis_total_column")
        context = raw.get("context")
        if (not x or not y or not series or not facet_row or not total_row or not total_column
                or len({x, y, series, facet_row, total_row, total_column}) != 6
                or raw.get("y_format") not in ("number", "percent")
                or not isinstance(context, str) or not context.strip()):
            logger.warning("Invalid trellis specification.")
            raise HTTPException(status_code=502, detail="トレリスチャートの指定を確認できませんでした。条件を明確にして再送信してください。")
        x_idx, y_idx, series_idx, facet_idx, row_idx, column_idx = (
            columns.index(name) for name in (x, y, series, facet_row, total_row, total_column)
        )
        cells: set[tuple[Any, Any, Any, int, int]] = set()
        series_values: set[Any] = set()
        row_values: set[Any] = set()
        column_values: set[Any] = set()
        for row in rows:
            row_flag, column_flag = row[row_idx], row[column_idx]
            value = row[y_idx]
            if (row_flag not in (0, 1) or column_flag not in (0, 1)
                    or (row_flag == 1 and row[facet_idx] is not None)
                    or (column_flag == 1 and row[x_idx] is not None)
                    or (value is not None and (isinstance(value, bool) or not isinstance(value, (int, float))))):
                logger.warning("Invalid trellis result row.")
                raise HTTPException(status_code=502, detail="トレリスチャートの集計結果を確認できませんでした。条件を明確にして再送信してください。")
            key = (row[series_idx], row[facet_idx], row[x_idx], int(row_flag), int(column_flag))
            if key in cells:
                logger.warning("Duplicate trellis result cell.")
                raise HTTPException(status_code=502, detail="トレリスチャートの区分が重複しています。条件を明確にして再送信してください。")
            cells.add(key)
            series_values.add(row[series_idx])
            if not row_flag:
                row_values.add(row[facet_idx])
            if not column_flag:
                column_values.add(row[x_idx])
        required = {(value, None, None, 1, 1) for value in series_values}
        required.update((series_value, row_value, None, 0, 1)
                        for series_value, row_value, _, row_flag, _ in cells if not row_flag)
        required.update((series_value, None, column_value, 1, 0)
                        for series_value, _, column_value, _, column_flag in cells if not column_flag)
        if not required.issubset(cells):
            logger.warning("Trellis result is missing totals.")
            raise HTTPException(status_code=502, detail="トレリスチャートの合計を取得できませんでした。条件を明確にして再送信してください。")
        if (len(row_values) + 1) * (len(column_values) + 1) * len(series_values) > 100000:
            raise HTTPException(status_code=422, detail="トレリスチャートの区分が多すぎます。条件を絞って再送信してください。")
        return ChartSpec(type="trellis", x=x, y=y, series=series, facet_row=facet_row, x_order=x_order,
                         y_format=y_format, context=context.strip())
    if chart_type == "heatmap":
        if not rows:
            return ChartSpec(y_format=y_format)
        change = resolve("change")
        total_row = lookup.get("__heatmap_total_row")
        total_column = lookup.get("__heatmap_total_column")
        change_format = raw.get("change_format")
        color_mode = raw.get("color_mode")
        context = raw.get("context")
        if (
            not x or not y or not series or not total_row or not total_column
            or len({x, y, series, total_row, total_column}) != 5
            or color_mode not in ("value", "change")
            or (color_mode == "change" and (not change or change in (x, y, series, total_row, total_column)
                                            or change_format not in ("point", "percent")))
            or (color_mode == "value" and (raw.get("change") is not None or change_format is not None))
            or not isinstance(context, str) or not context.strip()
        ):
            logger.warning("Invalid heatmap specification.")
            raise HTTPException(status_code=502, detail="ヒートマップの指定を確認できませんでした。条件を明確にして再送信してください。")
        x_idx, y_idx, series_idx, row_idx, column_idx = (
            columns.index(name) for name in (x, y, series, total_row, total_column)
        )
        change_idx = columns.index(change) if change else None
        cells: set[tuple[Any, Any, int, int]] = set()
        row_values: set[Any] = set()
        column_values: set[Any] = set()
        for row in rows:
            row_flag, column_flag = row[row_idx], row[column_idx]
            if (
                row_flag not in (0, 1) or column_flag not in (0, 1)
                or (row_flag == 1 and row[series_idx] is not None)
                or (column_flag == 1 and row[x_idx] is not None)
                or any(value is not None and (isinstance(value, bool) or not isinstance(value, (int, float)))
                       for value in (row[y_idx], row[change_idx] if change_idx is not None else None))
                or (color_mode == "value" and row[y_idx] is not None and row[y_idx] < 0)
            ):
                logger.warning("Invalid heatmap result row.")
                raise HTTPException(status_code=502, detail="ヒートマップの集計結果を確認できませんでした。条件を明確にして再送信してください。")
            key = (row[series_idx], row[x_idx], int(row_flag), int(column_flag))
            if key in cells:
                logger.warning("Duplicate heatmap result cell.")
                raise HTTPException(status_code=502, detail="ヒートマップの区分が重複しています。条件を明確にして再送信してください。")
            cells.add(key)
            if not row_flag:
                row_values.add(row[series_idx])
            if not column_flag:
                column_values.add(row[x_idx])
        required = {(None, None, 1, 1)}
        required.update((value, None, 0, 1) for value in row_values)
        required.update((None, value, 1, 0) for value in column_values)
        if not required.issubset(cells):
            logger.warning("Heatmap result is missing totals.")
            raise HTTPException(status_code=502, detail="ヒートマップの合計を取得できませんでした。条件を明確にして再送信してください。")
        return ChartSpec(type="heatmap", x=x, y=y, series=series, y_format=y_format,
                         color_mode=color_mode, change=change, change_format=change_format, context=context.strip())
    if not x or not y or x == y or not rows:
        return ChartSpec(y_format=y_format)
    y_index = columns.index(y)
    if not all(row[y_index] is None or isinstance(row[y_index], (int, float)) for row in rows):
        return ChartSpec(y_format=y_format)
    if series in (x, y):
        series = None
    if chart_type in ("stacked_bar", "stacked_bar_100", "marimekko") and not series:
        chart_type = "bar"
    if chart_type in ("pie", "donut"):
        series = None
    return ChartSpec(type=chart_type, x=x, y=y, series=series, y_format=y_format)


def history_messages(request: ChatRequest) -> list[ChatCompletionMessageParam]:
    messages: list[ChatCompletionMessageParam] = []
    for message in request.messages:
        if message.role == "user":
            messages.append({"role": "user", "content": message.content})
        else:
            content = message.content
            if message.sql:
                content = f"{content}\n\n（この回答で実行したSQL）\n{message.sql}"
            messages.append({"role": "assistant", "content": content})
    return messages


def complete(client: OpenAI, deployment: str, messages: list[ChatCompletionMessageParam], json_mode: bool = False) -> str:
    options: dict[str, Any] = {
        "model": deployment,
        "messages": messages,
        "max_completion_tokens": 4096,
        "reasoning_effort": "medium",
    }
    if json_mode:
        options["response_format"] = {"type": "json_object"}
    completion = client.chat.completions.create(**options)
    content = completion.choices[0].message.content if completion.choices else None
    if not content or not content.strip():
        logger.warning("Azure OpenAI returned an empty response.")
        raise HTTPException(status_code=502, detail="AIから空の応答が返されました。再送信してください。")
    return content


def summary_input(
    question: str, title: str, result: dict[str, Any], coverage: str = "", integer_columns: list[str] | None = None
) -> str:
    display_columns = integer_columns or []
    display_indexes = [result["columns"].index(column) for column in display_columns]
    lines = [",".join([*result["columns"], *(f"{column}__display" for column in display_columns)])]
    size = len(lines[0])
    for row in result["rows"]:
        display_values = [
            None if row[index] is None else int(Decimal(str(row[index])).to_integral_value(rounding=ROUND_HALF_UP))
            for index in display_indexes
        ]
        line = ",".join("" if value is None else str(value) for value in [*row, *display_values])
        size += len(line) + 1
        if size > MAX_SUMMARY_CHARS:
            break
        lines.append(line)
    shown = len(lines) - 1
    note = ""
    if shown < result["row_count"] or result["truncated"]:
        note = f"\n（結果{result['row_count']}行{'以上' if result['truncated'] else ''}のうち先頭{shown}行のみ。全体についての断定は避けること）"
    period = f"データの収録期間:\n{coverage}\n" if coverage else ""
    hit_totals = ""
    if "hit_periods" in result:
        hit_totals = ("\n各期間の市場全体と表示上位の合計（units=数量、value=金額）:\n"
                      + json.dumps(result["hit_periods"], ensure_ascii=False)
                      + "\n注意: " + " / ".join(result["hit_warnings"]) + "\n")
    display_column_names = ", ".join(display_columns) or "なし"
    return (f"質問: {question}\n分析タイトル: {title}\n{period}実行SQL:\n{result['sql']}\n"
            f"台数・金額として整数表示する列: {display_column_names}\n"
            f"{hit_totals}\n集計結果（CSV、元の値と整数表示用の__display列）:\n" + "\n".join(lines) + note)


def normalize_integer_columns(raw: Any, columns: list[str], rows: list[list[Any]], chart: ChartSpec) -> list[str]:
    def invalid(reason: str) -> NoReturn:
        logger.warning("Invalid integer display columns: %s", reason)
        raise HTTPException(status_code=502, detail="台数・金額の表示形式を確認できませんでした。再送信してください。")

    if not isinstance(raw, list):
        invalid("expected an array")
    lookup = {column.lower(): column for column in columns}
    result: list[str] = []
    for name in raw:
        column = lookup.get(name.lower()) if isinstance(name, str) else None
        if not column or column in result:
            invalid("unknown or duplicate column")
        if (column == chart.y and chart.y_format == "percent") or column == chart.change:
            invalid("percentage or change-rate column")
        index = columns.index(column)
        if any(row[index] is not None and (isinstance(row[index], bool) or not isinstance(row[index], (int, float)))
               for row in rows):
            invalid("non-numeric column")
        result.append(column)
    return result


def apply_style_patch(current: ChartStyle, patch: Any, reset: Any = False) -> tuple[ChartStyle, list[str]]:
    """Merge the planner's partial style into the conversation style, skipping invalid keys."""
    values = {} if reset is True else current.model_dump()
    applied = ["reset"] if reset is True else []
    if patch is None:
        return ChartStyle(**values), applied
    if not isinstance(patch, dict):
        logger.warning("Ignored a non-object style patch.")
        return ChartStyle(**values), applied
    for key, value in patch.items():
        if key not in ChartStyle.model_fields:
            logger.warning("Ignored an unknown style key: %s", key)
            continue
        if key == "series_colors" and isinstance(value, dict):
            colors = dict(values.get("series_colors") or {})
            changed = False
            for name, color in value.items():
                if not isinstance(name, str) or not name.strip() or not (
                        color is None or (isinstance(color, str) and HEX_COLOR.fullmatch(color))):
                    logger.warning("Ignored an invalid series color.")
                    continue
                for existing in [existing for existing in colors if existing.lower() == name.strip().lower()]:
                    del colors[existing]
                if color is not None:
                    colors[name.strip()] = color
                changed = True
            if not changed:
                continue
            value = colors or None
        candidate = {**values, key: value}
        try:
            ChartStyle(**candidate)
        except ValidationError:
            logger.warning("Ignored an invalid style value for %s.", key)
            continue
        values = candidate
        applied.append(key)
    return ChartStyle(**values), applied


def run_analysis(client: OpenAI, deployment: str, request: ChatRequest) -> ChatResponse:
    try:
        snapshot = datastore.snapshot()
        schema = datastore.schema_text(snapshot)
        coverage = datastore.coverage_text(snapshot)
    except QueryError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    try:
        if isinstance(datastore, DatabricksStore):
            remote_documents = datastore.knowledge_documents_for_prompt()
        else:
            remote_documents = knowledge_admin.documents_for_prompt() if knowledge_admin.is_configured else None
    except KnowledgeAdminError as error:
        raise HTTPException(status_code=503, detail="DatabricksのMarkdownナレッジを取得できませんでした。") from error
    except QueryError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    system = PLANNER_PROMPT.format(
        engine=datastore.engine,
        products=" / ".join(ENABLED_PRODUCTS),
        pending_products=" / ".join(p for p in PRODUCTS if p not in ENABLED_PRODUCTS) or "未登録の商品",
        knowledge=load_knowledge(KNOWLEDGE_DIR, remote_documents) or "（なし）",
        schema=schema,
        coverage=coverage or "（期間キーの収録範囲を取得できません。スキーマの値とナレッジを確認すること）",
        style=json.dumps((request.style or ChartStyle()).model_dump(), ensure_ascii=False),
    )
    conversation: list[ChatCompletionMessageParam] = [{"role": "system", "content": system}, *history_messages(request)]

    try:
        plan_text = complete(client, deployment, conversation, json_mode=True)
        plan = parse_json_object(plan_text)
    except PlanError as error:
        logger.warning("Planner output could not be parsed: %s", error)
        raise HTTPException(status_code=502, detail="AIの応答を解釈できませんでした。質問を言い換えて再送信してください。") from error

    style, applied_style = apply_style_patch(request.style or ChartStyle(), plan.get("style"), plan.get("style_reset"))
    if plan.get("action") == "style":
        if not applied_style:
            return ChatResponse(
                reply="指定された見た目を反映できませんでした。色・配色・文字の大きさ・小数の桁数・数値ラベルを指定してください。",
                style=request.style or ChartStyle(),
            )
        reply = plan.get("reply") if isinstance(plan.get("reply"), str) and plan["reply"].strip() else "見た目を変更しました。"
        return ChatResponse(reply=reply, style=style, restyle=True)

    if plan.get("action") != "query" or not isinstance(plan.get("sql"), str) or not plan["sql"].strip():
        reply = plan.get("reply") if isinstance(plan.get("reply"), str) else ""
        if not reply.strip():
            raise HTTPException(status_code=502, detail="AIから空の応答が返されました。再送信してください。")
        return ChatResponse(reply=reply, style=style)

    try:
        result = datastore.run_query(plan["sql"], snapshot)
    except QueryError as error:
        logger.info("Query failed, requesting a repair: %s", error)
        repair = [
            *conversation,
            {"role": "assistant", "content": plan_text},
            {"role": "user", "content": REPAIR_PROMPT.format(sql=plan["sql"], error=str(error)[:2000])},
        ]
        try:
            plan = parse_json_object(complete(client, deployment, repair, json_mode=True))
            if plan.get("action") != "query" or not isinstance(plan.get("sql"), str):
                raise PlanError("repair did not return a query")
            result = datastore.run_query(plan["sql"], snapshot)
        except (PlanError, QueryError) as retry_error:
            logger.warning("Query repair failed: %s", retry_error)
            raise HTTPException(
                status_code=422,
                detail="データの集計に失敗しました。条件を具体的にして再送信してください。",
            ) from retry_error

    title = plan.get("title") if isinstance(plan.get("title"), str) and plan["title"].strip() else "分析結果"
    chart_plan = plan.get("chart")
    if isinstance(chart_plan, dict) and chart_plan.get("type") in ("heatmap", "trellis", "map", "model_map", "price_map", "hit_list") and result["truncated"]:
        raise HTTPException(status_code=422, detail="グラフの結果が上限を超えました。条件を絞って再送信してください。")
    price_bands, price_warnings = None, None
    if isinstance(chart_plan, dict) and chart_plan.get("type") == "price_map" and result["rows"]:
        result, price_bands, price_warnings = prepare_price_map(result)
    hit_periods, hit_warnings = None, None
    if isinstance(chart_plan, dict) and chart_plan.get("type") == "hit_list" and result["rows"]:
        hit_config = normalize_chart(chart_plan, HIT_LIST_COLUMNS, [])
        assert hit_config.rank_by is not None and hit_config.rank_limit is not None
        result, hit_periods, hit_warnings = prepare_hit_list(result, hit_config.rank_by, hit_config.rank_limit)
    if isinstance(chart_plan, dict) and chart_plan.get("type") == "hit_list" and hit_periods is None:
        chart = ChartSpec()
    else:
        chart = normalize_chart(chart_plan, result["columns"], result["rows"])
    if chart.type == "price_map":
        chart.price_bands, chart.warnings = price_bands, price_warnings
        chart.price_country, chart.price_currency = result["price_map_country"], result["price_map_currency"]
    if chart.type == "hit_list":
        chart.hit_periods = [HitListPeriod(**period) for period in hit_periods]
        chart.warnings = hit_warnings
        chart.hit_country, chart.hit_currency = result["hit_country"], result["hit_currency"]
    if chart.type == "price_map":
        integer_columns = ["units"]
    elif chart.type == "hit_list":
        integer_columns = ["units", "value"]
    else:
        try:
            integer_columns = normalize_integer_columns(plan.get("integer_columns"), result["columns"], result["rows"], chart)
        except HTTPException:
            classification = [
                *conversation,
                {"role": "assistant", "content": json.dumps(plan, ensure_ascii=False)},
                {"role": "user", "content": (
                    "integer_columnsを確認できませんでした。実行済みSQLは変更せず、最終結果の列だけから"
                    "整数表示する台数・売上金額の列を選んでください。ASPやシェア・増減率は除外します。"
                    '該当がなければ空配列とし、{"integer_columns": [...]} のJSONだけを返してください。'
                    f"\n最終結果の列: {json.dumps(result['columns'], ensure_ascii=False)}"
                )},
            ]
            try:
                corrected = parse_json_object(complete(client, deployment, classification, json_mode=True))
            except PlanError as error:
                logger.warning("Integer display column response could not be parsed: %s", error)
                raise HTTPException(status_code=502, detail="台数・金額の表示形式を確認できませんでした。再送信してください。") from error
            integer_columns = normalize_integer_columns(corrected.get("integer_columns"), result["columns"], result["rows"], chart)
    question = request.messages[-1].content
    if chart.type == "hit_list" and result["row_count"] == 0:
        reply = "条件に該当するランキング対象モデルがありませんでした。市場全体の合計を表示します。"
    elif result["row_count"] == 0:
        reply = "条件に該当するデータがありませんでした。期間や対象の条件を見直してください。"
    else:
        reply = complete(
            client,
            deployment,
            [
                {"role": "system", "content": SUMMARY_PROMPT},
                {"role": "user", "content": summary_input(question, title, result, coverage, integer_columns)},
            ],
        )
    return ChatResponse(
        reply=reply,
        analysis=Analysis(title=title, chart=chart, integer_columns=integer_columns, style=style, **result),
        style=style,
    )


@app.post("/api/chat", response_model=ChatResponse)
def chat(request: ChatRequest) -> ChatResponse:
    endpoint, api_key, deployment = get_configuration()
    if not all((endpoint, api_key, deployment)):
        raise HTTPException(
            status_code=503,
            detail="Azure OpenAIが未設定です。バックエンドの環境設定を確認してください。",
        )
    try:
        with OpenAI(
            base_url=endpoint.rstrip("/") + "/",
            api_key=api_key,
            timeout=60.0,
            max_retries=0,
        ) as client:
            return run_analysis(client, deployment, request)
    except DataSourceError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    except APITimeoutError as error:
        logger.warning("Azure OpenAI request timed out.")
        raise HTTPException(status_code=504, detail="AIの応答がタイムアウトしました。再送信してください。") from error
    except APIConnectionError as error:
        logger.warning("Azure OpenAI connection failed.")
        raise HTTPException(status_code=502, detail="AIサービスに接続できませんでした。ネットワークを確認してください。") from error
    except APIStatusError as error:
        logger.warning("Azure OpenAI returned HTTP %s.", error.status_code)
        detail = {
            400: "AIサービスがリクエストを受け付けませんでした。質問を短くするか、表現を変えて再送信してください。",
            401: "AIサービスの認証に失敗しました。サーバー側のAPI設定を確認してください。",
            403: "AIサービスへのアクセスが拒否されました。サーバー側のアクセス設定を確認してください。",
            404: "AIの接続先が見つかりません。サーバー側の接続先・デプロイ設定を確認してください。",
            429: "AIサービスが混み合っているか、利用上限に達しました。時間をおいて再送信してください。",
        }.get(error.status_code, "AIサービスでエラーが発生しました。時間をおいて再送信してください。")
        raise HTTPException(status_code=503 if error.status_code == 429 else 502, detail=detail) from error


def mount_frontend(app: FastAPI) -> None:
    directory = os.getenv("FRONTEND_DIST_DIR")
    if directory:
        app.mount("/", StaticFiles(directory=directory, html=True), name="frontend")


mount_frontend(app)
