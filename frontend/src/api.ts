export type VerificationStatus = "warning" | "abstain"

export type CandidateDiagnostic = {
  candidate_id: string
  success: boolean
  stage?: string | null
  error?: string | null
  group?: string | null
  group_size?: number
  sql: string
  selected?: boolean
}

export type AskResponse = {
  question: string
  status: VerificationStatus
  confidence: number | null
  agreement: number
  notice: string | null
  abstention_reason: string | null
  sql: string | null
  rows: Record<string, unknown>[]
  columns: string[]
  truncated: boolean
  candidate_count: number
  attempted_count: number
  candidate_diagnostics: CandidateDiagnostic[]
  selected_candidate_id: string | null
  verifier_model: string | null
  interaction_id: number
}

export type HistoryRecord = {
  id: number
  created_at: string
  question: string
  status: VerificationStatus
  confidence: number | null
  sql: string | null
  payload: AskResponse
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, {
    ...init,
    headers: { "Content-Type": "application/json", ...init?.headers },
  })
  if (!response.ok) {
    let detail = "The request could not be completed."
    try {
      const body = await response.json() as { detail?: unknown }
      if (typeof body.detail === "string") detail = body.detail
    } catch {
      detail = "The request could not be completed."
    }
    throw new Error(detail)
  }
  return response.json() as Promise<T>
}

export function checkHealth(): Promise<{ status: string; database: string }> {
  return request("/health")
}

export function askQuestion(question: string): Promise<AskResponse> {
  return request("/v1/ask", {
    method: "POST",
    body: JSON.stringify({ question }),
  })
}

export function getHistory(): Promise<HistoryRecord[]> {
  return request("/v1/history")
}

export function clearHistory(): Promise<{ status: string }> {
  return request("/v1/history", { method: "DELETE" })
}

export function sendFeedback(
  interactionId: number,
  candidateId: string,
  label: "correct" | "incorrect" | "unsure",
): Promise<{ status: string; confirmed: boolean }> {
  return request("/v1/feedback", {
    method: "POST",
    body: JSON.stringify({
      interaction_id: interactionId,
      candidate_id: candidateId,
      label,
      confirmed: label !== "unsure",
    }),
  })
}
