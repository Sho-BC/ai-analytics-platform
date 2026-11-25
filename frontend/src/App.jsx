import { useEffect, useRef, useState } from "react";
import Markdown from "react-markdown";
import remarkCjkFriendly from "remark-cjk-friendly";
import remarkGfm from "remark-gfm";
import AnalysisResult from "./AnalysisResult.jsx";
import KnowledgeAdmin from "./KnowledgeAdmin.jsx";

const suggestions = [
  {
    icon: "chart",
    label: "TV市場のブランド別販売数量シェアの月別推移を分析する",
    prompt: "TV市場の直近6か月のブランド別販売数量シェアの推移を、横軸を月にした100%積み上げ縦棒グラフで表示してください",
  },
  {
    icon: "bars",
    label: "TV市場のブランド×インチ帯の販売数量シェアをカーペットチャートで分析する",
    prompt: "TV市場の先月の販売数量シェアを、横軸をインチ帯、色分けをブランドにしたカーペットチャートで表示してください",
  },
];
const maxMessages = 60;
const sidebarStorageKey = "sidebarOpen";
const isMobile = () => window.matchMedia("(max-width: 760px)").matches;

function Icon({ name, ...props }) {
  const paths = {
    chart: (
      <>
        <path d="M4 3v18h18" />
        <path d="m6 15 5-5 4 3 7-9" />
        <path d="M18 4h4v4" />
      </>
    ),
    bars: (
      <>
        <path d="M4 20V4m0 16h17" />
        <path d="M8 16v-5m5 5V7m5 9V4" />
      </>
    ),
    settings: (
      <>
        <path d="m9.4 3-.7 2.2-2 .9-2.1-.7-1.8 3.1 1.6 1.6-.2 2.3-1.6 1.6 1.8 3.1 2.2-.6 1.9 1.1.6 2.2h3.6l.7-2.2 2-.9 2.1.7 1.8-3.1-1.6-1.6.2-2.3 1.6-1.6-1.8-3.1-2.2.6-1.9-1.1-.6-2.2Z" />
        <circle cx="11.2" cy="11.4" r="3.3" />
      </>
    ),
    sidebar: (
      <>
        <rect x="3" y="4" width="18" height="16" rx="3" />
        <path d="M9 4v16" />
      </>
    ),
    newChat: (
      <>
        <path d="M11 4H6a3 3 0 0 0-3 3v11a3 3 0 0 0 3 3h11a3 3 0 0 0 3-3v-5" />
        <path d="M17.5 3.5a2.1 2.1 0 0 1 3 3L13 14l-4 1 1-4Z" />
      </>
    ),
    menu: <path d="M4 7h16M4 12h16M4 17h16" />,
    knowledge: (
      <>
        <path d="M5 4.5A2.5 2.5 0 0 1 7.5 2H20v17H7.5A2.5 2.5 0 0 0 5 21.5z" />
        <path d="M5 4.5v17M9 7h7M9 11h7" />
      </>
    ),
    arrow: <path d="M12 21V4m-7 7 7-7 7 7" />,
    close: <path d="m6 6 12 12M6 18 18 6" />,
    stop: <rect x="6.5" y="6.5" width="11" height="11" rx="2" fill="currentColor" stroke="none" />,
  };
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" {...props}>
      {paths[name]}
    </svg>
  );
}

async function readResponse(response) {
  let payload;
  try {
    payload = await response.json();
  } catch {
    throw new Error("サーバーの応答を読み取れませんでした。バックエンドの起動を確認してください。");
  }
  if (!response.ok) {
    throw new Error(
      typeof payload.detail === "string"
        ? payload.detail
        : "リクエストを処理できませんでした。入力内容を確認してください。",
    );
  }
  return payload;
}

