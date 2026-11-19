import json
import logging
import os
import re
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Literal

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from openai import APIConnectionError, APIStatusError, APITimeoutError, OpenAI
from openai.types.chat import ChatCompletionMessageParam
from pydantic import BaseModel, Field, field_validator, model_validator

from analytics import DataStore, QueryError, load_knowledge

PROJECT_ROOT = Path(__file__).resolve().parent.parent
LOCAL_ENV = PROJECT_ROOT / "backend" / ".env"
REFERENCE_ENV = PROJECT_ROOT.parent / "test" / "backend" / ".env"
DATA_DIR = PROJECT_ROOT / "data"
KNOWLEDGE_DIR = PROJECT_ROOT / "knowledge"
load_dotenv(LOCAL_ENV if LOCAL_ENV.is_file() else REFERENCE_ENV)

logger = logging.getLogger(__name__)
datastore = DataStore(DATA_DIR)


@asynccontextmanager
async def lifespan(_: FastAPI):
    try:
        datastore.ensure_loaded()
    except QueryError:
        logger.warning("Data is not available at startup.")
    yield


app = FastAPI(title="GSM Market Analysis Chat API", lifespan=lifespan)

CHART_TYPES = ("bar", "stacked_bar", "stacked_bar_100", "line", "pie", "donut", "marimekko", "table")
MAX_SUMMARY_CHARS = 60000

PLANNER_PROMPT = """あなたはGSM 市場分析AIです。ユーザーの質問を、DuckDBで実行するSQLに変換するアナリストです。
以下のデータ定義・分析ナレッジ・スキーマに従ってください。

# ナレッジ
{knowledge}

# スキーマ（実データから取得）
{schema}

# 収録期間（実データのYEARMONTHの最小〜最大）
{coverage}

# 出力形式
必ず次のJSONオブジェクトだけを出力してください。
{{
  "action": "query" または "reply",
  "reply": "action=replyのときの日本語の回答（Markdown可）。queryのときは空文字",
  "sql": "action=queryのときのDuckDB SQL（SELECT文1つ）",
  "title": "グラフ・表のタイトル（日本語、条件がわかるように）",
  "chart": {{
    "type": "bar | stacked_bar | stacked_bar_100 | line | pie | donut | marimekko | table",
    "x": "X軸（カテゴリ・期間）の列名",
    "y": "値の列名",
    "series": "系列（凡例）の列名。不要ならnull",
    "y_format": "number または percent"
  }}
}}

# ルール
- データの集計・比較・推移・シェアなどを求められたら action=query にする。
- 挨拶、使い方の質問、データと無関係な質問、条件があいまいで集計できない場合は action=reply にする。
- データにない項目を求められたら action=reply で、利用できる項目を説明する。数値を推測・捏造しない。
- 収録期間と各列の実在する値は実データから取得した情報を基準とする。期間の最小〜最大は途中の月がすべて存在する保証ではない。
- 値の一覧が省略されている場合は、範囲だけで値の有無を断定せず、必要に応じてSQLで実データを確認する。
- SQLは読み取り専用のSELECT（WITH可）1文のみ。テーブルはスキーマに記載のものだけを使う。
- 列には英数字とアンダースコアの別名を付ける（例: month, brand, units, share_pct）。
- 結果はグラフ用の縦持ち（x列・series列・y列）にし、ORDER BYで表示順を指定する。期間は時系列順にする。
- y_formatは、シェアなど0〜100のパーセント値ならpercent、それ以外はnumber。
- 円グラフの指定は pie（innerRadius=0）、ドーナツグラフの指定は donut（innerRadius>0）とする。
- 「マリメッコチャート」「カーペットチャート」「メッコチャート」「モザイクチャート」はすべて marimekko。
  x = 列（幅）にする区分、series = 列内で積み上げる区分、y = 数量または金額の実数（シェアではない）にする。
- 会話の前の分析（SQL）を踏まえた追加の質問には、前のSQLを修正して答える。"""

REPAIR_PROMPT = """前回のSQLの実行でエラーになりました。エラー内容を踏まえてSQLを修正し、同じJSON形式で出力してください。
SQL:
{sql}
エラー:
{error}"""

