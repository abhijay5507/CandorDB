# CandorDB terminal prototype

CandorDB is an interactive Windows terminal application. It does not open a browser or require VS Code. Install it from PowerShell, then run `candordb` to ask questions in plain English.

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
5. Start CandorDB from PowerShell with `& ".venv\Scripts\python.exe" -m candordb.cli`. If you activate `.venv`, you can use the shorter `candordb` command.
6. Enter a question at the `CandorDB>` prompt. Use `:help` to see the available commands and `:quit` to exit.

The default connection URL in `.env.example` expects PostgreSQL on `localhost:5432`, database `candordb`, and user `candordb_reader`. If your server uses a different host, port, database, or password, update `DATABASE_URL`. Keep `.env` private; it contains your API key and database credentials.

## Schema retrieval

Schema retrieval uses lexical matching by default. It normalizes common singular and plural forms, maps a small set of conservative synonyms, and uses typo matching for unmatched words of at least five characters. To use semantic table retrieval as well, set `CANDORDB_RETRIEVAL_MODE=hybrid`. Hybrid mode sends the question and table/column names and types to Gemini embeddings; it does not send database rows. Embedding request failures fall back to lexical retrieval. `CANDORDB_EMBEDDING_MODEL` defaults to `gemini-embedding-001` and can be changed to another compatible Gemini embedding model.

Local question history is stored under `data`. Use `:history` to view it and `:clear` to remove it.

## Verifier status

The verifier is not trained for your database. The repository contains a scikit-learn training function, but there is no labeled benchmark model, local training command, or feedback-to-training pipeline yet. A successful query is labeled `UNVERIFIED`; a tie or lack of executable candidates is labeled `ABSTAIN`. Agreement between generated candidates is only a signal, not proof of correctness.

After showing a result, CandorDB lets you save `correct`, `incorrect`, or `unsure` feedback locally. Feedback does not train the verifier yet. Training requires trustworthy examples labeled as correct or incorrect. Benchmark labels can come from comparing candidate query results with reference SQL results; for day-to-day use, labels need a human or other trusted source. The training data must be separated from calibration and final evaluation data, and repeated questions and databases must not leak across splits. The current trainer requires at least 20 labeled rows, but that minimum alone is not enough to establish a reliable verifier. Keep checking generated SQL and results manually.

## Sharing the prototype

Share a project archive without `.env`, `.venv`, `data`, or `.git`. Each person needs Python, PostgreSQL, their own Gemini API key, and a read-only database connection. They run the same setup steps on their computer. This prototype is focused on Windows and does not provide remote hosting or a public website.