function Settings({ busy, onReset, onClose, triggerRef }) {
  const dialogRef = useRef(null);
  const [connection, setConnection] = useState(null);
  const [error, setError] = useState("");

  useEffect(() => {
    const dialog = dialogRef.current;
    dialog.showModal();
    const controller = new AbortController();
    fetch("/api/health", { signal: controller.signal })
      .then(readResponse)
      .then(setConnection)
      .catch((failure) => {
        if (failure.name !== "AbortError") {
          setError("接続状態を取得できませんでした。バックエンドの起動を確認してください。");
        }
      });
    return () => {
      controller.abort();
      dialog.close();
      triggerRef.current?.focus();
    };
  }, []);

  return (
    <dialog ref={dialogRef} className="settings-dialog" onCancel={(event) => {
      event.preventDefault();
      onClose();
    }} onKeyDown={(event) => {
      if (event.key === "Escape") {
        event.preventDefault();
        onClose();
      }
    }} onClick={(event) => {
      if (event.target !== event.currentTarget) return;
      const bounds = event.currentTarget.getBoundingClientRect();
      if (event.clientX < bounds.left || event.clientX > bounds.right || event.clientY < bounds.top || event.clientY > bounds.bottom) {
        onClose();
      }
    }} aria-labelledby="settings-title">
      <div className="dialog-heading">
        <h2 id="settings-title">設定</h2>
        <button className="icon-button" onClick={onClose} aria-label="設定を閉じる" autoFocus>
          <Icon name="close" />
        </button>
      </div>
      <section className="connection-section">
        <h3>AI 接続</h3>
        {error ? <p role="alert" className="error-text">{error}</p> : (
          <p role="status">
            <span className={`status-dot ${connection?.configured ? "ready" : ""}`} />
            {!connection ? "設定状態を確認中..." : connection.configured ? "Azure OpenAI 設定済み" : "Azure OpenAI 未設定"}
          </p>
        )}
        <p className="settings-note">API情報はサーバー側で管理しています。設定済みの表示はAPIへの疎通を保証するものではありません。</p>
      </section>
      <section>
        <h3>データ・ナレッジ</h3>
        {connection?.data?.tables?.length ? (
          <ul className="data-list">
            {connection.data.tables.map((table) => (
              <li key={table.name}><code>{table.name}</code>（{table.source}・{table.rows.toLocaleString("ja-JP")}行）</li>
            ))}
          </ul>
        ) : connection && <p className="settings-note">分析できるデータがありません。</p>}
        {connection?.data?.error && <p className="error-text">最新のデータを読み込めませんでした。{connection.data.source === "Databricks" ? "Databricksの接続設定とAIビューを確認してください。" : "ファイルの形式を確認してください。"}</p>}
        <p className="settings-note">{connection?.data?.source ?? "データ"}とknowledgeフォルダのナレッジを参照して分析します。</p>
      </section>
      <section>
        <h3>会話</h3>
        <p className="settings-note">会話はこの画面を開いている間だけ保持されます。</p>
        <button className="secondary-button" disabled={busy} onClick={onReset}>新しい会話を始める</button>
      </section>
    </dialog>
  );
}

