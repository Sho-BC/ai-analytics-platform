# GSM 市場分析AI

参考画像のホーム画面を再現した、React / Vite + FastAPI のチャット型データ分析アプリです。
質問をAI（Azure OpenAI）がSQLに変換し、DuckDB（ローカルExcel）またはDatabricks SQL（AIビュー）で集計した結果をグラフ・表と解説で返します（Databricks Genieのイメージ）。

- 台数・売上金額は集計後に四捨五入して画面に整数で表示します。ASPなどの平均単価やシェア・増減率には適用しません。集計・順位・シェアの計算は元の精度で行い、CSVにも丸める前の値を出力します。

## フォルダ構成

- `frontend`: 日本語チャットUI。Markdown・表表示、送信中止、設定、新しい会話に対応。
- `backend`: Azure OpenAI 接続API。APIキーはブラウザに渡しません。
- `data\local\raw`: Azure Blobに置くRawデータを想定した、ローカル取込テスト用フォルダーです。現在は空で、Gitには `.gitkeep` だけを含めます。
- `data\local\ai_sample`: AI用Viewの代替としてチャット分析をローカル検証するExcelです。Gitでは管理せず、クローン後に各自で配置してください。
- `functions`: BlobからPostgreSQLへ取り込むAzure Functionsプロジェクトの配置先です。取込仕様が決まり次第実装します。
- `databricks\pipelines`: Databricksの取り込み・AI用View生成処理（PySpark Notebook）。WorkspaceにImportして使います（下記「Databricksパイプライン」）。
- `knowledge`: AI向けナレッジ（`.md` / `.txt`、サブフォルダ含む）。`data_knowledge` にカラムの意味、`analysis_knowledge` に分析ルール（指標・シェアの分母・期間の解釈・グラフの選び方）を置き、質問ごとにAIへ渡します。実際の収録期間や各列の値はナレッジに固定せず、データから取得します。

### データの配置と選択

```text
data\
  local\
    raw\
      TV\
        Monthly\
        Weekly\
    ai_sample\
      TV\
        Monthly\
          tv-market-monthly-test-data.xlsx
        Weekly\
          tv-market-weekly-test-data.xlsx
      BAR\
        Monthly\
        Weekly\
```

- チャットアプリは `data\local\ai_sample` のExcelだけを読み、`data\local\raw` は読みません。各Excelの先頭シートを読み込みます。1行目は英数字・アンダースコアの列名にしてください。Excelの一時ファイル（`~$` で始まるもの）は無視します。
- SQLテーブル名はDatabricksのAIビューと同じ `<商品>_<粒度>` です。例: `TV\Monthly\tv-market-monthly-test-data.xlsx` → `tv_monthly`。商品・粒度のフォルダーにはExcelを1つだけ置いてください（2つ以上あるとエラー）。`ai_sample` 直下のExcelはファイル名からテーブル名を作ります。
- 現在はBARのデータがないため、BARフォルダーは読み込まずAIにも提示しません（`backend\analytics.py` の `ENABLED_PRODUCTS` で有効化）。商品の指定がない質問はTVとして扱います。
- 商品と粒度はフォルダーから取得してAIへ渡します。質問・会話履歴からMonthly／Weeklyを判断し、判断できないときは聞き返します。追加質問は前の粒度を引き継ぎ、明示された変更を優先します。
- 「先月の週別推移」は期間が先月、粒度はWeeklyです。必要な商品・粒度が未登録なら別のデータで代用しません。MonthlyとWeeklyを単純に合算しません。
- データのナレッジは商品別に `knowledge\data_knowledge\TV\`・`knowledge\data_knowledge\BAR\` に置きます。無効な商品（現在はBAR）のフォルダーはAIに渡しません。共通の分析ルールは `knowledge\analysis_knowledge` に置きます。
- TVのMonthly／Weeklyはカラムがほぼ共通のため、ナレッジは `knowledge\data_knowledge\TV\market_data.md` に統合し、Weekly固有の列（`WEEK`・`YEARWEEK`・`PRODUCTGROUP`）と週の定義を別セクションに記載しています。データが存在しないフォルダーは空のままで構いません。
- ファイルの更新・追加・移動は次の質問から反映されます。読み込みに失敗した場合、古いデータで分析せずエラーを返します。
- `data\local` 配下はローカル専用データで、Azureへのデプロイには含めません。本番アプリはDatabricksのAIビューを参照します。BlobからDatabricksへの取り込みは今後整備します。

## API設定

`backend\.env.example` を `backend\.env` にコピーして設定してください。
プロセスの環境変数は、`.env` の設定より優先されます。

必要な変数: `AZURE_OPENAI_ENDPOINT`、`AZURE_OPENAI_API_KEY`、`AZURE_OPENAI_DEPLOYMENT`。
接続先は既存アプリと同じ Azure OpenAI v1 URL（`https://.../openai/v1/`）です。
`.env` はGit管理対象外です。APIキーをフロントエンドの環境変数に入れないでください。

