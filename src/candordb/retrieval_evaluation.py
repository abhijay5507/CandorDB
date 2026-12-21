import argparse
import json
import os
import statistics
import time
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

from candordb.retrieval import (
    DEFAULT_EMBEDDING_MODEL,
    _embedding_vectors,
    cosine_similarity,
    retrieval_stats,
    retrieve_table_names,
)

FIXTURE_PATH = Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "retrieval-v2.json"
RETRIEVAL_CUTOFF = 5


def _load_fixture(path: Path) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    schemas = payload["schemas"]
    questions = payload["questions"]
    if len(questions) < 30:
        raise ValueError("The retrieval evaluation fixture must contain at least 30 questions")
    for question in questions:
        if question["schema"] not in schemas:
            raise ValueError("A question references an unknown schema")
        if not question["relevant_tables"]:
            raise ValueError("Every evaluation question must list relevant tables")
        if not set(question["relevant_tables"]).issubset(schemas[question["schema"]]["tables"]):
            raise ValueError("A question references a table missing from its schema")
    return schemas, questions


def _question_metrics(ranked: list[str], relevant: set[str], cutoff: int) -> dict[str, float]:
    top_tables = ranked[:cutoff]
    relevant_hits = len(set(top_tables) & relevant)
    first_relevant_rank = next(
        (rank for rank, table in enumerate(ranked, start=1) if table in relevant),
        None,
    )
    return {
        f"precision@{cutoff}": relevant_hits / cutoff,
        f"recall@{cutoff}": relevant_hits / len(relevant),
        "reciprocal_rank": 1 / first_relevant_rank if first_relevant_rank else 0.0,
    }


def _evaluate_mode(
    schemas: dict[str, Any],
    questions: list[dict[str, Any]],
    mode: str,
    model: str,
) -> dict[str, Any]:
    values = []
    latencies = []
    empty_results = 0
    mismatch_examples = []
    for item in questions:
        schema = schemas[item["schema"]]
        started = time.perf_counter()
        try:
            ranked = retrieve_table_names(
                item["question"],
                schema["tables"],
                schema["relationships"],
                mode=mode,
                model=model,
            )
        except ValueError:
            ranked = []
            empty_results += 1
        latencies.append((time.perf_counter() - started) * 1000)
        relevant = set(item["relevant_tables"])
        values.append(_question_metrics(ranked, relevant, RETRIEVAL_CUTOFF))
        if not relevant.issubset(ranked[:RETRIEVAL_CUTOFF]) or set(ranked[:RETRIEVAL_CUTOFF]) - relevant:
            if len(mismatch_examples) < 8:
                mismatch_examples.append(
                    {
                        "schema": item["schema"],
                        "question": item["question"],
                        "relevant_tables": sorted(relevant),
                        "retrieved_tables_at_5": ranked[:RETRIEVAL_CUTOFF],
                    }
                )
    return {
        "question_count": len(questions),
        "precision_at_5": statistics.fmean(value["precision@5"] for value in values),
        "recall_at_5": statistics.fmean(value["recall@5"] for value in values),
        "mrr": statistics.fmean(value["reciprocal_rank"] for value in values),
        "mean_latency_ms": statistics.fmean(latencies),
        "median_latency_ms": statistics.median(latencies),
        "empty_retrievals": empty_results,
        "mismatch_examples": mismatch_examples,
    }


def _run_live_smoke(model: str) -> dict[str, Any]:
    vector = _embedding_vectors(
        ["Which account received the largest payment?"], model, "RETRIEVAL_QUERY"
    )[0]
    similarity = cosine_similarity(vector, vector)
    if similarity < 0.999:
        raise ValueError("Cosine similarity validation failed")
    return {"status": "passed", "vector_dimensions": len(vector), "self_similarity": similarity}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--fixture", type=Path, default=FIXTURE_PATH)
    args = parser.parse_args()
    schemas, questions = _load_fixture(args.fixture)
    if args.live:
        load_dotenv(Path.cwd() / ".env", override=False)
    model = os.getenv("CANDORDB_EMBEDDING_MODEL", DEFAULT_EMBEDDING_MODEL).strip()
    if not model:
        raise SystemExit("CANDORDB_EMBEDDING_MODEL cannot be empty")
    report: dict[str, Any] = {
        "fixture": str(args.fixture),
        "fixture_type": "synthetic schema and question fixture; not real-world data",
        "schema_count": len(schemas),
        "question_count": len(questions),
        "retrieval_cutoff": RETRIEVAL_CUTOFF,
        "lexical": _evaluate_mode(schemas, questions, "lexical", model),
        "hybrid": {"status": "skipped", "reason": "pass --live to enable Gemini API requests"},
    }
    if args.live:
        if not os.getenv("GEMINI_API_KEY", "").strip():
            report["hybrid"] = {"status": "skipped", "reason": "GEMINI_API_KEY is not configured"}
        else:
            before = retrieval_stats()
            try:
                report["embedding_smoke"] = _run_live_smoke(model)
            except Exception as exc:
                report["embedding_smoke"] = {"status": "failed", "error_type": type(exc).__name__}
            report["hybrid"] = _evaluate_mode(schemas, questions, "hybrid", model)
            after = retrieval_stats()
            api_calls = after["api_calls"] - before["api_calls"]
            cache_hits = after["schema_cache_hits"] - before["schema_cache_hits"]
            cache_misses = after["schema_cache_misses"] - before["schema_cache_misses"]
            report["embedding_usage"] = {
                "model": model,
                "api_requests_attempted": api_calls,
                "schema_cache_hits": cache_hits,
                "schema_cache_misses": cache_misses,
                "schema_cache_hit_rate": cache_hits / (cache_hits + cache_misses)
                if cache_hits + cache_misses
                else 0.0,
                "lexical_fallbacks": after["fallbacks"] - before["fallbacks"],
            }
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
