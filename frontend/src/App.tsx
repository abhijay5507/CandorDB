import { useEffect, useState, type FormEvent } from "react"
import {
  askQuestion,
  checkHealth,
  clearHistory,
  getHistory,
  sendFeedback,
  type AskResponse,
  type HistoryRecord,
} from "./api"

type Page = "dashboard" | "query" | "history" | "help"
type ConnectionState = "checking" | "connected" | "not-configured" | "unavailable" | "unreachable"

const examples = [
  "Which products generated the most revenue?",
  "Show customers and their recent orders",
  "How much was collected by each payment method?",
]

function connectionMessage(state: ConnectionState): string {
  if (state === "checking") return "Checking local database"
  if (state === "connected") return "Database connected"
  if (state === "not-configured") return "Database not configured"
  if (state === "unavailable") return "Database unavailable"
  return "Backend unreachable"
}

function errorMessage(error: unknown): string {
  if (!(error instanceof Error)) return "Something went wrong. Please try again."
  if (error.message.includes("DATABASE_URL is not configured")) return "The database is not configured. Check DATABASE_URL in your local .env file."
  if (error.message.includes("Database is unavailable")) return "PostgreSQL is not available. Check that it is running and DATABASE_URL is correct."
  if (error.message.includes("Could not read database schema")) return "CandorDB could not read the database schema. Check the reader role permissions."
  if (error.message.includes("Gemini request timed out")) return "Gemini took too long to respond. Check your connection, then retry the question."
  if (error.message.includes("Gemini rate limit")) return "Gemini is rate limited right now. Wait briefly, then retry the question."
  if (error.message.includes("Gemini is temporarily unavailable") || error.message.includes("Could not connect to Gemini")) return "Gemini is temporarily unavailable. Check your connection, then retry the question."
  if (error.message.includes("Gemini authentication failed") || error.message.includes("GEMINI_API_KEY is required")) return "Gemini authentication is not configured correctly. Check GEMINI_API_KEY in your local .env file."
  if (error.message.includes("Gemini model") || error.message.includes("Gemini rejected the request configuration") || error.message.includes("CANDORDB_GEMINI_")) return "Gemini model or request settings need attention. Check GEMINI_MODEL and the CANDORDB_GEMINI settings in your local .env file."
  return error.message
}

function getConnectionState(error: unknown): ConnectionState {
  if (error instanceof Error && error.message.includes("DATABASE_URL is not configured")) return "not-configured"
  if (error instanceof Error && error.message.includes("Database is unavailable")) return "unavailable"
  return "unreachable"
}

