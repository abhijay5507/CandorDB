# CandorDB v1 product plan

## Product decisions

CandorDB v1 is a local, single-user application for asking read-only PostgreSQL questions in plain English. It runs in Docker Compose on Windows, macOS, and Linux. A separate public landing and download website is future work and will never proxy database or Gemini traffic.

Users provide their own Gemini API key and a read-only PostgreSQL connection. The source database URL and local metadata database URL are separate. The app binds to loopback, keeps history locally for 30 days by default, and provides a clear-history action. It sends questions and retrieved schema to Gemini. Query result rows stay on the local machine. Sampled database values are disabled unless explicitly enabled; enabling them displays a disclosure that selected values are sent to Gemini.

The SQL guard and database permissions enforce read-only behavior, statement timeouts, row limits, and public-schema access. Prompt wording is not a security boundary. The verifier estimates reliability; it cannot prove correctness without trusted labels. A new database starts in warning mode. Only confirmed feedback may contribute labels, and feedback is not assumed true without confirmation.

## Phases and acceptance criteria

### Phase 1: retrieval and evaluation

- Preserve lexical and foreign-key retrieval and measure hybrid retrieval ablations.
- Keep value sampling opt-in and disclose transmission before use.
- Begin with a licensed Spider subset; include BIRD only after license and cost review.
- Compare candidate execution with reference SQL: preserve ordering when gold SQL has `ORDER BY`; otherwise compare row multisets while preserving duplicate counts.
- Publish measured accuracy, retrieval, coverage, risk-coverage, and calibration results only.

### Phase 2: candidate generation and verification

- Generate five SQL candidates, validate each, and execute only through the restricted read-only executor.
- Group candidates by equivalent execution result and expose reproducible features including success, group agreement, duplicate rate, SQL structure, and retrieval overlap.
- Permit one repair attempt only if all candidates fail execution. Revalidate repaired SQL before execution.
- Train an interpretable scikit-learn logistic-regression baseline with disjoint question and database splits and calibrated probabilities.
- Promote answers only when held-out calibration supports an error rate at most 10% with 95% confidence. Otherwise warn or abstain.
- Do not add PyTorch in v1.

### Phase 3: local application

- Serve a small same-origin browser interface and local API.
- Persist interactions and explicit `correct`, `incorrect`, or `unsure` feedback locally; retain for 30 days by default and allow clearing.
- Only explicitly confirmed labels can enter local calibration data.
- Suppress result rows for abstentions; warnings may show results with an uncalibrated notice.
- Bind the service to loopback in Compose. No hosted accounts, public API, queues, or source-database write operations.

### Phase 4: release readiness

- Verify the clean `.env.example` setup, SQL red-team suite (at least 20 unsafe cases), provider, retrieval, verifier, API, history/feedback, and Compose integration behavior.
- Verify result rows and secrets are never sent to Gemini and value retrieval stays disabled by default.
- Validate Compose on Windows, macOS, and Linux before publishing a versioned install bundle or container.
- Build the separate landing/download site after the application is stable. It will not handle database or AI requests.

## V1 interface

- `POST /v1/ask` accepts plain English and returns `answer`, `warning`, or `abstain`, a confidence estimate, safe SQL when available, and result fields when policy permits.
- Local history is available through read and clear endpoints. Feedback is linked to a saved interaction and has `correct`, `incorrect`, or `unsure` values.
- Environment configuration includes the Gemini key, source `DATABASE_URL`, and separate local `METADATA_DATABASE_URL`.

## Future work

The public website, native installers, databases other than PostgreSQL, hosted accounts, and database writes or updates are outside v1. A future version may add carefully reviewed write workflows after v1 safety and verification are measured.

## Benchmark license and scope check

The [official Spider 1.0 page](https://yale-lily.github.io/spider) identifies the dataset as CC BY-SA 4.0. The [official BIRD page](https://bird-bench.github.io/) describes its full benchmark as 12,751 question-SQL pairs across 95 databases (33.4 GB) and states the data license changed to CC BY-SA 4.0 in April 2024. These terms support considering the datasets, but each database and any bundled source data still need provenance review before redistribution. Start with a small Spider subset for local evaluation. Defer bundling BIRD until the exact subset, its source data terms, and its storage/runtime cost have been checked. No benchmark data is bundled in v1 yet.
