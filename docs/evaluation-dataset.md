# Evaluation dataset format

The evaluator reads UTF-8 JSON Lines. Each non-empty line contains one question, a path to a SQLite database, and its reference SQL:

```json
{"question":"Which product has the highest sales?","database":"databases/shop.sqlite","gold_sql":"SELECT product_name FROM sales ORDER BY amount DESC LIMIT 1"}
```

Database paths are relative to the JSONL file unless they are absolute. The evaluator inspects each database to build schema context, asks the configured Ollama model for SQL, and compares result rows against `gold_sql`. Row order is ignored while duplicate rows are preserved. Queries run with SQLite query-only mode and a 10,000-row evaluation cap.

Run an evaluation from the project root after installing requirements:

```sh
python -m candordb.evaluation path/to/questions.jsonl --output path/to/results.jsonl
```

Set `OLLAMA_BASE_URL` and `OLLAMA_MODEL` to configure Ollama, or pass `--ollama-url` and `--model`. The output contains one result per question; the command prints question count, correct count, and execution accuracy. No benchmark data is included in this repository.
