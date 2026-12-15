import re

TOKEN_PATTERN = re.compile(r"[a-z0-9]+")
IGNORED_TOKENS = {
    "a",
    "all",
    "an",
    "and",
    "are",
    "by",
    "for",
    "from",
    "give",
    "in",
    "list",
    "me",
    "of",
    "show",
    "the",
    "to",
    "what",
    "which",
    "with",
}
MAX_RETRIEVED_TABLES = 12


def tokenize(value: str) -> set[str]:
    expanded = re.sub(r"([a-z])([A-Z])", r"\1 \2", value)
    return {token for token in TOKEN_PATTERN.findall(expanded.casefold()) if token not in IGNORED_TOKENS}


def retrieval_metrics(retrieved_tables: list[str], relevant_tables: set[str]) -> dict[str, float]:
    if not relevant_tables:
        raise ValueError("At least one relevant table is required")
    retrieved = set(retrieved_tables)
    matches = retrieved & relevant_tables
    reciprocal_rank = next((1 / index for index, table in enumerate(retrieved_tables, start=1) if table in relevant_tables), 0.0)
    return {
        "precision": len(matches) / len(retrieved) if retrieved else 0.0,
        "recall": len(matches) / len(relevant_tables),
        "reciprocal_rank": reciprocal_rank,
    }


def retrieve_schema_context(
    question: str,
    tables: dict[str, list[tuple[str, str]]],
    relationships: list[tuple[str, str]],
) -> str:
    question_tokens = tokenize(question)
    if not question_tokens:
        raise ValueError("Question does not identify any searchable schema terms")

    scores = {}
    for table_name, columns in tables.items():
        table_tokens = tokenize(table_name)
        column_tokens = set().union(*(tokenize(column_name) for column_name, _ in columns))
        score = len(question_tokens & table_tokens) * 3 + len(question_tokens & column_tokens) * 2
        if score:
            scores[table_name] = score

    selected = set(sorted(scores, key=lambda name: (-scores[name], name))[:MAX_RETRIEVED_TABLES])
    if not selected:
        raise ValueError("No relevant tables were found for the question")

    neighbors = {}
    for source_table, target_table in relationships:
        if source_table in selected and target_table in tables:
            neighbors.setdefault(source_table, set()).add(target_table)
        if target_table in selected and source_table in tables:
            neighbors.setdefault(target_table, set()).add(source_table)

    for table_name in sorted(selected):
        if len(selected) >= MAX_RETRIEVED_TABLES:
            break
        remaining = MAX_RETRIEVED_TABLES - len(selected)
        selected.update(sorted(neighbors.get(table_name, ()))[:remaining])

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
