# CandorDB

CandorDB is a small API for asking natural language questions about a PostgreSQL database. It generates SQL, validates it as a read-only query, and runs it with a restricted database reader role.

## Current features

- `GET /health` checks database connectivity.
- `POST /v1/query` validates and executes a read-only SQL query.
- `POST /v1/ask` uses the configured AI provider to generate SQL, validates it, and executes it.
- A SQLite JSONL evaluation runner compares generated query results with reference SQL.

Generated SQL is treated as untrusted input. It passes the same SQL validation and restricted execution path as directly submitted queries.

## Requirements

- Python 3.11 or newer
- Docker Compose for the containerized setup
- A Gemini API key for generated queries; obtain one from [Google AI Studio](https://aistudio.google.com/app/apikey)

No local model server is required. Gemini is selected by default. Provider configuration is isolated behind the generation interface so additional providers can be added when needed.

## Run locally

Create and activate a virtual environment, then install the project and its test dependencies:

```sh
python -m venv .venv
```

On Windows PowerShell:

```powershell
.venv\Scripts\Activate.ps1
```

On macOS or Linux:

```sh
source .venv/bin/activate
```

Install the package:

```sh
python -m pip install -e ".[test]"
```

Create `.env` from `.env.example`, set unique database passwords and add your Gemini key to `GEMINI_API_KEY`. Keep `.env` private and do not commit it. Start PostgreSQL and initialize the read-only database role:

```sh
docker compose up -d db
docker compose run --rm db-init
```

Start the API:

```sh
uvicorn candordb.main:app --reload --env-file .env
```

The API is available at `http://localhost:8000`; interactive endpoint docs are at `http://localhost:8000/docs`.

## Run with Docker Compose

After setting `.env` as described above, start the database, initialization job, and API:

```sh
docker compose up --build
```

The API listens on port `8000`. Compose passes `AI_PROVIDER`, `GEMINI_API_KEY`, and `GEMINI_MODEL` to the API container.

## Configure generation

The default provider is `gemini`, using model `gemini-3.8-flash` through Google's official `google-genai` SDK. Set these environment variables to configure it:

```dotenv
AI_PROVIDER=gemini
GEMINI_API_KEY=your_api_key
GEMINI_MODEL=gemini-3.8-flash
```

Gemini API access is subject to Google's current [rate limits](https://ai.google.dev/gemini-api/docs/rate-limits) and [pricing](https://ai.google.dev/gemini-api/docs/pricing). Check those pages for the terms that apply to your account and model.

## Evaluate a dataset

The evaluator accepts UTF-8 JSON Lines with one question, SQLite database path, and reference SQL per row. See [docs/evaluation-dataset.md](docs/evaluation-dataset.md) for the format and behavior.

```sh
python -m candordb.evaluation path/to/questions.jsonl --output path/to/results.jsonl
```

Use `--provider` and `--model` to override the environment for an evaluation run. The evaluator runs SQLite in query-only mode and limits query results. The repository does not include benchmark data or claim a benchmark score.

## Checks

Run the focused automated suite with:

```sh
python -m pytest
```

The provider tests mock network responses and do not make live Gemini API calls.