export default function App() {
  const [mode, setMode] = useState("chat");
  const [messages, setMessages] = useState([]);
  const [draft, setDraft] = useState("");
  const [pending, setPending] = useState(null);
  const [error, setError] = useState("");
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [adminOpen, setAdminOpen] = useState(false);
  const [sidebarOpen, setSidebarOpen] = useState(() => !isMobile() && localStorage.getItem(sidebarStorageKey) !== "false");
  const inputRef = useRef(null);
  const settingsButtonRef = useRef(null);
  const bottomRef = useRef(null);
  const requestRef = useRef(null);
  const busy = pending !== null;
  const hasConversation = messages.length > 0 || busy;
  const limitReached = messages.length >= maxMessages;

  useEffect(() => {
    if (mode === "chat" && hasConversation) bottomRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [messages, pending, hasConversation, mode]);

  useEffect(() => {
    const input = inputRef.current;
    if (!input || mode !== "chat") return;
    input.style.height = "";
    input.style.height = `${Math.min(160, Math.max(input.offsetHeight, input.scrollHeight))}px`;
  }, [draft, hasConversation, mode]);

  useEffect(() => () => requestRef.current?.abort(), []);

  function toggleSidebar() {
    const next = !sidebarOpen;
    setSidebarOpen(next);
    if (!isMobile()) localStorage.setItem(sidebarStorageKey, String(next));
  }

  function closeSidebarOnMobile() {
    if (isMobile()) setSidebarOpen(false);
  }

  async function sendMessage(text = draft) {
    const content = text.trim();
    if (!content || requestRef.current || limitReached) return;
    if (content.length > 4000) {
      setError("質問は4,000文字以内で入力してください。");
      return;
    }
    const nextMessages = [...messages, { role: "user", content }];
    const controller = new AbortController();
    requestRef.current = controller;
    setDraft("");
    setError("");
    setPending(content);
    try {
      const response = await fetch("/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          messages: nextMessages.map(({ role, content: text, analysis }) => (
            analysis?.sql ? { role, content: text, sql: analysis.sql } : { role, content: text }
          )),
        }),
        signal: controller.signal,
      });
      const payload = await readResponse(response);
      if (typeof payload.reply !== "string" || !payload.reply.trim()) {
        throw new Error("AIから有効な応答が返されませんでした。もう一度お試しください。");
      }
      setMessages([...nextMessages, { role: "assistant", content: payload.reply, analysis: payload.analysis ?? null }]);
    } catch (failure) {
      setDraft(content);
      setError(failure.name === "AbortError"
        ? "送信を中止しました。質問を編集して再送信できます。"
        : failure instanceof TypeError
          ? "サーバーに接続できませんでした。バックエンドの起動やネットワークを確認して再送信してください。"
          : failure.message);
    } finally {
      requestRef.current = null;
      setPending(null);
      inputRef.current?.focus();
    }
  }

  function resetConversation() {
    if (busy) return;
    setMode("chat");
    setMessages([]);
    setDraft("");
    setError("");
    setSettingsOpen(false);
    closeSidebarOnMobile();
    inputRef.current?.focus();
  }

  const composer = (
    <div className="composer-area">
      {error && <div className="error-banner" role="alert">{error}</div>}
      {limitReached && <p className="limit-note" role="status">会話の上限に達しました。サイドバーの「新しい会話」から始めてください。</p>}
      <form className="composer" onSubmit={(event) => { event.preventDefault(); sendMessage(); }}>
        <textarea
          ref={inputRef}
          aria-label="分析AIに質問する"
          placeholder="分析AIに質問する"
          value={draft}
          rows={1}
          maxLength={4000}
          disabled={busy || limitReached}
          onChange={(event) => setDraft(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing && event.keyCode !== 229) {
              event.preventDefault();
              sendMessage();
            }
          }}
        />
        {busy ? (
          <button type="button" className="send-button" aria-label="送信を中止" onClick={() => requestRef.current?.abort()}>
            <Icon name="stop" />
          </button>
        ) : (
          <button type="submit" className="send-button" aria-label="質問を送信" disabled={!draft.trim() || limitReached}>
            <Icon name="arrow" />
          </button>
        )}
      </form>
      {hasConversation && <p className="composer-note">Enterで送信 / Shift + Enterで改行</p>}
    </div>
  );

  return (
    <div className={`app ${sidebarOpen ? "sidebar-open" : "sidebar-closed"} ${hasConversation ? "chat-active" : ""}`}>
      <aside className="sidebar" aria-label="サイドバー">
        <div className="sidebar-top">
          <button
            className="sidebar-icon-button"
            onClick={toggleSidebar}
            aria-label={sidebarOpen ? "サイドバーを閉じる" : "サイドバーを開く"}
            title={sidebarOpen ? "サイドバーを閉じる" : "サイドバーを開く"}
            aria-expanded={sidebarOpen}
          >
            <Icon name="sidebar" />
          </button>
          <div className="brand">
            <span className="brand-icon"><Icon name="chart" /></span>
            <span>GSM 市場分析AI</span>
          </div>
        </div>
        <nav className="sidebar-nav">
          <button className="sidebar-item" onClick={resetConversation} disabled={busy} title="新しい会話">
            <Icon name="newChat" />
            <span>新しい会話</span>
          </button>
          <button className="sidebar-item" onClick={() => { closeSidebarOnMobile(); setAdminOpen(true); }} title="ナレッジ管理">
            <Icon name="knowledge" />
            <span>ナレッジ管理</span>
          </button>
        </nav>
        <div className="sidebar-bottom">
          <button ref={settingsButtonRef} className="sidebar-item" onClick={() => { closeSidebarOnMobile(); setSettingsOpen(true); }} aria-label="設定を開く" title="設定">
            <Icon name="settings" className="settings-icon" />
            <span>設定</span>
          </button>
        </div>
      </aside>
      {sidebarOpen && <div className="sidebar-backdrop" onClick={toggleSidebar} aria-hidden="true" />}
      <div className="main-column">
      <div className="mobile-bar">
        <button className="sidebar-icon-button" onClick={toggleSidebar} aria-label="サイドバーを開く" aria-expanded={sidebarOpen}>
          <Icon name="menu" />
        </button>
        <span>GSM 市場分析AI</span>
      </div>
      {adminOpen ? (
        <KnowledgeAdmin onBack={() => setAdminOpen(false)} />
      ) : (
      <>
      <div className="mode-header">
        <div className="mode-switch" role="group" aria-label="画面の切り替え">
          <button type="button" className={mode === "chat" ? "selected" : ""} aria-pressed={mode === "chat"} onClick={() => setMode("chat")}>Chat</button>
          <button type="button" className={mode === "agent" ? "selected" : ""} aria-pressed={mode === "agent"} onClick={() => setMode("agent")}>Agent</button>
        </div>
      </div>
      <div className="chat-view" hidden={mode !== "chat"}>
      {!hasConversation ? (
        <main className="welcome">
          <h1>何を分析しますか？</h1>
          <p className="welcome-description">市場データ（GfK/Circana/AVC）から市場規模や市場シェアを分析できます。分析したい内容を教えてください。</p>
          <div className="welcome-controls">
            {composer}
            <div className="suggestions" role="group" aria-label="質問例">
              {suggestions.map(({ icon, label, prompt }) => (
                <button key={label} type="button" className="suggestion" onClick={() => {
                  setDraft(prompt);
                  setError("");
                  inputRef.current?.focus();
                }}>
                  <Icon name={icon} />
                  <span>{label}</span>
                </button>
              ))}
            </div>
          </div>
        </main>
      ) : (
        <main className="conversation">
          <div className="message-list" role="log" aria-label="会話履歴" aria-live="polite">
            {messages.map((message, index) => (
              <article key={index} className={`message ${message.role}`} aria-label={message.role === "user" ? "あなたの質問" : "AIの回答"}>
                <div className="message-content">
                  {message.analysis && <AnalysisResult analysis={message.analysis} />}
                  {message.role === "assistant" ? (
                    <Markdown remarkPlugins={[remarkGfm, remarkCjkFriendly]} components={{
                      a: ({ children, href }) => <a href={href} target="_blank" rel="noopener noreferrer">{children}</a>,
                      img: ({ alt }) => <span>[画像: {alt || "外部画像は表示しません"}]</span>,
                    }}>{message.content}</Markdown>
                  ) : <p>{message.content}</p>}
                </div>
              </article>
            ))}
            {busy && (
              <>
                <article className="message user" aria-label="あなたの質問"><div className="message-content"><p>{pending}</p></div></article>
                <div className="thinking" role="status"><span className="thinking-dots"><i /><i /><i /></span>データを分析しています...</div>
              </>
            )}
            <div ref={bottomRef} />
          </div>
          <div className="conversation-composer">{composer}</div>
        </main>
      )}
      </div>
      {mode === "agent" && <main className="agent-view">coming soon...</main>}
      </>
      )}
      </div>
      {settingsOpen && <Settings busy={busy} onReset={resetConversation} onClose={() => setSettingsOpen(false)} triggerRef={settingsButtonRef} />}
    </div>
  );
}
