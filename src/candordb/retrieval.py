import hashlib
import json
import os
import re
from collections import OrderedDict
from difflib import SequenceMatcher
from math import sqrt
from typing import Callable

from google import genai
from google.genai import types

TOKEN_PATTERN = re.compile(r"[a-z0-9]+")
IGNORED_TOKENS = {
    "a", "all", "an", "and", "are", "by", "for", "from", "give", "in",
    "list", "me", "of", "show", "the", "to", "what", "which", "with",
}
MAX_RETRIEVED_TABLES = 12
MAX_SCHEMA_CACHE_ENTRIES = 8
FUZZY_SIMILARITY_THRESHOLD = 0.88
SEMANTIC_RANK_WEIGHT = 1
LEXICAL_RANK_WEIGHT = 2
RRF_CONSTANT = 60
DEFAULT_EMBEDDING_MODEL = "gemini-embedding-001"
SYNONYM_GROUPS = (
    {"revenue", "income", "earning", "earnings"},
    {"customer", "client"},
    {"product", "item"},
)
NON_PLURAL_ENDINGS = ("ss", "us", "is")
NON_PLURAL_WORDS = {"series", "species"}
_SCHEMA_EMBEDDING_CACHE: OrderedDict[tuple[str, str], dict[str, tuple[float, ...]]] = OrderedDict()
_EMBEDDING_STATS = {"api_calls": 0, "schema_cache_hits": 0, "schema_cache_misses": 0, "fallbacks": 0}
_SYNONYM_CANONICAL = {
    term: min(group) for group in SYNONYM_GROUPS for term in group
}


def retrieval_stats() -> dict[str, int]:
    return dict(_EMBEDDING_STATS)


def normalize_token(token: str) -> str:
    if token in NON_PLURAL_WORDS:
        return token
    if token.endswith("ies") and len(token) > 3:
        return token[:-3] + "y"
    if token.endswith("s") and len(token) > 3 and not token.endswith(NON_PLURAL_ENDINGS):
        return token[:-1]
    return token


def tokenize(value: str) -> set[str]:
    expanded = re.sub(r"([a-z])([A-Z])", r"\1 \2", value)
    return {
        _SYNONYM_CANONICAL.get(normalized, normalized)
        for token in TOKEN_PATTERN.findall(expanded.casefold())
        if token not in IGNORED_TOKENS
        for normalized in [normalize_token(token)]
    }


def _base_tokens(value: str) -> set[str]:
    expanded = re.sub(r"([a-z])([A-Z])", r"\1 \2", value)
    return {
        normalize_token(token)
        for token in TOKEN_PATTERN.findall(expanded.casefold())
        if token not in IGNORED_TOKENS
    }


def retrieval_metrics(retrieved_tables: list[str], relevant_tables: set[str]) -> dict[str, float]:
    if not relevant_tables:
        raise ValueError("At least one relevant table is required")
    retrieved = set(retrieved_tables)
    matches = retrieved & relevant_tables
    reciprocal_rank = next(
        (1 / index for index, table in enumerate(retrieved_tables, start=1) if table in relevant_tables),
        0.0,
    )
    return {
        "precision": len(matches) / len(retrieved) if retrieved else 0.0,
        "recall": len(matches) / len(relevant_tables),
        "reciprocal_rank": reciprocal_rank,
    }


def _schema_tokens(table_name: str, columns: list[tuple[str, str]]) -> tuple[set[str], set[str]]:
    return tokenize(table_name), set().union(*(tokenize(name) for name, _ in columns))


def _fuzzy_overlap(question_tokens: set[str], table_tokens: set[str], column_tokens: set[str]) -> tuple[int, int]:
    unmatched_question_tokens = question_tokens - table_tokens - column_tokens
    if not unmatched_question_tokens:
        return 0, 0
    fuzzy_table = 0
    fuzzy_column = 0
    for question_token in sorted(unmatched_question_tokens):
        if len(question_token) < 5:
            continue
        if any(
            len(schema_token) >= 5
            and _fuzzy_match(question_token, schema_token)
            for schema_token in table_tokens
        ):
            fuzzy_table += 1
        elif any(
            len(schema_token) >= 5
            and _fuzzy_match(question_token, schema_token)
            for schema_token in column_tokens
        ):
            fuzzy_column += 1
    return fuzzy_table, fuzzy_column


def _fuzzy_match(question_token: str, schema_token: str) -> bool:
    if SequenceMatcher(None, question_token, schema_token).ratio() >= FUZZY_SIMILARITY_THRESHOLD:
        return True
    if len(question_token) != len(schema_token):
        return False
    differences = [
        index
        for index, (question_character, schema_character) in enumerate(zip(question_token, schema_token))
        if question_character != schema_character
    ]
    return (
        len(differences) == 2
        and differences[1] == differences[0] + 1
        and question_token[differences[0]] == schema_token[differences[1]]
        and question_token[differences[1]] == schema_token[differences[0]]
    )