### データの接続先（DATA_SOURCE）

| 値 | 参照するデータ |
| --- | --- |
| `local`（既定） | `data\local\ai_sample` のExcelをDuckDBで集計 |
| `databricks` | SQLウェアハウス経由で設定済みカタログの `ai` のビュー（`tv_monthly` など）を集計 |

`databricks` の場合は次も設定します。値はDatabricksの「SQLウェアハウス」→ 対象のウェアハウス →「接続の詳細」で確認できます。

| 変数 | 内容 |
| --- | --- |
| `DATABRICKS_SERVER_HOSTNAME` | サーバーのホスト名（例: `adb-xxxx.xx.azuredatabricks.net`） |
| `DATABRICKS_HTTP_PATH` | HTTPパス（例: `/sql/1.0/warehouses/xxxx`） |
| `DATABRICKS_CLIENT_ID` / `DATABRICKS_CLIENT_SECRET` | 本番推奨。DatabricksサービスプリンシパルのOAuth M2M認証情報 |
| `DATABRICKS_TOKEN` | 開発用PAT。OAuth M2Mが設定されている場合はそちらを優先 |
| `DATABRICKS_CATALOG` / `DATABRICKS_SCHEMA` | 本番は `dbw_gfkpoc_prod_jpe` / `ai` を設定。未指定時の既定は `hemk_ai_platform` / `ai` |

- **Azure Container Apps本番ではOAuth M2Mを使います。** Databricksに専用サービスプリンシパルを作成し、OAuthシークレットを発行します。アプリは有効期間1時間のアクセストークンを自動更新します。OAuthシークレット自体は最大730日で期限切れになるため、Azure Key Vaultに保管し、期限前に更新してください。PAT（ユーザー個人トークン）の14日期限には依存しません。
- OAuthシークレットは `sql` スコープに限定します。チャット用サービスプリンシパルには対象SQLウェアハウスの利用権限、設定したカタログ・`ai` スキーマの利用権限と対象AIビューのSELECT権限、および `knowledge.ai_documents` のSELECT権限だけを付与します。Rawと列設定テーブルへの権限は付与しません。
- Container Appsでは、`DATABRICKS_CLIENT_SECRET` と `AZURE_OPENAI_API_KEY` をContainer AppsのシークレットまたはKey Vault参照として登録し、環境変数にシークレット参照を設定します。値をDockerイメージ、ソースコード、リポジトリへ含めないでください。
- スキーマ（列・列の説明・値の一覧）は10分ごとに取り直します（`DATABRICKS_SCHEMA_REFRESH_SECONDS`）。集計は毎回最新のビューに対して実行します。
- 列の説明はビューの列コメント（`knowledge.ai_view_columns` の `description`）をAIに渡します。
- AIが作るSQLは、`ai` スキーマのビューだけを参照するSELECT 1文に制限します（ファイル読み取り・外部通信・AI関数は不可）。本番ではトークンの持ち主（サービスプリンシパル）に `ai` スキーマのSELECT権限だけを付与してください。
- SQLウェアハウスが停止中の場合、最初の質問は起動待ちで時間がかかります。

### ナレッジ管理画面（開発中）

サイドバーの「ナレッジ管理」から、Databricksの `knowledge.ai_view_columns` とMarkdownナレッジを編集できます。