function App() {
  const [page, setPage] = useState<Page>("dashboard")
  const [connection, setConnection] = useState<ConnectionState>("checking")
  const [question, setQuestion] = useState("")
  const [response, setResponse] = useState<AskResponse | null>(null)
  const [requestError, setRequestError] = useState("")
  const [retryQuestion, setRetryQuestion] = useState("")
  const [asking, setAsking] = useState(false)
  const [history, setHistory] = useState<HistoryRecord[]>([])
  const [historyLoading, setHistoryLoading] = useState(false)
  const [historyError, setHistoryError] = useState("")
  const [historySelection, setHistorySelection] = useState<HistoryRecord | null>(null)
  const [feedbackMessage, setFeedbackMessage] = useState("")
  const [feedbackLoading, setFeedbackLoading] = useState(false)
  const [clearing, setClearing] = useState(false)

  useEffect(() => {
    checkHealth()
      .then(() => setConnection("connected"))
      .catch(error => setConnection(getConnectionState(error)))
  }, [])

  useEffect(() => {
    if (page !== "history") return
    setHistoryLoading(true)
    setHistoryError("")
    getHistory()
      .then(setHistory)
      .catch(error => setHistoryError(errorMessage(error)))
      .finally(() => setHistoryLoading(false))
  }, [page])

  async function runQuestion(submittedQuestion: string) {
    if (!submittedQuestion || asking) return
    setAsking(true)
    setRequestError("")
    setRetryQuestion("")
    setResponse(null)
    setFeedbackMessage("")
    setHistorySelection(null)
    setPage("query")
    try {
      setResponse(await askQuestion(submittedQuestion))
    } catch (error) {
      setRequestError(errorMessage(error))
      setRetryQuestion(submittedQuestion)
    } finally {
      setAsking(false)
    }
  }

  async function submitQuestion(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    await runQuestion(question.trim())
  }

  function retryFailedQuestion() {
    if (retryQuestion) void runQuestion(retryQuestion)
  }

  async function chooseFeedback(label: "correct" | "incorrect" | "unsure") {
    if (!response?.selected_candidate_id || feedbackLoading) return
    setFeedbackLoading(true)
    setFeedbackMessage("")
    try {
      await sendFeedback(response.interaction_id, response.selected_candidate_id, label)
      setFeedbackMessage("Feedback saved locally. It does not train the verifier automatically.")
    } catch (error) {
      setFeedbackMessage(errorMessage(error))
    } finally {
      setFeedbackLoading(false)
    }
  }

  async function handleClearHistory() {
    if (!window.confirm("Clear all saved CandorDB question history from this computer?")) return
    setClearing(true)
    setHistoryError("")
    try {
      await clearHistory()
      setHistory([])
      setHistorySelection(null)
    } catch (error) {
      setHistoryError(errorMessage(error))
    } finally {
      setClearing(false)
    }
  }

  function openHistoryRecord(record: HistoryRecord) {
    setHistorySelection(record)
    setResponse(record.payload)
    setQuestion(record.question)
    setFeedbackMessage("")
  }

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <a className="brand" href="#dashboard" onClick={() => setPage("dashboard")} aria-label="CandorDB dashboard">
          <span className="brand-mark">C</span>
          <span><strong>CandorDB</strong><small>LOCAL ANALYTICS</small></span>
        </a>
        <div className="sidebar-label">WORKSPACE</div>
        <nav aria-label="Main navigation" className="side-nav">
          <NavButton active={page === "dashboard"} icon="⌂" onClick={() => setPage("dashboard")}>Dashboard</NavButton>
          <NavButton active={page === "query"} icon="＋" onClick={() => { setPage("query"); setResponse(null); setRequestError(""); setQuestion("") }}>New query</NavButton>
          <NavButton active={page === "history"} icon="◷" onClick={() => setPage("history")}>Query history</NavButton>
        </nav>
        <div className="sidebar-spacer" />
        <NavButton active={page === "help"} icon="?" onClick={() => setPage("help")}>Settings &amp; help</NavButton>
        <div className="sidebar-local"><span className="local-dot" />Runs on this computer</div>
      </aside>

      <div className="workspace">
        <header className="topbar">
          <div className="mobile-brand"><span className="brand-mark">C</span><strong>CandorDB</strong></div>
          <div className="page-heading">{pageTitle(page)}</div>
          <div className={`connection-pill connection-${connection}`} role="status">
            <span className="connection-dot" />{connectionMessage(connection)}
          </div>
        </header>

        <main className="main-content">
          {page === "dashboard" && (
            <Dashboard
              connection={connection}
              asking={asking}
              question={question}
              setQuestion={setQuestion}
              submitQuestion={submitQuestion}
              requestError={requestError}
              retryQuestion={retryQuestion ? retryFailedQuestion : undefined}
            />
          )}
          {page === "query" && (
            <section className="page-stack">
              <div className="page-intro"><span className="eyebrow">ASK YOUR DATABASE</span><h1>What would you like to know?</h1><p>Ask in plain English. CandorDB will draft and run a read-only PostgreSQL query.</p></div>
              <QuestionForm asking={asking} question={question} setQuestion={setQuestion} onSubmit={submitQuestion} />
              {requestError && <RequestError message={requestError} onRetry={retryQuestion ? retryFailedQuestion : undefined} />}
              {asking && <LoadingState />}
              {response && <QueryResult response={response} feedbackMessage={feedbackMessage} feedbackLoading={feedbackLoading} onFeedback={chooseFeedback} />}
            </section>
          )}
          {page === "history" && (
            <HistoryPage
              records={history}
              loading={historyLoading}
              error={historyError}
              clearing={clearing}
              selection={historySelection}
              response={response}
              feedbackMessage={feedbackMessage}
              feedbackLoading={feedbackLoading}
              onSelect={openHistoryRecord}
              onClear={handleClearHistory}
              onFeedback={chooseFeedback}
            />
          )}
          {page === "help" && <HelpPage />}
        </main>
      </div>
    </div>
  )
}

function pageTitle(page: Page): string {
  if (page === "query") return "New query"
  if (page === "history") return "Query history"
  if (page === "help") return "Settings & help"
  return "Dashboard"
}