SUMMARY_PROMPT = """あなたはGSM 市場分析AIです。SQLの集計結果をもとに、ユーザーの質問への回答を日本語のMarkdownで書いてください。
- 冒頭で、集計条件（期間・指標・対象・シェアの分母など）を簡潔に示す。
- SQLで期間を限定しない場合は対象テーブルの「データの収録期間」を使い、絞り込みがないことへの注意書きは書かない。期間を限定する場合や複数テーブルを結合する場合はSQLの集計期間を示し、収録期間と混同しない。
- 収録期間の最小〜最大は途中の月がすべて存在する保証ではない。集計期間が特定できない場合は推測しない。
- 主要なポイントを3〜5個の箇条書きで示す（上位・変化・特徴など）。
- 数値は集計結果に含まれる値だけを使い、推測や捏造をしない。シェアは小数1桁の%、変化はptで表す。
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


class ChatRequest(BaseModel):
    messages: list[ChatMessage] = Field(min_length=1, max_length=60)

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


class ChartSpec(BaseModel):
    type: Literal["bar", "stacked_bar", "stacked_bar_100", "line", "pie", "donut", "marimekko", "table"] = "table"
    x: str | None = None
    y: str | None = None
    series: str | None = None
    y_format: Literal["number", "percent"] = "number"


class Analysis(BaseModel):
    title: str
    sql: str
    columns: list[str]
    rows: list[list[Any]]
    row_count: int
    truncated: bool
    chart: ChartSpec


class ChatResponse(BaseModel):
    reply: str
    analysis: Analysis | None = None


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
    return {"status": "ok", "configured": all(get_configuration()), "data": datastore.status()}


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
    options: dict[str, Any] = {"model": deployment, "messages": messages, "max_completion_tokens": 4096}
    if json_mode:
        options["response_format"] = {"type": "json_object"}
    completion = client.chat.completions.create(**options)
    content = completion.choices[0].message.content if completion.choices else None
    if not content or not content.strip():
        logger.warning("Azure OpenAI returned an empty response.")
        raise HTTPException(status_code=502, detail="AIから空の応答が返されました。再送信してください。")
    return content


def summary_input(question: str, title: str, result: dict[str, Any], coverage: str = "") -> str:
    lines = [",".join(result["columns"])]
    size = len(lines[0])
    for row in result["rows"]:
        line = ",".join("" if value is None else str(value) for value in row)
        size += len(line) + 1
        if size > MAX_SUMMARY_CHARS:
            break
        lines.append(line)
    shown = len(lines) - 1
    note = ""
    if shown < result["row_count"] or result["truncated"]:
        note = f"\n（結果{result['row_count']}行{'以上' if result['truncated'] else ''}のうち先頭{shown}行のみ。全体についての断定は避けること）"
    period = f"データの収録期間:\n{coverage}\n" if coverage else ""
    return f"質問: {question}\n分析タイトル: {title}\n{period}実行SQL:\n{result['sql']}\n\n集計結果（CSV）:\n" + "\n".join(lines) + note


def run_analysis(client: OpenAI, deployment: str, request: ChatRequest) -> ChatResponse:
    try:
        snapshot = datastore.snapshot()
        schema = datastore.schema_text(snapshot)
        coverage = datastore.coverage_text(snapshot)
    except QueryError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    system = PLANNER_PROMPT.format(
        knowledge=load_knowledge(KNOWLEDGE_DIR) or "（なし）",
        schema=schema,
        coverage=coverage or "（YEARMONTHの収録期間を取得できません）",
    )
    conversation: list[ChatCompletionMessageParam] = [{"role": "system", "content": system}, *history_messages(request)]

    try:
        plan_text = complete(client, deployment, conversation, json_mode=True)
        plan = parse_json_object(plan_text)
    except PlanError as error:
        logger.warning("Planner output could not be parsed: %s", error)
        raise HTTPException(status_code=502, detail="AIの応答を解釈できませんでした。質問を言い換えて再送信してください。") from error

    if plan.get("action") != "query" or not isinstance(plan.get("sql"), str) or not plan["sql"].strip():
        reply = plan.get("reply") if isinstance(plan.get("reply"), str) else ""
        if not reply.strip():
            raise HTTPException(status_code=502, detail="AIから空の応答が返されました。再送信してください。")
        return ChatResponse(reply=reply)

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
    chart = normalize_chart(plan.get("chart"), result["columns"], result["rows"])
    question = request.messages[-1].content
    if result["row_count"] == 0:
        reply = "条件に該当するデータがありませんでした。期間や対象の条件を見直してください。"
    else:
        reply = complete(
            client,
            deployment,
            [
                {"role": "system", "content": SUMMARY_PROMPT},
                {"role": "user", "content": summary_input(question, title, result, coverage)},
            ],
        )
    return ChatResponse(
        reply=reply,
        analysis=Analysis(title=title, chart=chart, **result),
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