- Markdownナレッジは `knowledge.ai_documents` に保存され、保存後のチャットから使われます。初期データは「リポジトリから取り込む」で登録します。パスは `analysis_knowledge/` または `data_knowledge/TV/`・`data_knowledge/BAR/` 配下に限定されます。
- 列設定を保存してもAIビューは自動更新されません。「反映」から実行するDatabricks Jobを別途用意し、データセット選択に対応した最新版の `databricks\simple\02_build_ai_view.py` を実行するJobのIDを `DATABRICKS_KNOWLEDGE_JOB_ID` に設定してください。画面で選んだ `dataset_id` をJobパラメーターとして渡します。Jobが旧版のNotebookを指したままでは、週次を選んでも月次が処理される可能性があります。画面はJobを開始し、完了状態はDatabricksのJobs画面で確認します。
- シンプル版のAIビュー更新は `COPY *` で既存の権限を保持します。Unity Catalogのマネージドビューと Databricks Runtime 18.3以降が必要です。既存ビューを置き換える場合、Jobの実行者にはビューのオーナーまたは `MANAGE` 権限が必要で、置換後のオーナーはJobの実行者になります。
- 既存の分析用サービスプリンシパルには書き込み権限を追加せず、管理用に別のOAuthサービスプリンシパルを用意します。管理用IDには、対象SQLウェアハウスの利用権限、対象カタログと `knowledge` スキーマの利用権限、`knowledge.ai_view_columns` の読み書き、`knowledge.ai_documents` の作成・読み書き、反映用Jobの実行権限を付与してください。チャットのナレッジ読込は読み取り専用の分析用サービスプリンシパルで行います。
- 管理用サービスプリンシパルのOAuthシークレットには `sql` と `jobs` の両スコープを指定します。スコープは発行後に変更できません。SQL操作は `sql`、Job起動は `jobs` のみを要求します。
- `.env.example` の `DATABRICKS_ADMIN_CLIENT_ID` / `DATABRICKS_ADMIN_CLIENT_SECRET` と `DATABRICKS_KNOWLEDGE_JOB_ID` を設定します。Databricks書き込み設定がない場合、管理画面は利用できません。
- 管理画面は「設定」横のメニューから開き、PoC用パスワード `admin` を画面内だけで判定します。管理画面を閉じるか再読込すると再入力が必要です。これは誤操作防止用の表示制限で、認証・アクセス制御ではありません。パスワードは配信コードから確認でき、管理APIにもパスワード検証はありません。`KNOWLEDGE_ADMIN_ENABLED=true` にすると管理APIを直接操作できるため、信頼できる利用者だけが使うテストデータのPoCに限定し、外部公開環境では別途Container Appsの認証・アクセス制限を設定してください。実データを扱う本番ではEntra ID等の認証・認可が必要です。API有効化の初期値は `false` です。
- Container Appsで管理機能を使うには、再デプロイ後に `KNOWLEDGE_ADMIN_ENABLED=true`、`DATABRICKS_ADMIN_CLIENT_ID`、シークレット参照の `DATABRICKS_ADMIN_CLIENT_SECRET`、反映用の `DATABRICKS_KNOWLEDGE_JOB_ID` を設定します。チャット用サービスプリンシパルとは別の管理用認証情報が必要です。
- 設定メニューのライト／ダークモードはCookie（`theme`、有効期限1年）でブラウザごとに保持します。グラフの色・数値の判読性を保つため、分析結果パネルは両モードで明るい背景を使います。

## Azure Container Apps向けコンテナ

- ルートの `Dockerfile` は、画面・API・`knowledge` を1つのイメージにまとめます。画面と `/api` は同じURLから提供し、コンテナの待受ポートは `8000` です。
- `DATA_SOURCE` のイメージ既定値は `databricks` です。上記のDatabricks接続設定とAzure OpenAI設定をContainer Appsに指定します。シークレットはContainer AppsのシークレットまたはKey Vault参照で渡し、PATは本番に設定しません。
- `.dockerignore` により、ローカルの `.env`、Excelデータ、仮想環境やGit履歴をビルド対象に含めません。ナレッジファイルはイメージに含まれるため、変更後はイメージの再ビルド・再デプロイが必要です。
- 現在のアプリ自体には利用者ログインがありません。パブリック公開前にContainer Appsの認証とアクセス制限を設定してください。DatabricksへのOAuth認証とは別の設定です。
- AI呼び出しの `reasoning_effort` は `medium` を指定します。モデル比較（12問×3回）では、GPT-6.1-Terraで応答時間の中央値がGPT-6.1-Solの約半分になり、グラフの数値はSolと一致しました。