function NavButton({ active, icon, onClick, children }: { active: boolean; icon: string; onClick: () => void; children: React.ReactNode }) {
  return <button className={`nav-button${active ? " nav-active" : ""}`} onClick={onClick}><span className="nav-icon">{icon}</span>{children}</button>
}

function Dashboard(props: {
  connection: ConnectionState
  asking: boolean
  question: string
  setQuestion: (value: string) => void
  submitQuestion: (event: FormEvent<HTMLFormElement>) => void
  requestError: string
  retryQuestion?: () => void
}) {
  return (
    <section className="dashboard page-stack">
      <div className="welcome-row"><div><span className="eyebrow">YOUR LOCAL DATA WORKSPACE</span><h1>Good questions start here.</h1><p>Explore your PostgreSQL data with plain English and inspect every query before you trust its result.</p></div><div className="welcome-art" aria-hidden="true"><span className="art-orbit orbit-one" /><span className="art-orbit orbit-two" /><span className="art-core">C</span><span className="art-node node-one" /><span className="art-node node-two" /><span className="art-node node-three" /></div></div>
      <div className={`status-card status-${props.connection}`}><div className="status-icon">{props.connection === "connected" ? "✓" : props.connection === "checking" ? "…" : "!"}</div><div><strong>{connectionMessage(props.connection)}</strong><p>{props.connection === "connected" ? "CandorDB can read the configured PostgreSQL schema." : props.connection === "checking" ? "Checking the local API and PostgreSQL connection." : props.connection === "not-configured" ? "Set DATABASE_URL in your local .env file, then restart the backend." : props.connection === "unavailable" ? "Start PostgreSQL and check the local database settings." : "Start the CandorDB backend at 127.0.0.1:8000."}</p></div><span className="status-check">{props.connection === "connected" ? "READY" : "LOCAL"}</span></div>
      <div className="query-card"><div className="card-heading"><div><span className="eyebrow">NATURAL LANGUAGE QUERY</span><h2>Ask your database</h2></div><span className="read-only-chip">READ ONLY</span></div><QuestionForm asking={props.asking} question={props.question} setQuestion={props.setQuestion} onSubmit={props.submitQuestion} compact /><div className="examples"><span>Try asking</span>{examples.map(example => <button key={example} type="button" onClick={() => props.setQuestion(example)}>{example}<span>↗</span></button>)}</div>{props.requestError && <RequestError message={props.requestError} onRetry={props.retryQuestion} />}</div>
      <div className="feature-row"><div className="feature-card"><span className="feature-icon feature-blue">⌕</span><h3>Ask naturally</h3><p>Describe the data you need without writing SQL by hand.</p></div><div className="feature-card"><span className="feature-icon feature-green">⛨</span><h3>Review every answer</h3><p>See the generated SQL, result rows, and candidate agreement.</p></div><div className="feature-card"><span className="feature-icon feature-violet">⌂</span><h3>Stay local</h3><p>Your database results stay on this computer.</p></div></div>
    </section>
  )
}