def _lexical_scores(
    question: str,
    tables: dict[str, list[tuple[str, str]]],
) -> dict[str, float]:
    question_tokens = tokenize(question)
    fuzzy_question_tokens = _base_tokens(question)
    if not question_tokens:
        raise ValueError("Question does not identify any searchable schema terms")
    all_fuzzy_schema_tokens = set()
    for table_name, columns in tables.items():
        all_fuzzy_schema_tokens.update(_base_tokens(table_name))
        for column_name, _ in columns:
            all_fuzzy_schema_tokens.update(_base_tokens(column_name))
    unmatched_question_tokens = fuzzy_question_tokens - all_fuzzy_schema_tokens
    scores = {}
    for table_name, columns in tables.items():
        table_tokens, column_tokens = _schema_tokens(table_name, columns)
        exact_table = len(question_tokens & table_tokens)
        exact_column = len(question_tokens & column_tokens)
        fuzzy_table_tokens = _base_tokens(table_name)
        fuzzy_column_tokens = set().union(*(_base_tokens(name) for name, _ in columns))
        fuzzy_table, fuzzy_column = _fuzzy_overlap(
            unmatched_question_tokens, fuzzy_table_tokens, fuzzy_column_tokens
        )
        score = exact_table * 3 + exact_column * 2 + fuzzy_table * 1.5 + fuzzy_column
        if score:
            scores[table_name] = score
    return scores


def _schema_fingerprint(
    tables: dict[str, list[tuple[str, str]]],
    relationships: list[tuple[str, str]],
) -> str:
    serialized = json.dumps(
        {"tables": tables, "relationships": sorted(relationships)},
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def _table_descriptions(
    tables: dict[str, list[tuple[str, str]]],
    relationships: list[tuple[str, str]],
) -> dict[str, str]:
    descriptions = {}
    for table_name, columns in tables.items():
        related = sorted(
            f"{source} -> {target}"
            for source, target in relationships
            if source == table_name or target == table_name
        )
        column_text = ", ".join(f"{name} ({data_type})" for name, data_type in columns)
        relationship_text = f" Foreign keys: {', '.join(related)}." if related else ""
        descriptions[table_name] = f"Table {table_name}. Columns: {column_text}.{relationship_text}"
    return descriptions


def _embedding_vectors(
    texts: list[str],
    model: str,
    task_type: str,
    embedder: Callable[[list[str], str, str], list[list[float]]] | None = None,
) -> list[tuple[float, ...]]:
    if embedder is not None:
        raw_vectors = embedder(texts, model, task_type)
    else:
        api_key = os.getenv("GEMINI_API_KEY", "").strip()
        if not api_key:
            raise RuntimeError("GEMINI_API_KEY is not configured")
        _EMBEDDING_STATS["api_calls"] += 1
        with genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(timeout=10000),
        ) as client:
            response = client.models.embed_content(
                model=model,
                contents=texts,
                config=types.EmbedContentConfig(task_type=task_type),
            )
        raw_vectors = [embedding.values for embedding in response.embeddings or []]
    if len(raw_vectors) != len(texts):
        raise ValueError("Embedding response count does not match the request")
    vectors = []
    for raw_vector in raw_vectors:
        if not raw_vector or any(not isinstance(value, (int, float)) for value in raw_vector):
            raise ValueError("Embedding response contains an invalid vector")
        vector = tuple(float(value) for value in raw_vector)
        if any(not _is_finite(value) for value in vector) or not any(vector):
            raise ValueError("Embedding response contains an invalid vector")
        vectors.append(vector)
    if len({len(vector) for vector in vectors}) > 1:
        raise ValueError("Embedding response vectors have inconsistent dimensions")
    return vectors


def _is_finite(value: float) -> bool:
    return value == value and abs(value) != float("inf")


def _schema_vectors(
    tables: dict[str, list[tuple[str, str]]],
    relationships: list[tuple[str, str]],
    model: str,
    embedder: Callable[[list[str], str, str], list[list[float]]] | None = None,
) -> dict[str, tuple[float, ...]]:
    fingerprint = _schema_fingerprint(tables, relationships)
    cache_key = model, fingerprint
    cached = _SCHEMA_EMBEDDING_CACHE.get(cache_key)
    if cached is not None:
        _EMBEDDING_STATS["schema_cache_hits"] += 1
        _SCHEMA_EMBEDDING_CACHE.move_to_end(cache_key)
        return cached
    _EMBEDDING_STATS["schema_cache_misses"] += 1
    descriptions = _table_descriptions(tables, relationships)
    names = sorted(descriptions)
    vectors = _embedding_vectors(
        [descriptions[name] for name in names], model, "RETRIEVAL_DOCUMENT", embedder
    )
    result = dict(zip(names, vectors))
    _SCHEMA_EMBEDDING_CACHE[cache_key] = result
    _SCHEMA_EMBEDDING_CACHE.move_to_end(cache_key)
    while len(_SCHEMA_EMBEDDING_CACHE) > MAX_SCHEMA_CACHE_ENTRIES:
        _SCHEMA_EMBEDDING_CACHE.popitem(last=False)
    return result


