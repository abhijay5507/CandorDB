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

## Synthetic Text-to-SQL benchmark v1

The separate `benchmarks/text_to_sql_v1` dataset contains five synthetic SQLite database snapshots and 60 questions, with 12 questions per schema. Categories include basic selection, filtering, sorting, count, sum, average, minimum, maximum, grouping and having, joins, subqueries, date analytics, distinct values, numeric comparisons, and more complex analytics. Each JSONL row has `dataset_version`, `question_id`, `database_id`, `database`, `category`, `question`, and `gold_sql`. Rebuild the snapshots and question file from the checked-in deterministic builder with:

```powershell
python benchmarks/text_to_sql_v1/build_dataset.py
```

Validate gold queries and run the live Gemini benchmark explicitly:

```powershell
$env:GEMINI_API_KEY = "your-key"
$env:AI_PROVIDER = "gemini"
$env:GEMINI_MODEL = "gemini-3.8-flash"
python -m candordb.text_to_sql_benchmark benchmarks/text_to_sql_v1/questions.jsonl
```

Or install the project and run `candordb-benchmark` with the dataset path. The command requires `GEMINI_API_KEY` when Gemini is selected; normal pytest commands do not make provider requests. `--provider` and `--model` override the configured values. Reports and detailed per-question/candidate records default to `evaluation_runs/benchmark-report.json` and `evaluation_runs/benchmark-details.jsonl`; pass `--report` and `--details` to choose other paths. These evaluation outputs are ignored by Git by default.

The benchmark makes up to two generation requests per question: one for the single-query baseline and one batch request asking Gemini for five candidates. A candidate batch request is one API request, not five. Enabling hybrid retrieval makes additional embedding requests; its schema vectors are cached in process, while each uncached question may require an embedding request. Actual provider billing depends on current model pricing and token usage, so this tool reports request counts and timing rather than estimating money.

The JSON report records UTC timestamp, dataset version, provider/model, question/schema counts, single-query result accuracy, candidate-level accuracy, selected-winner accuracy, coverage, abstention, tie and failure counts, latency summaries, and category metrics. Candidate attempts are the unique non-empty SQL statements after the existing ensemble deduplication step; `generated_candidate_count` and `duplicate_candidate_count` expose the pre-deduplication totals. Single-generation time measures the generation call and response parsing. Single validation/execution includes the guard, SQLite query and gold comparison. Candidate-generation time measures its generation call and response parsing; candidate validation/execution/voting covers guard checks, SQLite execution, result grouping and selection. Total time is per question from schema preparation to completion of both paths, excluding process startup and report writing. Retrieval precision/recall is not included in SQL execution metrics.

Gold SQL ordering controls ordered comparison. When gold SQL lacks `ORDER BY`, rows are compared as a multiset, preserving duplicates; values are compared by column position. The winner is the unique largest result-equivalence group. Ties abstain. Candidate agreement is not correctness: every candidate and selected winner is independently checked against the gold result. Synthetic benchmark metrics do not establish real-world performance.

## Candidate-level verifier examples

Add `--candidates` to request multiple candidates per question and write one labeled record per candidate:

```powershell
python -m candordb.evaluation path/to/questions.jsonl --candidates --output path/to/candidate-results.jsonl
```

The evaluator requests five candidates by default. Every candidate is validated and executed read-only. A candidate receives label `1` only when its result equals the gold SQL result; a candidate that fails validation or execution receives label `0`. Result equality compares ordered row sequences when the gold SQL contains `ORDER BY`, and duplicate-preserving row multisets otherwise. Columns are compared by position and value; column names are ignored. These labels describe result equivalence on that database snapshot, not SQL text equivalence or general correctness on other data.

Each JSONL output record has this schema. Result columns are compared by position, so duplicate column names do not affect labels:

```json
{"question":"Which product has the highest sales?","database":"C:/datasets/shop.sqlite","candidate_id":"candidate-1","sql":"SELECT product_name FROM products ORDER BY revenue DESC LIMIT 1","execution_success":true,"error":null,"result_group":"a12bc34","group_size":5,"selected":true,"label_source":"benchmark","features":{"candidate_id":"candidate-1","execution_success":1.0,"group_agreement":1.0,"duplicate_rate":0.0,"sql_length":0.008,"join_count":0.0,"subquery_count":0.0,"retrieval_overlap":1.0},"label":1}
```

Fields are:

- `question`, `database`, and `candidate_id` identify the question, resolved absolute database snapshot path, and individual candidate. Canonical paths keep alternate relative spellings of the same database together during splitting.
- `sql` is the candidate SQL. For a generated candidate that fails validation, it is the returned SQL; execution is skipped.
- `execution_success` indicates whether the candidate ran successfully.
- `error` is `null` for successful execution or a safe exception class name for an unsuccessful candidate.
- `result_group` and `group_size` identify the local result-voting group. `selected` marks only the unique largest-group winner; ties have no selected candidate and are excluded from winner-verifier training.
- `label_source` is `benchmark` for gold-result labels. Human feedback exports use `human_confirmed` and are only recorded for a specific executed candidate.
- `features` contains the candidate identifier and the seven numeric features consumed by the current verifier: `execution_success`, `group_agreement`, `duplicate_rate`, `sql_length`, `join_count`, `subquery_count`, and `retrieval_overlap`.
- `label` is binary: `1` for result-equivalent to gold and `0` otherwise.

If generation fails or the reference query cannot be evaluated, the output contains an error record with `candidate_id`, `sql`, `features`, and `label` set to `null`. Such records are not candidate training examples and must be excluded from training.

## Leakage-safe splitting and limits

Before training or evaluation, group records so that no database appears in more than one split and normalized repeated questions stay together. `leakage_group_ids` connects databases that share a question, including transitive overlaps. `split_by_database` rejects a dataset if those constraints leave fewer than two independent groups. Use separate groups for model fitting, probability calibration, and final evaluation; do not tune a verifier gate on the final evaluation split.

Result-equivalence labels depend on the correctness of each gold query and the contents of its database snapshot. A wrong or stale gold result creates a wrong label. A matching result does not prove correctness for other snapshots or future data. Candidate agreement is a feature, not a label. Human feedback attached to an interaction must not be copied to all its candidates.

No benchmark dataset is included in the repository, and no model is trained by this evaluator. The existing verifier training minimum is only a basic input check; dataset size and group count must be sufficient for meaningful calibration and evaluation.

## Verifier training and model comparison

Train using only candidate JSONL created with `--candidates`:

```powershell
candordb-train-verifier path/to/candidate-results.jsonl
```

The trainer uses only the unique selected candidate for each question. Tied questions are excluded from winner scoring. Database groups and normalized repeated questions are kept together in four partitions: model fit, probability calibration, validation, and final test. The validation partition selects among Logistic Regression and Random Forest. The test partition reports the selected model once. Install the optional CatBoost experiment from the checkout with `pip install -e ".[verifier]"` and pass `--catboost`; a Logistic Regression plus CatBoost soft vote is retained only when validation Brier score improves by at least 0.01 and validation precision does not decline.

The output artifact is written under the Windows user application data directory (`%LOCALAPPDATA%\CandorDB\verifier.joblib`) by default. `CANDORDB_VERIFIER_PATH` overrides it. The JSON report contains model metrics, partition sizes, and gate state. The confidence bound uses independent database groups and measures average error within databases that have accepted questions; it does not prove answer-level correctness. An artifact can produce a probability estimate in the terminal, but benchmark calibration does not transfer to a user's database, so results remain warnings pending enough local database-group evidence. Never load an artifact from an untrusted source.

`--feedback` includes explicit `correct`/`incorrect` feedback only when it is confirmed and tied to the selected executed candidate. `unsure`, old interaction-level feedback, and feedback without a candidate identifier are excluded. The report keeps benchmark and human-confirmed label counts distinct. Human feedback is not proof; it is a user label for a specific candidate.

Spider and BIRD are not downloaded or bundled by CandorDB. For Spider 1.0, map each question object's `question`, `db_id`, and `query` fields to the JSONL fields, and map `db_id` to its SQLite file. The official project lists Spider under CC BY-SA 4.0 ([Spider dataset](https://yale-lily.github.io/spider)). For BIRD Mini-Dev, map `question`, `db_id`, and `SQL`; keep `evidence` out of the label and feature fields unless the generation prompt is explicitly configured to use it. Its current dataset card lists a 500-row SQLite split and CC BY-SA 4.0 ([BIRD Mini-Dev](https://huggingface.co/datasets/birdsql/bird_mini_dev)). Pin the exact source revision and preserve dataset/version/source metadata outside the row format. Do not combine database snapshots from different sources under the same database identifier. Review the terms before sharing derived datasets or artifacts.
