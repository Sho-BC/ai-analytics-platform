import { useEffect, useMemo, useState } from "react";

async function readResponse(response) {
  let payload;
  try {
    payload = await response.json();
  } catch {
    throw new Error("サーバーの応答を読み取れませんでした。");
  }
  if (!response.ok) {
    throw new Error(typeof payload.detail === "string" ? payload.detail : "処理に失敗しました。");
  }
  return payload;
}

export default function KnowledgeAdmin({ onBack }) {
  const [status, setStatus] = useState(null);
  const [knowledge, setKnowledge] = useState(null);
  const [section, setSection] = useState("documents");
  const [selectedPath, setSelectedPath] = useState("");
  const [documentPath, setDocumentPath] = useState("");
  const [documentContent, setDocumentContent] = useState("");
  const [columns, setColumns] = useState([]);
  const [datasetId, setDatasetId] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);

  const datasets = useMemo(
    () => [...new Set((knowledge?.columns ?? []).map((column) => column.dataset_id))],
    [knowledge],
  );
  const selectedDocuments = knowledge?.documents ?? {};

  async function loadKnowledge(pathToSelect = selectedPath) {
    setError("");
    const body = await readResponse(await fetch("/api/admin/knowledge"));
    setKnowledge(body);
    setColumns(body.columns);
    setDatasetId((current) => current && body.columns.some((column) => column.dataset_id === current)
      ? current
      : body.columns[0]?.dataset_id ?? "");
    if (pathToSelect && body.documents[pathToSelect]) {
      setSelectedPath(pathToSelect);
      setDocumentPath(pathToSelect);
      setDocumentContent(body.documents[pathToSelect]);
    } else {
      setSelectedPath("");
      setDocumentPath("");
      setDocumentContent("");
    }
  }

  useEffect(() => {
    let active = true;
    fetch("/api/health")
      .then(readResponse)
      .then((body) => {
        if (!active) return;
        setStatus(body.knowledge_admin);
        if (!body.knowledge_admin?.enabled) return;
        if (!body.knowledge_admin.configured) {
          setError("Databricks管理用サービスプリンシパルを設定してください。");
          return;
        }
        loadKnowledge().catch((failure) => {
          if (active) setError(failure.message);
        });
      })
      .catch((failure) => {
        if (active) setError(failure.message);
      });
    return () => { active = false; };
  }, []);

  function updateColumn(index, key, value) {
    setColumns((current) => current.map((column, row) => (
      row === index ? { ...column, [key]: value } : column
    )));
  }

  function selectDocument(path) {
    setSelectedPath(path);
    setDocumentPath(path);
    setDocumentContent(selectedDocuments[path] ?? "");
    setError("");
    setNotice("");
  }

  async function perform(action, successMessage) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const body = await action();
      setNotice(typeof successMessage === "function" ? successMessage(body) : successMessage);
      return body;
    } catch (failure) {
      setError(failure.message);
      return null;
    } finally {
      setBusy(false);
    }
  }

  async function saveDocument() {
    await perform(
      async () => {
        const body = await readResponse(await fetch("/api/admin/knowledge/documents", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ path: documentPath.trim(), content: documentContent }),
        }));
        await loadKnowledge(documentPath.trim());
        return body;
      },
      "Databricksに保存しました。チャットに反映済みです。",
    );
  }

  async function deleteDocument() {
    if (!selectedPath || !window.confirm(`「${selectedPath}」を削除しますか？`)) return;
    await perform(
      async () => {
        const body = await readResponse(await fetch("/api/admin/knowledge/documents", {
        method: "DELETE",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ path: selectedPath }),
        }));
        await loadKnowledge("");
        return body;
      },
      "Databricksから削除しました。",
    );
  }

  async function saveColumns() {
    await perform(
      async () => {
        const body = await readResponse(await fetch("/api/admin/knowledge/columns", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          dataset_id: datasetId,
          columns: columns.filter((column) => column.dataset_id === datasetId),
        }),
        }));
        await loadKnowledge();
        return body;
      },
      "列設定をDatabricksに保存しました。AIビューへ反映するには「反映実行」が必要です。",
    );
  }

  async function importDocuments() {
    await perform(
      async () => {
        const body = await readResponse(await fetch("/api/admin/knowledge/import", { method: "POST" }));
        await loadKnowledge();
        return body;
      },
      (result) => `リポジトリのナレッジ${result.imported}件をDatabricksに取り込みました。`,
    );
  }

  async function applyKnowledge() {
    await perform(
      async () => readResponse(await fetch("/api/admin/knowledge/apply", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ dataset_id: datasetId }),
      })),
      (result) => `${datasetId}のDatabricks Jobを開始しました（実行ID: ${result.run_id}）。完了後にAIビューへ反映されます。`,
    );
  }

  return (
    <main className="knowledge-admin">
      <header className="admin-header">
        <div>
          <button type="button" className="text-button admin-back" onClick={onBack}>← チャットに戻る</button>
          <h1>ナレッジ管理</h1>
          <p>Databricksに保存する分析ナレッジとAIビューの列設定を編集します。</p>
        </div>
        <span className={`admin-status ${status?.configured ? "ready" : ""}`}>
          {status?.configured ? "Databricks接続設定済み" : "接続設定を確認してください"}
        </span>
      </header>

      <nav className="admin-tabs" aria-label="ナレッジ管理">
        <button type="button" className={section === "documents" ? "active" : ""} onClick={() => setSection("documents")}>Markdownナレッジ</button>
        <button type="button" className={section === "columns" ? "active" : ""} onClick={() => setSection("columns")}>列設定</button>
        <button type="button" className={section === "apply" ? "active" : ""} onClick={() => setSection("apply")}>反映</button>
      </nav>

      {error && <p className="admin-alert error-text" role="alert">{error}</p>}
      {notice && <p className="admin-alert success-text" role="status">{notice}</p>}

      {!status?.enabled ? (
        <section className="admin-card">
          <h2>管理機能は無効です</h2>
          <p>ローカル開発時に限り、バックエンド環境変数 <code>KNOWLEDGE_ADMIN_ENABLED=true</code> を設定して再起動してください。</p>
          <p className="settings-note">認証なしで使えるのはローカル開発時だけです。外部公開環境では有効にしないでください。</p>
        </section>
      ) : !status.configured ? (
        <section className="admin-card"><h2>Databricks接続が必要です</h2><p>管理用サービスプリンシパルのOAuth認証情報をバックエンドに設定してください。</p></section>
      ) : section === "documents" ? (
        <section className="admin-card">
          <div className="admin-section-heading">
            <div><h2>Markdownナレッジ</h2><p>分析ルールや商品データの意味を編集します。保存した内容はチャットにも使用されます。</p></div>
            <button type="button" className="secondary-button" disabled={busy || !knowledge?.local_documents.length} onClick={importDocuments}>リポジトリから取り込む</button>
          </div>
          <div className="admin-document-layout">
            <div className="admin-document-list">
              <strong>Databricks上のファイル</strong>
              {Object.keys(selectedDocuments).length ? Object.keys(selectedDocuments).sort().map((path) => (
                <button key={path} type="button" className={path === selectedPath ? "selected" : ""} onClick={() => selectDocument(path)}>{path}</button>
              )) : <p className="settings-note">まだ登録されていません。</p>}
              <button type="button" className="text-button admin-new-document" onClick={() => {
                setSelectedPath("");
                setDocumentPath("analysis_knowledge/new.md");
                setDocumentContent("");
              }}>＋ 新しいファイル</button>
              {knowledge?.local_documents.length > 0 && <p className="settings-note">リポジトリのナレッジ {knowledge.local_documents.length} 件を一括取り込みできます。</p>}
            </div>
            <div className="admin-document-editor">
              <label>ファイルパス
                <input value={documentPath} onChange={(event) => setDocumentPath(event.target.value)} placeholder="analysis_knowledge/rules.md" maxLength={200} />
              </label>
              <label>Markdown
                <textarea value={documentContent} onChange={(event) => setDocumentContent(event.target.value)} rows={18} maxLength={60000} placeholder="ナレッジをMarkdownで入力" />
              </label>
              <div className="admin-actions">
                <button type="button" className="primary-button" disabled={busy || !documentPath.trim()} onClick={saveDocument}>Databricksに保存</button>
                {selectedPath && <button type="button" className="danger-button" disabled={busy} onClick={deleteDocument}>削除</button>}
              </div>
            </div>
          </div>
        </section>
      ) : section === "columns" ? (
        <section className="admin-card">
          <div className="admin-section-heading">
            <div><h2>AIビューの列設定</h2><p>説明・型・表示順・有効状態を編集します。保存後、反映タブからJobを実行してください。</p></div>
            <label className="admin-dataset-select">データセット
              <select value={datasetId} onChange={(event) => setDatasetId(event.target.value)}>
                {datasets.map((dataset) => <option key={dataset} value={dataset}>{dataset}</option>)}
              </select>
            </label>
          </div>
          <div className="admin-table-wrap">
            <table className="admin-table">
              <thead><tr><th>順序</th><th>列名</th><th>型</th><th>AI向け説明</th><th>有効</th></tr></thead>
              <tbody>
                {columns.filter((column) => column.dataset_id === datasetId).map((column, index) => (
                  <tr key={column.column_name}>
                    <td><input aria-label={`${column.column_name}の順序`} type="number" min="1" value={column.ordinal} onChange={(event) => updateColumn(columns.indexOf(column), "ordinal", Number(event.target.value))} /></td>
                    <td><code>{column.column_name}</code></td>
                    <td><select aria-label={`${column.column_name}の型`} value={column.data_type} onChange={(event) => updateColumn(columns.indexOf(column), "data_type", event.target.value)}>
                      {["STRING", "INT", "BIGINT", "DOUBLE", "BOOLEAN", "DATE", "TIMESTAMP"].map((type) => <option key={type}>{type}</option>)}
                      {column.data_type.startsWith("DECIMAL(") && <option>{column.data_type}</option>}
                    </select></td>
                    <td><input aria-label={`${column.column_name}の説明`} value={column.description} maxLength={5000} onChange={(event) => updateColumn(columns.indexOf(column), "description", event.target.value)} /></td>
                    <td><input aria-label={`${column.column_name}を有効にする`} type="checkbox" checked={column.enabled} onChange={(event) => updateColumn(columns.indexOf(column), "enabled", event.target.checked)} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="admin-actions"><button type="button" className="primary-button" disabled={busy || !datasetId} onClick={saveColumns}>列設定を保存</button></div>
        </section>
      ) : (
        <section className="admin-card">
          <h2>AIビューに反映</h2>
          <p>保存済みの列設定を使ってDatabricks Jobを実行し、AIビューを更新します。Markdownナレッジは保存後すぐチャットに使われます。</p>
          <label className="admin-dataset-select">反映するデータセット
            <select value={datasetId} disabled={busy || !datasets.length} onChange={(event) => setDatasetId(event.target.value)}>
              {datasets.map((dataset) => <option key={dataset} value={dataset}>{dataset}</option>)}
            </select>
          </label>
          {status.job_configured ? (
            <p className="settings-note">反映用Jobが設定されています。Jobにはデータセット選択に対応した最新版のノートブック02が必要です。旧版のままでは週次を選んでも月次が処理される可能性があります。実行結果はDatabricksのJobs画面で確認してください。</p>
          ) : (
            <p className="admin-alert warning-text">反映用Jobが未設定です。<code>DATABRICKS_KNOWLEDGE_JOB_ID</code> に、ノートブック02を実行するJobのIDを設定してください。</p>
          )}
          <button type="button" className="primary-button" disabled={busy || !status.job_configured || !datasetId} onClick={applyKnowledge}>Databricks Jobを実行</button>
        </section>
      )}
    </main>
  );
}