## 起動（Windows / PowerShell）

このフォルダをカレントディレクトリにして実行します。

バックエンド:

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8001
```

別のターミナルでフロントエンド:

```powershell
cd frontend
npm.cmd install
npm.cmd run dev
```

ブラウザで <http://127.0.0.1:5174> を開きます。
既存testアプリと競合しないよう、APIは8001、UIは5174を使用しています。
ポート使用中の場合は既存プロセスを止めず、起動設定を調整してください。
フロントエンドは `/api` をバックエンドにプロキシするため、CORSの開放は不要です。
開発用・ローカル利用を前提としています。共有・外部公開前には認証や利用制限が必要です。
`npm.cmd run preview` は静的ビルドの表示用で、APIプロキシは開発サーバーのみです。

## 操作

- 例のボタンをクリックすると質問を入力欄にセットします。編集して送信できます。
- Enterで送信、Shift + Enterで改行。日本語変換確定のEnterは送信しません。
- 応答待ちの停止ボタンでブラウザ側の待機を中止します。AI側の処理・課金停止は保証しません。
- 中止・エラー時の質問は会話上に残り、次の質問には未回答だったことを含めて引き継がれます。エラーは画面に表示されます。
- 右上の設定からAPI設定状態の確認と新しい会話の開始ができます。
- サイドバーの「ナレッジ管理」はDatabricks接続・管理機能を有効にしたローカル開発向けです。
- 会話はメモリ上のみ保持し、ページ再読み込みで消えます。質問は4,000文字、会話は30往復までです。
- 回答待ちの間も次の質問を入力できます。送信は回答後に行います。送信中止・エラー時も入力中の下書きを保持します。
- 会話は設定したAzure OpenAIに送信されます。機密データを送る前に社内の利用ルールを確認してください。

## 分析の流れ

1. 会話履歴・ナレッジ・実データのスキーマ（商品・粒度を含む）と収録期間をもとに、AIがSQLとグラフ指定（JSON）を作成します。列の値は40種類以下なら一覧、それより多い場合は種類数と最小・最大を渡します。`YEARMONTH` / `YEARWEEK` の最小・最大は実在する期間キーの範囲であり、途中の期間がすべて存在するとは限りません。データと無関係な質問には文章で回答します。
2. SQLはSELECT文1つのみ許可し、最大5,000行を返します。ローカルではファイルアクセス不可・20秒でタイムアウトするインメモリのDuckDB、Databricksでは `ai` スキーマのビューのみ・120秒でタイムアウトするSQLウェアハウスで実行します。失敗時はエラー内容を渡して1回だけ修正させます。
3. 集計結果と実データの収録期間を使ってAIが解説を作成し、画面にはグラフ（棒・積み上げ・100%積み上げ・折れ線・円・マリメッコ／カーペットチャート・ヒートマップ・トレリスチャート・世界地図）、モデルマップ、PriceMap、ヒットリスト、データ表、CSVダウンロード、実行SQLを表示します。1回の分析では、SQL作成・実行・解説に同じ時点のデータを使用します。
   カーペットチャートでは、名前が列内に収まらない区分を列の下に引き出し線付きで表示します。
4. 前の回答のSQLを履歴としてAIに渡すため、「日本だけに絞って」などの追加質問ができます。

ヒートマップは、増減を表示する場合は増加を青、減少を赤で示し、増減がない場合は値の大きさを青の濃淡で示します。行・列の合計は元データから集計し、色の濃さは区分別セルの最大値または最大増減幅を基準とします。増減を求められても比較期間が不明な場合は聞き返します。結果が上限を超えた場合や合計を含む形式が不正な場合は、誤った図を表示せずエラーを返します。

ヒートマップ・トレリス・モデルマップなどの行にインチ帯や画面サイズを使う場合、AIは指定がなければ大きい順に並べるSQLを作成します。不明区分は最後にし、質問で並び順を指定した場合はそちらを優先します。

トレリスチャートは行・列の各区分に系列ごとの棒グラフを表示します。行・列・系列・指標は質問で指定でき、すべての系列で色を統一し、棒の尺度は全セルで共通です。価格帯を列にする場合、指定がなければ左から価格の低い順に表示し、並び順の指定があれば優先します。行・列・全体の合計を元データから計算し、拡大・縮小やスクロールに対応します。描画対象が100,000本を超える場合や集計結果が取得上限を超える場合は、条件の絞り込みを求めます。

世界地図は国・地域別または広域別の値を、面積が規模に比例するバブルや内訳付きの円で示します。円の割合の分母は地域の全体で、表示しない内訳は残余として示します。地点は概算で、広域は対象国・地域の代表点の平均です。位置を特定できない国・地域は警告し、一覧とデータ表で値を確認できます。拡大・縮小、スクロール、内訳の確認に対応します。地図データはアプリに同梱し、外部の地図サービスにはデータを送信しません。

モデルマップは、行と列に指定した複数の区分の交点に、該当モデルと数値を並べます。背景の色分けはなく、区分や数値はチャットで指定できます。拡大・縮小、スクロールに対応し、CSVは元の縦持ち集計結果を出力します。結果の取得上限や20,000セルの表示上限を超える場合は、条件の絞り込みを求めます。

PriceMapは対象国・期間のモデルを、表示通貨によるモデル平均ASPの価格帯別に、ブランドごとに表示します。ブランドの表示順は質問で指定でき、指定外のブランドは後ろに残ります。標準は現地通貨で、米ドル・円・ユーロも質問で指定できます。数量・金額シェアの分母は表示ブランドを絞る前の対象市場全体です。価格帯は対象国の全収録期間に現れた表示通貨の `PRICE_RANGE` のラベルを読み取り、下限以上・上限未満で判定します。ラベルが欠ける、解釈できない、区分が重なる、ASPを算出できない場合は「価格帯不明」に残します。価格帯を交互に色分けし、拡大・縮小とスクロールに対応します。CSVはモデル別の縦持ち結果です。集計の取得上限や30,000セルの表示上限を超える場合は条件の絞り込みを求めます。

「前月比で」「前年同月と比較して」「先週比で」のように比較を指定すると、各数値の下に差分を表示します。Unit・ASPは増減率（%）、Unit Share・Value Shareは差（pt）で、増加・減少はヒートマップの増減色の文字で示します。比較期間は当期と同じ粒度（月次同士・週次同士）に限ります。価格帯は当期のASPで判定し、比較期間のASPでは別の価格帯になるモデルに「価格帯変更」、比較期間に実績がないモデルに「新規」を付けます。比較期間にだけあるモデルは表示せず件数を示し、比較期間が未収録の場合は差分なしで表示します。CSVには差分列（`units_change_pct`・`unit_share_diff`・`value_share_diff`・`asp_change_pct`・`compare_status`）が加わります。

ヒットリストは1国の期間別に、数量または金額でモデルを順位付けし、ブランド色・ASP・パネル・解像度・市場全体に対するシェアを表示します。通貨は現地通貨が標準で、米ドル・円・ユーロを指定できます。標準は上位10位で同順位はすべて表示し、順位と件数はチャットで指定できます。集約型番と型番非公開・不明は順位から除外し、市場合計には含めます。市場合計と上位合計、拡大・縮小とスクロールに対応し、CSVは表示上位の縦持ち結果です。集計の取得上限や10,000カードの表示上限を超える場合は条件の絞り込みを求めます。

グラフの見た目はチャットで変更できます。指定できるのは、配色テーマ（鮮やか・落ち着いた色・パステル・青の濃淡・色覚配慮）、系列・ブランドごとの色、ヒートマップの増加・減少の色、PriceMapの黄色い価格帯の背景色、文字の大きさ（0.5〜2倍）、ASPなどの小数桁数とシェア・増減率の小数桁数（0〜4桁）、数値ラベルの表示・非表示です。棒・折れ線・円では値、マリメッコでは区分のシェア、トレリスでは値、世界地図では国名の表示を切り替えます。見た目だけの指定ではSQLを再実行せず、直前のグラフを描き直します。設定は同じ会話の以降のグラフにも引き継がれ、「見た目を元に戻して」で標準に戻ります。台数・売上金額は常に整数表示です。グラフの大きさは画面上の拡大・縮小を使います。凡例の位置、線の太さ、フォントの種類、画面全体の背景色などはチャットから変更できません。

AIの解説やSQLが誤る可能性があるため、重要な数値は「実行したSQL」とデータ表で確認してください。
## 検証

```powershell
cd frontend
npm.cmd run build
```

バックエンドテストはFastAPIのTestClientが使用する `httpx`（OpenAIの依存パッケージ）で動作します。
実APIに接続せず、SQL生成・実行・修正の流れ、SQLの安全制限、グラフ指定の補正、入力制約、未設定、AIエラーを検証します。

```powershell
cd backend
.\.venv\Scripts\python.exe -m unittest -v
```

## Databricksパイプライン

### シンプル版（まずはこちら）

`databricks\simple` のSQLとNotebookを使います。
現在は本番カタログ `dbw_gfkpoc_prod_jpe` を指定しています。`02_build_ai_view.py` は `catalog` パラメーターで本番 `dbw_gfkpoc_prod_jpe` または開発 `dbw_gfkpoc_dev` を選択でき、Raw・マスタ・列設定・AIビューの作成先をまとめて切り替えます。それ以外のSQL・Notebookを別環境で使う場合は、SQL内のカタログ名とNotebook冒頭の `CATALOG` を変更してください。

開発用ビュー反映Jobは本番とは別に作成し、`catalog=dbw_gfkpoc_dev` をJobパラメーターに明示してください。`dataset_id` は管理画面から渡す月次・週次の選択を使います。互換性のため、`catalog` を指定しない場合の既定値は本番です。開発用Notebookを手動実行する場合も、先に設定セルで `catalog` を開発に選び、参照先・作成先を確認してください。「すべて実行」は確認前に使いません。開発用Jobの実行ユーザーには開発カタログに必要な権限だけを付与し、本番への書き込みを許可しないでください。NotebookのコードはGitで共通管理し、開発用フォルダーに配置して検証後、同じ版を本番へ反映します。

| ファイル | 内容 |
| --- | --- |
| `00_create_ai_view_columns.sql` | 初回のみSQLエディタで実行。AIビューの列設定（ナレッジ）`knowledge.ai_view_columns` を作成し、TV月次の初期設定を登録。既に利用中の場合は再実行しない |
| `00_seed_tv_weekly_columns.sql` | 既存の列設定テーブルにTV週次の初期設定を登録。`tv_weekly` の設定が既にある場合は追加しない |
| `00_create_price_tier_threshold.sql` | 初回のみSQLエディタで実行。`master` スキーマとBF/SP閾値マスタ `master.price_tier_threshold` を作成し、初期値を登録 |
| `00_create_location_sales_company.sql` | 初回のみSQLエディタで実行。地域・国ごとの販社マスタ `master.location_sales_company` を作成し、初期値を登録 |
| `01_load_raw.py` | 選択したデータセットの `TV/Monthly/` または `TV/Weekly/` に置いたExcel（1ファイル）の全列を、対応する `raw.tv_monthly` または `raw.tv_weekly` に積み上げ。文字列の空欄は `n.a.` で補完。集計値以外の全列をキーに重複を除き、同じキーの行は新しいファイルの値で置き換え。週次は `WEEK` と `YEARWEEK` もキーに含める |
| `01_prepare_csv_replacement.py` | CSVによるRaw全件入れ替え用の一時Notebook。型・マスタを検証し、CSVの全行（明細のため同じ値の行も別の記録として保持）で、既存Rawを変更せず反映候補を作成 |
| `02_build_ai_view.py` | 選択したデータセットの有効な列設定（列名・型・説明）に `FSMC` / `IS_BF` / `IS_SP` を加え、対応するAIビューを作成。`FSMC` は `AREA`・`LOCATION` で販社マスタから付与。BF/SPはRawの行単位ASPと閾値を比較し、集約・非公開モデルは対象外 |

CSVでRawの全件を入れ替える手順:

1. 準備から反映まで、他のRaw取込とAIビューの列設定・BF/SPマスタ・販社マスタの変更を止めます。現在のRawを別テーブルにバックアップします。以下の名前が既にある場合は上書きせず、別名にしてください。バックアップにも適切なアクセス権を設定します。
   ```sql
   CREATE TABLE dbw_gfkpoc_prod_jpe.raw.tv_monthly_before_csv AS
   SELECT * FROM dbw_gfkpoc_prod_jpe.raw.tv_monthly;
   CREATE TABLE dbw_gfkpoc_prod_jpe.raw.tv_weekly_before_csv AS
   SELECT * FROM dbw_gfkpoc_prod_jpe.raw.tv_weekly;
   ```
2. 元のCSVを保持したまま、月次・週次のCSVをそれぞれVolumeの `TV/Monthly/`、`TV/Weekly/` 直下にアップロードします。アップロードにはVolumeの `WRITE VOLUME` と親スキーマ・カタログの利用権限が必要です。Databricksの画面からは1ファイル5 GBまでアップロードでき、それ以上はDatabricks SDKなどを利用します。既存のExcelはこのNotebookからは読みません。CSVはヘッダー付き、カンマ区切り、二重引用符で囲む形式を想定します。
3. `01_prepare_csv_replacement.py` をWorkspaceにインポートし、最初のセルを実行してウィジェットを表示します。`dataset_id` とCSVファイルの完全なパスを設定し、残りのセルを順に実行します。`encoding=auto` で文字コードを特定できない場合は、作成元に確認して `UTF-8` または `CP932` を指定します。月次・週次を別々に実行します。実行者にはVolumeの読み取りとRawスキーマの `CREATE TABLE`、Raw・マスタ・列設定の `SELECT` が必要です。
   - 実データは旧Excelから推定されたDECIMALの桁数に収まらないため、候補では集計値（`UNITS`・`VALUE_IN_*`・`RATE_IN_*`・`ASP_IN_*`）をDOUBLEにします。`DISPLAY_SIZE` は `77+` などの区分を含むためSTRINGにします。
   - 実行前に、列設定の `DISPLAY_SIZE` の型をSTRINGに変更しておきます。DOUBLEのままだとNotebookが止まります。
     ```sql
     UPDATE dbw_gfkpoc_prod_jpe.knowledge.ai_view_columns
     SET data_type = 'STRING'
     WHERE dataset_id IN ('tv_monthly', 'tv_weekly') AND column_name = 'DISPLAY_SIZE';
     ```
4. 出力されたCSV行数、候補の行数・期間・台数合計を元データの管理値と比較し、マスタ未登録の警告も確認します。CSVは販売明細のため、集計値以外が同じ行や全列が同じ行も別の記録として全行取り込みます（該当する組の数は参考表示）。CSVの列がRawと異なる、型変換で値が失われる、または候補の行数がCSVと異なる場合はエラーで止まります。NotebookはRawを更新しません。
5. 反映直前に `DESCRIBE HISTORY <Rawテーブル> LIMIT 1` と `DESCRIBE HISTORY <候補テーブル> LIMIT 1` を実行し、それぞれNotebook出力のバージョンと一致することを確認します。異なる場合は候補を使わず準備し直します。確認後、Notebookが出力する `CREATE OR REPLACE TABLE ... AS SELECT * FROM ...` を月次・週次ごとに実行します。列の型が変わるため `INSERT OVERWRITE` は使えません。`REPLACE` はテーブルの履歴と付与済みの権限を保持します。権限エラーになる場合は、Rawのオーナーが実行します。**CSVにない既存行はすべて削除されます。** 月次と週次を同時に切り替えることはできません。
6. AIビューの `DISPLAY_SIZE` をSTRINGにするため、ビュー生成Job（`02_build_ai_view.py`）を `tv_monthly` と `tv_weekly` でそれぞれ実行します。その後、Raw・AIビュー・候補の件数と台数合計、`FSMC` のNULL、BF/SP判定を確認します。管理画面のナレッジ（`market_data.md` の `DISPLAY_SIZE`）も更新します。問題があれば、対応するバックアップから `CREATE OR REPLACE TABLE <Rawテーブル> AS SELECT * FROM <バックアップテーブル>` で型ごと戻し、列設定の `DISPLAY_SIZE` をDOUBLEに戻してビュー生成Jobを再実行します。戻す際は反映後の更新も上書きされます。
7. 確認が済んだらNotebook出力に表示された `csv_input_...` と `csv_ready_...` のステージングテーブルを個別に削除できます。これらは自動削除されない永続テーブルです。古いExcelを読み込む `01_load_raw.py` を再実行すると、旧データが混入する可能性があります。

週次を追加する手順:

1. 既存の `knowledge.ai_view_columns` に対し、`00_seed_tv_weekly_columns.sql` を実行します。月次の初期化SQLは再実行しません。
2. DatabricksのVolume `/Volumes/dbw_gfkpoc_prod_jpe/raw/landing/TV/Weekly/` に週次Excelを1ファイルだけ配置します。このVolumeは別途作成したAzure Blobとは異なります。
3. 更新済みの `01_load_raw.py` と `02_build_ai_view.py` をDatabricksのWorkspaceにインポートします。各Notebookの最初の設定セルを実行し、表示される `dataset_id` で `tv_weekly` を選択してから設定セルを再実行します。出力に週次の読み込み元・保存先が表示されたことを確認し、残りのセルを順番に実行します。初期値は `tv_monthly` のため、確認前に「すべて実行」はしないでください。
4. `01` で `raw.tv_weekly`、`02` で `ai.tv_weekly` を作成し、件数・週番号・小数を確認します。分析用サービスプリンシパルには新しいビューへの `SELECT` 権限が必要です。アプリのスキーマは定期的に再取得されます。

BF/SP判定を追加する場合は、事前に `00_create_price_tier_threshold.sql` を実行して閾値マスタを作成します。月次・週次のビューを再生成するJob実行者には `master.price_tier_threshold` の `SELECT` が必要です。BF/SPの定義と判定方法は `knowledge/data_knowledge/TV/market_data.md` を参照してください。

販社（FSMC）を追加する場合は、事前に `00_create_location_sales_company.sql` を実行して販社マスタを作成し、Job実行者に `master.location_sales_company` の `SELECT` を付与します。Rawの `AREA`・`LOCATION` の組み合わせがマスタにない行は `FSMC` が NULL になり、`02` の出力に注意として表示されます。

ExcelはDatabricks標準のExcel読み込み（Databricks Runtime 17.1以上またはサーバーレス）で読みます。

### 管理テーブルを使う版

実行前に `hemk_ai_platform` カタログを用意してください。各Notebookの `catalog` の初期値です。

`databricks\pipelines` のファイルを、Databricks Workspaceの同じフォルダに置きます（`pipeline_utils.py` は「ファイル」、それ以外はNotebook）。

| ファイル | 内容 |
| --- | --- |
| `00_setup` | `raw` / `ai` / `knowledge` / `ops` スキーマ、`raw.landing`（Excel置き場）・`ops.staging` Volume、管理テーブル、TV月次・週次のデータセット定義を作成 |
| `01_load_raw` | `raw.landing/<source_dir>/` に置いた最新版Excel（1フォルダ1ファイル）を全列文字列のまま `raw.<テーブル>` に上書きし、前回からの変化を `ops.raw_schema_changes` に記録。内容が同じファイルはスキップ |
| `02_build_ai_views` | `ops.ai_view_columns` の公開済み設定（列・名前・型・説明）を検証し、`ai.<View>` を作成 |
| `90_seed_ai_view_columns` | 初回のみ。Rawの列からTV用の初期カラム設定を登録（既存設定は上書きしない） |

初回は `00_setup` → Excel配置 → `01_load_raw` → `90_seed_ai_view_columns` → `02_build_ai_views` の順に実行します。
ジョブでは `01_load_raw` → `02_build_ai_views` をデータセットごとに実行します。Spark非依存の処理は次のテストで確認できます。

```powershell
.\backend\.venv\Scripts\python.exe -m unittest discover -s databricks\tests -v
```
