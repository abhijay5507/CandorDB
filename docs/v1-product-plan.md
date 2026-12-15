# CandorDB prototype plan

## Product decisions

CandorDB is a local prototype for one person at a time. A browser interface sends natural-language questions to the local Python service. The service uses Gemini to draft PostgreSQL queries, validates them, runs them with a read-only database role, and shows results for manual review. The current supported path is Windows with the `start_candordb.bat` launcher; macOS and Linux can run the Python launcher manually.

This project is not a hosted service, installer, or final product. There is no Docker or Compose deployment. A friend runs their own local copy, provides their own Gemini key, and connects their own PostgreSQL database. See `docs/prototype-setup.md` for setup steps.

Users provide their own Gemini API key and a read-only PostgreSQL connection. The source database URL and local metadata database URL are separate. The app binds to loopback, keeps history locally for 30 days by default, and provides a clear-history action. It sends questions and retrieved schema to Gemini. Query result rows stay on the local machine. Sampled database values are not sent.

The SQL guard and database permissions enforce read-only behavior, statement timeouts, row limits, and public-schema access. Prompt wording is not a security boundary. The verifier estimates reliability; it cannot prove correctness without trusted labels. A new database starts in warning mode. Only confirmed feedback may contribute labels, and feedback is not assumed true without confirmation.

## Implemented prototype pieces

- PostgreSQL schema and foreign-key-aware retrieval.
- Five SQL candidates, guard validation, read-only execution, result grouping, and one validated repair attempt when candidates fail.
- A same-origin browser interface, local 30-day history, clear-history action, and explicit feedback storage.
- A scikit-learn logistic-regression training function with grouped splitting, probability calibration, metrics, and a risk gate.
- SQLite benchmark evaluation helpers that preserve ordered results when reference SQL uses `ORDER BY` and otherwise compare duplicate-preserving row multisets.
- A Windows first-run launcher that creates a local Python environment and opens the browser.

## Known prototype limits

- No verifier model has been trained on benchmark labels, and no benchmark report exists.
- Feedback is stored but is not currently used for training.
- Answers remain warnings or abstentions. The app does not claim that agreement among generated candidates proves correctness.
- The verifier trainer is a library function, not a user-facing training workflow. Use trusted labeled data and independent calibration/evaluation sets before considering any future promotion behavior.
- PostgreSQL and a Gemini API key must be configured by each user.
- Installation and sharing have only been designed for a small prototype audience. There is no public website, hosted account system, automatic updater, or deployment pipeline.

## Next development steps

1. Use the local browser prototype with a sample PostgreSQL database and inspect generated SQL and results.
2. Collect a small, licensed evaluation dataset and measure generation, retrieval, and verifier behavior. Report measured results only.
3. Build an explicit local verifier training workflow only after labels, splits, and evaluation criteria are defined.
4. Improve packaging and cross-platform startup after the prototype workflow is stable and user feedback justifies it.

## Benchmark data

No benchmark data is bundled. Before using or redistributing a benchmark subset, check its license and the provenance and terms of any database files. Start with a small Spider subset; defer BIRD until subset provenance and storage/runtime costs are understood.