function RequestError({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return <div className="alert alert-error" role="alert"><span>{message}</span>{onRetry && <button className="alert-retry" type="button" onClick={onRetry}>Retry question</button>}</div>
}

function QuestionForm({ asking, question, setQuestion, onSubmit, compact = false }: {
  asking: boolean
  question: string
  setQuestion: (value: string) => void
  onSubmit: (event: FormEvent<HTMLFormElement>) => void
  compact?: boolean
}) {
  return <form className={`question-form${compact ? " question-form-compact" : ""}`} onSubmit={onSubmit}><label htmlFor={compact ? "dashboard-question" : "query-question"}>Your question</label><div className="question-input-wrap"><textarea id={compact ? "dashboard-question" : "query-question"} value={question} onChange={event => setQuestion(event.target.value)} placeholder="Ask something about your data…" rows={compact ? 3 : 4} maxLength={2000} disabled={asking} /><button className="submit-button" type="submit" disabled={asking || !question.trim()}>{asking ? <><span className="spinner" /> Working</> : <>Run query <span>→</span></>}</button></div><div className="form-foot"><span>Read-only query · Results stay on your device</span><span>{question.length}/2000</span></div></form>
}

function LoadingState() {
  return <div className="loading-panel" role="status"><span className="large-spinner" /><div><strong>Thinking through your question</strong><p>Checking the schema, generating candidates, and running safe queries.</p></div></div>
}

function QueryResult({ response, feedbackMessage, feedbackLoading, onFeedback }: {
  response: AskResponse
  feedbackMessage: string
  feedbackLoading: boolean
  onFeedback: (label: "correct" | "incorrect" | "unsure") => void
}) {
  const [showDiagnostics, setShowDiagnostics] = useState(false)
  return <section className="result-stack" aria-label="Query result"><VerificationPanel response={response} /><SqlPanel sql={response.sql} /><ResultsTable response={response} />
    {response.candidate_diagnostics.length > 0 && <div className="diagnostics-card"><button className="disclosure-button" type="button" aria-expanded={showDiagnostics} onClick={() => setShowDiagnostics(!showDiagnostics)}><span>Candidate diagnostics</span><span>{response.candidate_diagnostics.length} candidates</span><b>{showDiagnostics ? "−" : "+"}</b></button>{showDiagnostics && <div className="diagnostic-list">{response.candidate_diagnostics.map(candidate => <article className="diagnostic-item" key={candidate.candidate_id}><div><strong>{candidate.candidate_id}</strong><span className={candidate.success ? "diagnostic-success" : "diagnostic-failure"}>{candidate.success ? "Executed" : `Failed${candidate.stage ? ` · ${candidate.stage}` : ""}`}</span>{candidate.selected && <span className="selected-tag">Selected</span>}</div><code>{candidate.sql}</code>{candidate.error && <small>{candidate.error}</small>}</article>)}</div>}</div>}
    {response.selected_candidate_id && <section className="feedback-card"><div><span className="eyebrow">HELP IMPROVE YOUR REVIEW</span><h3>Was this result useful?</h3><p>Your feedback is saved locally. It does not train the verifier automatically.</p></div><div className="feedback-actions"><button disabled={feedbackLoading} onClick={() => onFeedback("correct")}>Correct</button><button disabled={feedbackLoading} onClick={() => onFeedback("incorrect")}>Incorrect</button><button disabled={feedbackLoading} onClick={() => onFeedback("unsure")}>Unsure</button></div>{feedbackMessage && <div className="feedback-message" role="status">{feedbackMessage}</div>}</section>}
  </section>
}

function VerificationPanel({ response }: { response: AskResponse }) {
  const abstained = response.status === "abstain"
  return <section className={`verification-card ${abstained ? "verification-abstain" : "verification-warning"}`}><div className="verification-top"><div className="verification-symbol">{abstained ? "×" : "!"}</div><div className="verification-copy"><span className="eyebrow">CANDORDB REVIEW</span><h2>{abstained ? "No reliable candidate selected" : "Needs review"}</h2><p>{abstained ? response.abstention_reason || "CandorDB could not select a result." : response.notice || "Review the SQL and results before relying on this answer."}</p></div><span className={`verification-badge ${abstained ? "badge-abstain" : "badge-warning"}`}>{abstained ? "ABSTAIN" : "WARNING"}</span></div><div className="verification-stats"><Stat label="Candidate agreement" value={`${Math.round(response.agreement * 100)}%`} detail="Not accuracy" /><Stat label="Executable candidates" value={String(response.candidate_count)} detail={`of ${response.attempted_count} attempted`} />{response.confidence !== null && <Stat label="Verifier estimate" value={`${Math.round(response.confidence * 100)}%`} detail={`Not calibrated${response.verifier_model ? ` · ${response.verifier_model}` : " for this database"}`} />}</div>{response.notice && !abstained && <p className="calibration-note">{response.notice}</p>}</section>
}

function Stat({ label, value, detail }: { label: string; value: string; detail: string }) {
  return <div className="verification-stat"><span>{label}</span><strong>{value}</strong><small>{detail}</small></div>
}

function SqlPanel({ sql }: { sql: string | null }) {
  const [copied, setCopied] = useState(false)
  async function copySql() {
    if (!sql) return
    try {
      await navigator.clipboard.writeText(sql)
      setCopied(true)
      window.setTimeout(() => setCopied(false), 1600)
    } catch {
      setCopied(false)
    }
  }
  return <section className="sql-card"><div className="section-heading"><div><span className="eyebrow">GENERATED QUERY</span><h2>SQL</h2></div><button className="copy-button" onClick={copySql} disabled={!sql}>{copied ? "Copied" : "Copy SQL"}</button></div>{sql ? <pre className="sql-code"><code>{sql}</code></pre> : <div className="inline-empty">No SQL was available for review.</div>}</section>
}

function ResultsTable({ response }: { response: AskResponse }) {
  const hasRows = response.rows.length > 0
  return <section className="results-card"><div className="section-heading"><div><span className="eyebrow">LOCAL DATABASE OUTPUT</span><h2>Results <span className="result-count">{response.rows.length}{response.truncated ? "+" : ""}</span></h2></div></div>{response.truncated && <div className="truncation-note">Showing the first 100 rows. The result was truncated.</div>}{hasRows ? <div className="table-scroll"><table><thead><tr>{response.columns.map(column => <th key={column}>{column}</th>)}</tr></thead><tbody>{response.rows.map((row, index) => <tr key={index}>{response.columns.map(column => <td key={`${index}-${column}`}>{formatValue(row[column])}</td>)}</tr>)}</tbody></table></div> : <div className="empty-results"><span className="empty-results-icon">∅</span><strong>{response.status === "abstain" ? "No result rows to display" : "The query returned no rows"}</strong><p>{response.status === "abstain" ? "Review the candidate details and ask a more specific question." : "Try adjusting your question or filters."}</p></div>}</section>
}

function formatValue(value: unknown): string {
  if (value === null || value === undefined) return "NULL"
  if (typeof value === "object") return JSON.stringify(value)
  return String(value)
}

function HistoryPage({ records, loading, error, clearing, selection, response, feedbackMessage, feedbackLoading, onSelect, onClear, onFeedback }: {
  records: HistoryRecord[]
  loading: boolean
  error: string
  clearing: boolean
  selection: HistoryRecord | null
  response: AskResponse | null
  feedbackMessage: string
  feedbackLoading: boolean
  onSelect: (record: HistoryRecord) => void
  onClear: () => void
  onFeedback: (label: "correct" | "incorrect" | "unsure") => void
}) {
  return <section className="page-stack"><div className="page-intro history-intro"><div><span className="eyebrow">LOCAL ACTIVITY</span><h1>Query history</h1><p>Your recent questions and their saved results, stored on this computer.</p></div><button className="clear-button" onClick={onClear} disabled={clearing || loading || records.length === 0}>{clearing ? "Clearing…" : "Clear history"}</button></div>{error && <div role="alert" className="alert alert-error">{error}</div>}{loading ? <div className="loading-panel"><span className="large-spinner" /><div><strong>Loading local history</strong></div></div> : records.length === 0 ? <div className="history-empty"><span>◷</span><h2>No saved questions yet</h2><p>Questions you ask will appear here for 30 days.</p></div> : <div className="history-layout"><div className="history-list">{records.map(record => <button className={`history-row${selection?.id === record.id ? " history-row-active" : ""}`} key={record.id} onClick={() => onSelect(record)}><span className={`history-status ${record.status === "warning" ? "history-warning" : "history-abstain"}`}>{record.status === "warning" ? "Review" : "Abstain"}</span><strong>{record.question}</strong><time>{formatDate(record.created_at)}</time><span className="history-chevron">›</span></button>)}</div>{selection && response && <QueryResult response={response} feedbackMessage={feedbackMessage} feedbackLoading={feedbackLoading} onFeedback={onFeedback} />}</div>}</section>
}

function formatDate(value: string): string {
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return date.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" })
}

function HelpPage() {
  return <section className="page-stack"><div className="page-intro"><span className="eyebrow">LOCAL SETUP</span><h1>Settings &amp; help</h1><p>Connection settings stay in your local environment file.</p></div><div className="help-grid"><section className="help-card"><span className="help-icon">◉</span><h2>Database connection</h2><p>Configure <code>DATABASE_URL</code> in the project’s local <code>.env</code> file. Use a PostgreSQL role with read-only access. Restart the backend after changing it.</p><p>Do not paste connection strings or passwords into this page.</p></section><section className="help-card"><span className="help-icon">⛨</span><h2>How verification works</h2><p>CandorDB compares the execution behavior of generated candidates and can show a verifier estimate when an artifact is installed.</p><p>Agreement and the estimate are signals, not proof. Every answer needs review.</p></section><section className="help-card help-privacy"><span className="help-icon">⌂</span><h2>Privacy and data flow</h2><p>Your question and the retrieved database schema are sent to Gemini so it can draft SQL. Query result rows stay on this computer and are not sent to Gemini.</p><p>History is stored locally for 30 days and can be cleared from Query history.</p></section></div></section>
}

export default App