def cosine_similarity(left: tuple[float, ...], right: tuple[float, ...]) -> float:
    if not left or len(left) != len(right):
        return 0.0
    left_norm = sqrt(sum(value * value for value in left))
    right_norm = sqrt(sum(value * value for value in right))
    if not left_norm or not right_norm:
        return 0.0
    return sum(a * b for a, b in zip(left, right)) / (left_norm * right_norm)


def _semantic_scores(
    question: str,
    tables: dict[str, list[tuple[str, str]]],
    relationships: list[tuple[str, str]],
    model: str,
    embedder: Callable[[list[str], str, str], list[list[float]]] | None = None,
) -> dict[str, float]:
    schema_vectors = _schema_vectors(tables, relationships, model, embedder)
    query_vector = _embedding_vectors([question], model, "RETRIEVAL_QUERY", embedder)[0]
    scores = {}
    for table_name, vector in schema_vectors.items():
        similarity = cosine_similarity(vector, query_vector)
        if similarity > 0:
            scores[table_name] = similarity
    return scores


def _rank_scores(scores: dict[str, float]) -> list[str]:
    return sorted(scores, key=lambda name: (-scores[name], name))


def _hybrid_rankings(
    lexical_scores: dict[str, float],
    semantic_scores: dict[str, float],
) -> list[str]:
    lexical_rank = _rank_scores(lexical_scores)
    semantic_rank = _rank_scores(semantic_scores)
    fused_scores = {}
    for rank, table_name in enumerate(lexical_rank, start=1):
        fused_scores[table_name] = LEXICAL_RANK_WEIGHT / (RRF_CONSTANT + rank)
    for rank, table_name in enumerate(semantic_rank, start=1):
        fused_scores[table_name] = fused_scores.get(table_name, 0.0) + SEMANTIC_RANK_WEIGHT / (RRF_CONSTANT + rank)
    return sorted(fused_scores, key=lambda name: (-fused_scores[name], name))


def _select_tables(
    ranked_tables: list[str],
    tables: dict[str, list[tuple[str, str]]],
    relationships: list[tuple[str, str]],
) -> list[str]:
    selected = ranked_tables[:MAX_RETRIEVED_TABLES]
    if not selected:
        raise ValueError("No relevant tables were found for the question")
    selected_set = set(selected)
    neighbors = {table_name: set() for table_name in selected}
    for source_table, target_table in relationships:
        if source_table in selected_set and target_table in tables:
            neighbors[source_table].add(target_table)
        if target_table in selected_set and source_table in tables:
            neighbors[target_table].add(source_table)
    for table_name in sorted(selected):
        if len(selected) >= MAX_RETRIEVED_TABLES:
            break
        for neighbor in sorted(neighbors.get(table_name, ())):
            if neighbor not in selected_set:
                selected.append(neighbor)
                selected_set.add(neighbor)
                if len(selected) >= MAX_RETRIEVED_TABLES:
                    break
    return selected


def retrieve_table_names(
    question: str,
    tables: dict[str, list[tuple[str, str]]],
    relationships: list[tuple[str, str]],
    mode: str = "lexical",
    model: str = DEFAULT_EMBEDDING_MODEL,
    embedder: Callable[[list[str], str, str], list[list[float]]] | None = None,
) -> list[str]:
    if mode not in {"lexical", "hybrid"}:
        raise ValueError("CANDORDB_RETRIEVAL_MODE must be 'lexical' or 'hybrid'")
    lexical_scores = _lexical_scores(question, tables)
    if mode == "lexical":
        ranked_tables = _rank_scores(lexical_scores)
    else:
        try:
            semantic_scores = _semantic_scores(question, tables, relationships, model, embedder)
            ranked_tables = _hybrid_rankings(lexical_scores, semantic_scores)
        except Exception:
            _EMBEDDING_STATS["fallbacks"] += 1
            ranked_tables = _rank_scores(lexical_scores)
    return _select_tables(ranked_tables, tables, relationships)


def retrieve_schema_context(
    question: str,
    tables: dict[str, list[tuple[str, str]]],
    relationships: list[tuple[str, str]],
) -> str:
    mode = os.getenv("CANDORDB_RETRIEVAL_MODE", "lexical").strip().casefold()
    if mode not in {"lexical", "hybrid"}:
        raise ValueError("CANDORDB_RETRIEVAL_MODE must be 'lexical' or 'hybrid'")
    model = os.getenv("CANDORDB_EMBEDDING_MODEL", DEFAULT_EMBEDDING_MODEL).strip()
    if not model:
        raise ValueError("CANDORDB_EMBEDDING_MODEL cannot be empty")
    selected = retrieve_table_names(question, tables, relationships, mode=mode, model=model)
    definitions = []
    for table_name in sorted(selected):
        columns = ", ".join(
            f"{column_name} ({data_type})" for column_name, data_type in tables[table_name]
        )
        definitions.append(f"{table_name}: {columns}")
    selected_relationships = sorted(
        (source, target)
        for source, target in relationships
        if source in selected and target in selected
    )
    if selected_relationships:
        definitions.append(
            "Foreign keys: "
            + ", ".join(f"{source} -> {target}" for source, target in selected_relationships)
        )
    return "\n".join(definitions)
