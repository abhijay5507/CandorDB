# Evaluation dataset format

The evaluator reads UTF-8 JSON Lines. Each non-empty line represents one question and one SQLite database snapshot:

```json
{"question":"Which product has the highest sales?","database":"databases/shop.sqlite","gold_sql":"SELECT product_name FROM products ORDER BY revenue DESC LIMIT 1"}
```

`question`, `database`, and `gold_sql` are required non-empty strings. Database paths are relative to the JSONL file unless absolute. The gold SQL must be a read-only SQLite `SELECT` supported by the SQL guard. SQLite opens in query-only mode; each query is limited to 10,000 returned rows.

## Single-query evaluation

Run the existing one-query-per-question accuracy evaluation:

```powershell
python -m candordb.evaluation path/to/questions.jsonl --output path/to/evaluation-results.jsonl
```

Set `AI_PROVIDER`, `GEMINI_API_KEY`, and `GEMINI_MODEL` to configure generation, or pass `--provider` and `--model`. Output contains one record per question with the generated SQL, correctness, and any generation or execution error. The summary reports question count, correct count, and execution accuracy. This is a generation baseline, not a verifier training set.

## Candidate-level verifier examples

Add `--candidates` to request multiple candidates per question and write one labeled record per candidate:

```powershell
python -m candordb.evaluation path/to/questions.jsonl --candidates --output path/to/candidate-results.jsonl
```

The evaluator requests five candidates by default. Every candidate is validated and executed read-only. A candidate receives label `1` only when its result equals the gold SQL result; a candidate that fails validation or execution receives label `0`. Result equality compares ordered row sequences when the gold SQL contains `ORDER BY`, and duplicate-preserving row multisets otherwise. Columns are compared by position and value; column names are ignored. These labels describe result equivalence on that database snapshot, not SQL text equivalence or general correctness on other data.

Each JSONL output record has this schema. Result columns are compared by position, so duplicate column names do not affect labels:

```json
{"question":"Which product has the highest sales?","database":"C:/datasets/shop.sqlite","candidate_id":"candidate-1","sql":"SELECT product_name FROM products ORDER BY revenue DESC LIMIT 1","execution_success":true,"error":null,"features":{"candidate_id":"candidate-1","execution_success":1.0,"group_agreement":1.0,"duplicate_rate":0.0,"sql_length":0.008,"join_count":0.0,"subquery_count":0.0,"retrieval_overlap":1.0},"label":1}
```

Fields are:

- `question`, `database`, and `candidate_id` identify the question, resolved absolute database snapshot path, and individual candidate. Canonical paths keep alternate relative spellings of the same database together during splitting.
- `sql` is the candidate SQL. For a generated candidate that fails validation, it is the returned SQL; execution is skipped.
- `execution_success` indicates whether the candidate ran successfully.
- `error` is `null` for successful execution or a safe exception class name for an unsuccessful candidate.
- `features` contains the candidate identifier and the seven numeric features consumed by the current verifier: `execution_success`, `group_agreement`, `duplicate_rate`, `sql_length`, `join_count`, `subquery_count`, and `retrieval_overlap`.
- `label` is binary: `1` for result-equivalent to gold and `0` otherwise.

If generation fails or the reference query cannot be evaluated, the output contains an error record with `candidate_id`, `sql`, `features`, and `label` set to `null`. Such records are not candidate training examples and must be excluded from training.

## Leakage-safe splitting and limits

Before training or evaluation, group records so that no database appears in more than one split and normalized repeated questions stay together. `leakage_group_ids` connects databases that share a question, including transitive overlaps. `split_by_database` rejects a dataset if those constraints leave fewer than two independent groups. Use separate groups for model fitting, probability calibration, and final evaluation; do not tune a verifier gate on the final evaluation split.

Result-equivalence labels depend on the correctness of each gold query and the contents of its database snapshot. A wrong or stale gold result creates a wrong label. A matching result does not prove correctness for other snapshots or future data. Candidate agreement is a feature, not a label. Human feedback attached to an interaction must not be copied to all its candidates.

No benchmark dataset is included in the repository, and no model is trained by this evaluator. The existing verifier training minimum is only a basic input check; dataset size and group count must be sufficient for meaningful calibration and evaluation.
