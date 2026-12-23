import { cleanup, render, screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import App from "./App"
import * as api from "./api"
import type { AskResponse, HistoryRecord } from "./api"

vi.mock("./api", () => ({
  askQuestion: vi.fn(),
  checkHealth: vi.fn(),
  clearHistory: vi.fn(),
  getHistory: vi.fn(),
  sendFeedback: vi.fn(),
}))

const warningResponse: AskResponse = {
  question: "Which products generated the most revenue?",
  status: "warning",
  confidence: 0.72,
  agreement: 0.6,
  notice: "The verifier is not calibrated for this database.",
  abstention_reason: null,
  sql: "SELECT product_name, SUM(total_amount) FROM products GROUP BY product_name",
  rows: [{ product_name: "Keyboard", total_amount: 140 }, { product_name: "Monitor", total_amount: null }],
  columns: ["product_name", "total_amount"],
  truncated: true,
  candidate_count: 3,
  attempted_count: 5,
  candidate_diagnostics: [
    { candidate_id: "candidate-1", success: true, stage: null, error: null, group: "grp-a", group_size: 3, sql: "SELECT product_name FROM products", selected: true },
  ],
  selected_candidate_id: "candidate-1",
  verifier_model: "LogisticRegression",
  interaction_id: 24,
}

const abstainResponse: AskResponse = {
  ...warningResponse,
  status: "abstain",
  confidence: null,
  notice: "No compatible verifier artifact is installed.",
  abstention_reason: "The largest result groups tied.",
  rows: [],
  candidate_count: 4,
  selected_candidate_id: null,
}

const historyRecord: HistoryRecord = {
  id: 24,
  created_at: "2026-11-02T09:30:00+00:00",
  question: warningResponse.question,
  status: "warning",
  confidence: 0.72,
  sql: warningResponse.sql,
  payload: warningResponse,
}

beforeEach(() => {
  vi.mocked(api.checkHealth).mockResolvedValue({ status: "ok", database: "ok" })
  vi.mocked(api.askQuestion).mockResolvedValue(warningResponse)
  vi.mocked(api.getHistory).mockResolvedValue([historyRecord])
  vi.mocked(api.clearHistory).mockResolvedValue({ status: "cleared" })
  vi.mocked(api.sendFeedback).mockResolvedValue({ status: "saved", confirmed: true })
})

afterEach(() => cleanup())

describe("CandorDB local application", () => {
  it("renders the dashboard and database connection status", async () => {
    render(<App />)

    expect(screen.getByRole("heading", { name: "Good questions start here." })).toBeTruthy()
    expect((await screen.findAllByText("Database connected")).length).toBeGreaterThan(0)
    const user = userEvent.setup()
    await user.click(screen.getByRole("button", { name: /settings & help/i }))
    expect(screen.getByText(/your question and the retrieved database schema are sent to Gemini/i)).toBeTruthy()
  })

  it("shows the backend unreachable state", async () => {
    vi.mocked(api.checkHealth).mockRejectedValue(new TypeError("Failed to fetch"))
    render(<App />)

    expect((await screen.findAllByText("Backend unreachable")).length).toBeGreaterThan(0)
    expect(screen.getByText("Start the CandorDB backend at 127.0.0.1:8000.")).toBeTruthy()
  })

  it("submits a question, shows loading, SQL, results, and truncation", async () => {
    const user = userEvent.setup()
    let resolveAsk: (value: AskResponse) => void = () => undefined
    vi.mocked(api.askQuestion).mockImplementation(() => new Promise(resolve => { resolveAsk = resolve }))
    render(<App />)
    await user.click(screen.getByRole("button", { name: /new query/i }))
    await user.type(screen.getByLabelText("Your question"), "Which products generated the most revenue?")
    await user.click(screen.getByRole("button", { name: /run query/i }))

    expect(screen.getByText("Thinking through your question")).toBeTruthy()
    expect(screen.getByRole("button", { name: /working/i }).hasAttribute("disabled")).toBe(true)
    resolveAsk(warningResponse)

    expect(await screen.findByText(warningResponse.sql as string)).toBeTruthy()
    expect(screen.getByText("Keyboard")).toBeTruthy()
    expect(screen.getByText("NULL")).toBeTruthy()
    expect(screen.getByText(/result was truncated/i)).toBeTruthy()
  })

  it("shows a friendly query error", async () => {
    vi.mocked(api.askQuestion).mockRejectedValue(new Error("Could not read database schema"))
    const user = userEvent.setup()
    render(<App />)
    await user.click(screen.getByRole("button", { name: /new query/i }))
    await user.type(screen.getByLabelText("Your question"), "Count orders")
    await user.click(screen.getByRole("button", { name: /run query/i }))

    expect((await screen.findByRole("alert")).textContent).toContain("CandorDB could not read the database schema")
  })

  it("explains Gemini timeouts and only retries after a manual click", async () => {
    vi.mocked(api.askQuestion)
      .mockRejectedValueOnce(new Error("Gemini request timed out. Try again shortly."))
      .mockResolvedValueOnce(warningResponse)
    const user = userEvent.setup()
    render(<App />)
    await user.click(screen.getByRole("button", { name: /new query/i }))
    await user.type(screen.getByLabelText("Your question"), "Count orders")
    await user.click(screen.getByRole("button", { name: /run query/i }))

    expect(await screen.findByText(/Gemini took too long to respond/i)).toBeTruthy()
    expect(api.askQuestion).toHaveBeenCalledTimes(1)
    expect(screen.queryByText("Thinking through your question")).toBeNull()
    await user.click(screen.getByRole("button", { name: "Retry question" }))
    expect(await screen.findByRole("heading", { name: "Needs review" })).toBeTruthy()
    expect(api.askQuestion).toHaveBeenCalledTimes(2)
    expect(api.askQuestion).toHaveBeenNthCalledWith(2, "Count orders")
  })

  it("explains Gemini authentication configuration failures", async () => {
    vi.mocked(api.askQuestion).mockRejectedValue(new Error("Gemini authentication failed. Check the local GEMINI_API_KEY configuration."))
    const user = userEvent.setup()
    render(<App />)
    await user.click(screen.getByRole("button", { name: /new query/i }))
    await user.type(screen.getByLabelText("Your question"), "Count orders")
    await user.click(screen.getByRole("button", { name: /run query/i }))

    expect(await screen.findByText(/Gemini authentication is not configured correctly/i)).toBeTruthy()
    expect(screen.getByRole("button", { name: "Retry question" })).toBeTruthy()
  })

  it("labels warnings as needing review and submits candidate-specific feedback", async () => {
    const user = userEvent.setup()
    render(<App />)
    await user.click(screen.getByRole("button", { name: /new query/i }))
    await user.type(screen.getByLabelText("Your question"), "Which products generated the most revenue?")
    await user.click(screen.getByRole("button", { name: /run query/i }))

    expect(await screen.findByRole("heading", { name: "Needs review" })).toBeTruthy()
    expect(screen.getByText("Candidate agreement")).toBeTruthy()
    expect(screen.getByText("Not accuracy")).toBeTruthy()
    expect((screen.getAllByText(/not calibrated/i)).length).toBeGreaterThan(0)
    await user.click(screen.getByRole("button", { name: "Correct" }))

    await waitFor(() => expect(api.sendFeedback).toHaveBeenCalledWith(24, "candidate-1", "correct"))
    expect((await screen.findAllByText(/does not train the verifier automatically/i)).length).toBeGreaterThan(0)
  })

  it("shows abstention without offering feedback", async () => {
    vi.mocked(api.askQuestion).mockResolvedValue(abstainResponse)
    const user = userEvent.setup()
    render(<App />)
    await user.click(screen.getByRole("button", { name: /new query/i }))
    await user.type(screen.getByLabelText("Your question"), "Find total sales")
    await user.click(screen.getByRole("button", { name: /run query/i }))

    expect(await screen.findByRole("heading", { name: "No reliable candidate selected" })).toBeTruthy()
    expect(screen.getByText("The largest result groups tied.")).toBeTruthy()
    expect(screen.queryByRole("button", { name: "Correct" })).toBeNull()
  })

  it("saves unsure feedback without confirming it as a training label", async () => {
    const user = userEvent.setup()
    render(<App />)
    await user.click(screen.getByRole("button", { name: /new query/i }))
    await user.type(screen.getByLabelText("Your question"), "Which products generated the most revenue?")
    await user.click(screen.getByRole("button", { name: /run query/i }))
    await screen.findByRole("heading", { name: "Needs review" })
    await user.click(screen.getByRole("button", { name: "Unsure" }))

    await waitFor(() => expect(api.sendFeedback).toHaveBeenCalledWith(24, "candidate-1", "unsure"))
  })

  it("expands candidate diagnostics", async () => {
    const user = userEvent.setup()
    render(<App />)
    await user.click(screen.getByRole("button", { name: /new query/i }))
    await user.type(screen.getByLabelText("Your question"), "Find product revenue")
    await user.click(screen.getByRole("button", { name: /run query/i }))
    await user.click(await screen.findByRole("button", { name: /candidate diagnostics/i }))

    expect(screen.getByText("candidate-1")).toBeTruthy()
    expect(screen.getByText("Selected")).toBeTruthy()
  })

  it("loads history, opens saved results, and confirms clearing", async () => {
    const user = userEvent.setup()
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(true)
    render(<App />)
    await user.click(screen.getByRole("button", { name: /query history/i }))

    const historyButton = await screen.findByRole("button", { name: new RegExp(historyRecord.question) })
    expect(within(historyButton).getByText("Review")).toBeTruthy()
    await user.click(historyButton)
    expect(await screen.findByRole("heading", { name: "Needs review" })).toBeTruthy()
    expect(screen.getByText("Keyboard")).toBeTruthy()
    await user.click(screen.getByRole("button", { name: "Clear history" }))

    expect(confirm).toHaveBeenCalledOnce()
    await waitFor(() => expect(api.clearHistory).toHaveBeenCalledOnce())
    expect(await screen.findByText("No saved questions yet")).toBeTruthy()
  })

  it("renders settings and privacy guidance", async () => {
    const user = userEvent.setup()
    render(<App />)
    await user.click(screen.getByRole("button", { name: /settings & help/i }))

    expect(screen.getByRole("heading", { name: "Settings & help" })).toBeTruthy()
    expect(screen.getByText(/query result rows stay on this computer/i)).toBeTruthy()
    expect(screen.getByText(/DATABASE_URL/)).toBeTruthy()
  })
})
