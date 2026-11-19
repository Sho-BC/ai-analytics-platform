# GSM 市場分析AI

参考画像のホーム画面を再現した、React / Vite + FastAPI のチャット型データ分析アプリです。
質問をAI（Azure OpenAI）がSQLに変換し、DuckDBで集計した結果をグラフ・表と解説で返します（Databricks Genieのイメージ）。

## フォルダ構成

- `frontend`: 日本語チャットUI。Markdown・表表示、送信中止、設定、新しい会話に対応。
- `backend`: Azure OpenAI 接続API。APIキーはブラウザに渡しません。
- `data`: 元データ（`*.xlsx`）。各ファイルの先頭シートを、ファイル名から作ったテーブル名（例: `tv-market-test-data.xlsx` → `tv_market_test_data`）で読み込みます。1行目は英数字・アンダースコアの列名にしてください。ファイルの更新は次の質問から反映されます。読み込みに失敗した場合、古いデータで分析せずエラーを返します。元データは Git で管理しません（`.gitignore` で除外）。クローン後は各自で配置してください。
- `knowledge`: AI向けナレッジ（`.md` / `.txt`、サブフォルダ含む）。`data_knowledge` にカラムの意味、`analysis_knowledge` に分析ルール（指標・シェアの分母・期間の解釈・グラフの選び方）を置き、質問ごとにAIへ渡します。実際の収録期間や各列の値はナレッジに固定せず、データから取得します。

## API設定

`backend\.env.example` を `backend\.env` にコピーして設定してください。
`backend\.env` が存在しない場合は、プロジェクトの隣にある `..\test\backend\.env` を参照します。`test` を別の場所に置く場合は、`backend\.env` を用意してください。
プロセスの環境変数は、どちらのファイルの設定より優先されます。

必要な変数: `AZURE_OPENAI_ENDPOINT`、`AZURE_OPENAI_API_KEY`、`AZURE_OPENAI_DEPLOYMENT`。
接続先は既存アプリと同じ Azure OpenAI v1 URL（`https://.../openai/v1/`）です。
`.env` はGit管理対象外です。APIキーをフロントエンドの環境変数に入れないでください。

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
- エラー時は質問が入力欄に戻るため、編集・再送信できます。
- 右上の設定からAPI設定状態の確認と新しい会話の開始ができます。
- 会話はメモリ上のみ保持し、ページ再読み込みで消えます。質問は4,000文字、会話は30往復までです。
- 会話は設定したAzure OpenAIに送信されます。機密データを送る前に社内の利用ルールを確認してください。

## 分析の流れ

1. 会話履歴・ナレッジ・実データのスキーマと収録期間をもとに、AIがSQLとグラフ指定（JSON）を作成します。列の値は40種類以下なら一覧、それより多い場合は種類数と最小・最大を渡します。`YEARMONTH` の最小・最大は収録期間の範囲であり、途中の月がすべて存在するとは限りません。データと無関係な質問には文章で回答します。
2. SQLはSELECT文1つのみ許可し、ファイルアクセス不可・20秒でタイムアウトするインメモリのDuckDBで実行します（最大5,000行）。失敗時はエラー内容を渡して1回だけ修正させます。
3. 集計結果と実データの収録期間を使ってAIが解説を作成し、画面にはグラフ（棒・積み上げ・100%積み上げ・折れ線・円・マリメッコ／カーペットチャート）、データ表、CSVダウンロード、実行SQLを表示します。1回の分析では、SQL作成・実行・解説に同じ時点のデータを使用します。
4. 前の回答のSQLを履歴としてAIに渡すため、「日本だけに絞って」などの追加質問ができます。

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
