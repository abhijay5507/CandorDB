# CandorDB local prototype

CandorDB is a local PostgreSQL question and answer prototype with a browser interface. Its API and data processing stay on your computer; the interface is served from the same local service. You do not need VS Code to use the built application.

## What you need

- Windows 10 or 11
- Python 3.11 or newer, with the Python launcher (`py`)
- PostgreSQL installed and running on this computer
- A Gemini API key

CandorDB only needs read access to the PostgreSQL database. Use a dedicated PostgreSQL role that has `SELECT` access, not an administrator account.

## Install and run

1. Install and start PostgreSQL. Create a database named `candordb` using pgAdmin or `createdb -U postgres candordb`.
2. In PowerShell, set the reader password and run the sample schema setup from the project folder:

   ```powershell
   $env:CANDORDB_READER_PASSWORD = "choose-a-reader-password"
   psql -U postgres -d candordb -f sql/init.sql
   ```

   This creates a read-only `candordb_reader` role and a small sample products and sales dataset. Use that role for CandorDB.
3. Open PowerShell in the CandorDB project folder and install the app:

   ```powershell
   py -3 -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -e .
   Copy-Item .env.example .env
   notepad .env
   ```

4. In `.env`, set `CANDORDB_READER_PASSWORD` to the password from step 2, set `DATABASE_URL` to your local database connection, and add your Gemini key to `GEMINI_API_KEY`. Save the file.
5. Install the local web server support and start CandorDB from PowerShell:

   ```powershell
   & ".venv\Scripts\python.exe" -m pip install -e ".[web]"
   & ".venv\Scripts\python.exe" -m uvicorn candordb.main:app --host 127.0.0.1 --port 8000
   ```

6. Open `http://127.0.0.1:8000` in a browser. The service binds to loopback and is not exposed to the local network.

For frontend development, install Node.js 20.19 or newer, then use two PowerShell windows. In the first, start the backend command above. In the second:

```powershell
Set-Location frontend
npm.cmd install
npm.cmd run dev
```

Open `http://127.0.0.1:5173`. Vite forwards `/health` and `/v1` requests to the local backend. To run the production frontend through the backend, run `npm.cmd run build` from `frontend`, then start the backend and open `http://127.0.0.1:8000`.

The original terminal command remains available with `& ".venv\Scripts\python.exe" -m candordb.cli`.

The default connection URL in `.env.example` expects PostgreSQL on `localhost:5432`, database `candordb`, and user `candordb_reader`. If your server uses a different host, port, database, or password, update `DATABASE_URL`. Keep `.env` private; it contains your API key and database credentials.

## Schema retrieval

Schema retrieval uses lexical matching by default. It normalizes common singular and plural forms, maps a small set of conservative synonyms, and uses typo matching for unmatched words of at least five characters. To use semantic table retrieval as well, set `CANDORDB_RETRIEVAL_MODE=hybrid`. Hybrid mode sends the question and table/column names and types to Gemini embeddings; it does not send database rows. Embedding request failures fall back to lexical retrieval. `CANDORDB_EMBEDDING_MODEL` defaults to `gemini-embedding-001` and can be changed to another compatible Gemini embedding model.

To evaluate retrieval on the repository's synthetic multi-schema fixture, run `python -m candordb.retrieval_evaluation`. This reports lexical Precision@5, Recall@5, MRR, and latency without network access. To compare hybrid retrieval using real Gemini embeddings, run `python -m candordb.retrieval_evaluation --live`; this explicitly sends the fixture questions and synthetic schema descriptions to Gemini and reports embedding requests, cache reuse, fallbacks, and hybrid metrics. Set `GEMINI_API_KEY` and optionally `CANDORDB_EMBEDDING_MODEL` in `.env` first. The fixture results are not a real-world benchmark.

Local question history is stored under `data`. Use `:history` to view it and `:clear` to remove it.

## Verifier status

The verifier is not trained for your database. The repository contains a scikit-learn training function, but there is no labeled benchmark model, local training command, or feedback-to-training pipeline yet. A successful query is labeled `UNVERIFIED`; a tie or lack of executable candidates is labeled `ABSTAIN`. Agreement between generated candidates is only a signal, not proof of correctness.

After showing a result, CandorDB lets you save `correct`, `incorrect`, or `unsure` feedback locally. Feedback does not train the verifier yet. Training requires trustworthy examples labeled as correct or incorrect. Benchmark labels can come from comparing candidate query results with reference SQL results; for day-to-day use, labels need a human or other trusted source. The training data must be separated from calibration and final evaluation data, and repeated questions and databases must not leak across splits. The current trainer requires at least 20 labeled rows, but that minimum alone is not enough to establish a reliable verifier. Keep checking generated SQL and results manually.

## Sharing the prototype

Share a project archive without `.env`, `.venv`, `data`, or `.git`. Each person needs Python, PostgreSQL, their own Gemini API key, and a read-only database connection. They run the same setup steps on their computer. This prototype is focused on Windows and does not provide remote hosting or a public website.
