from candordb.generation.base import GenerationError, GenerationProvider, ProviderConfigurationError, TransientGenerationError
from candordb.generation.factory import get_generator


def _close_if_owned(generator: GenerationProvider, owned: bool) -> None:
    if owned:
        close = getattr(generator, "close", None)
        if close is not None:
            close()


def generate_sql(
    question: str,
    schema: str,
    dialect: str,
    model: str | None = None,
    provider: str | None = None,
    generator: GenerationProvider | None = None,
) -> str:
    active_generator = generator or get_generator(provider_name=provider, model_name=model)
    try:
        return active_generator.generate_sql(question, schema, dialect)
    finally:
        _close_if_owned(active_generator, generator is None)


def generate_candidates(question: str, schema: str, dialect: str, count: int = 5, model: str | None = None, provider: str | None = None, generator: GenerationProvider | None = None) -> list[str]:
    active_generator = generator or get_generator(provider_name=provider, model_name=model)
    try:
        method = getattr(active_generator, "generate_candidates", None)
        if method is None:
            raise GenerationError("Configured provider does not support candidate generation")
        return method(question, schema, dialect, count)
    finally:
        _close_if_owned(active_generator, generator is None)


def repair_sql(question: str, schema: str, dialect: str, model: str | None = None, provider: str | None = None, error_summary: str = "", generator: GenerationProvider | None = None) -> str:
    active_generator = generator or get_generator(provider_name=provider, model_name=model)
    try:
        method = getattr(active_generator, "repair_sql", None)
        if method is None:
            raise GenerationError("Configured provider does not support SQL repair")
        return method(question, schema, dialect, error_summary)
    finally:
        _close_if_owned(active_generator, generator is None)


__all__ = [
    "GenerationError",
    "GenerationProvider",
    "ProviderConfigurationError",
    "TransientGenerationError",
    "generate_sql",
    "generate_candidates",
    "repair_sql",
    "get_generator",
]
