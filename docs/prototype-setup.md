# CandorDB local prototype

CandorDB is used through a browser. A small local Python server runs in the background while the app is open; it listens only on this computer at `http://127.0.0.1:8000`. It is not a terminal-based question interface and does not require VS Code.

## What you need

- Windows 10 or 11
- Python 3.11 or newer, with the Python launcher (`py`)
- PostgreSQL installed and running on this computer
- A Gemini API key

CandorDB only needs read access to the PostgreSQL database. Use a dedicated PostgreSQL role that has `SELECT` access, not an administrator account.

## First run

1. Install and start PostgreSQL. Create a database named `candordb` using pgAdmin or `createdb -U postgres candordb`.
2. In PowerShell, set the reader password and run the sample schema setup from the project folder:

   ```powershell
   $env:CANDORDB_READER_PASSWORD = "choose-a-reader-password"
   psql -U postgres -d candordb -f sql/init.sql
   ```

   This creates a read-only `candordb_reader` role and a small sample products and sales dataset. Use that role for CandorDB.
3. Double-click `start_candordb.bat` in File Explorer. The first run creates `.venv`, installs the app dependencies, and creates `.env` from `.env.example`.
4. In the Notepad window, set `CANDORDB_READER_PASSWORD` to the password from step 2, set `DATABASE_URL` to your local database connection, and add your Gemini key to `GEMINI_API_KEY`. Save the file, close Notepad, and double-click `start_candordb.bat` again.
5. CandorDB opens in your browser. Ask a question about the sample sales data or your own database.

The default connection URL in `.env.example` expects PostgreSQL on `localhost:5432`, database `candordb`, and user `candordb_reader`. If your server uses a different host, port, database, or password, update `DATABASE_URL`. Keep `.env` private; it contains your API key and database credentials.

Leave the CandorDB server window open while using the browser app. Close that window to stop the local server. Local interaction history is stored under `data` and can be cleared from the app.

## Verifier status

The verifier is not trained for your database. The repository contains a scikit-learn training function, but there is no labeled benchmark model, local training command, or feedback-to-training pipeline yet. The current app therefore shows uncalibrated warnings and never claims that an answer is verified. Result agreement is only a signal, not proof of correctness.

The feedback buttons save a user's explicit label locally. They do not train the verifier. Training requires trustworthy examples labeled as correct or incorrect, with database and repeated-question leakage controlled, followed by separate calibration and evaluation data. The current trainer requires at least 20 labeled rows, but that minimum alone is not enough to establish a reliable verifier. Keep checking generated SQL and results manually.

## Sharing the prototype

Share a project archive without `.env`, `.venv`, `data`, or `.git`. Each person needs Python, PostgreSQL, their own Gemini API key, and a read-only database connection. They run the same setup steps on their computer. This prototype does not provide remote hosting or a public website.

The one-click launcher is for Windows. On macOS or Linux, install the project with `python -m pip install -e .`, configure `.env` using `.env.example`, then start it with `python -m candordb.launcher` from the project folder.
