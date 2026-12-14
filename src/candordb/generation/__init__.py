from candordb.generation.base import GenerationError, GenerationProvider, ProviderConfigurationError
from candordb.generation.factory import get_generator


def generate_sql(
    question: str,
    schema: str,
    dialect: str,
    model: str | None = None,
    provider: str | None = None,
) -> str:
    generator = get_generator(provider_name=provider, model_name=model)
    return generator.generate_sql(question, schema, dialect)


def generate_candidates(question: str, schema: str, dialect: str, count: int = 5, model: str | None = None, provider: str | None = None) -> list[str]:
    generator = get_generator(provider_name=provider, model_name=model)
    method = getattr(generator, "generate_candidates", None)
    if method is None:
        raise GenerationError("Configured provider does not support candidate generation")
    return method(question, schema, dialect, count)


def repair_sql(question: str, schema: str, dialect: str, model: str | None = None, provider: str | None = None) -> str:
    generator = get_generator(provider_name=provider, model_name=model)
    method = getattr(generator, "repair_sql", None)
    if method is None:
        raise GenerationError("Configured provider does not support SQL repair")
    return method(question, schema, dialect)


__all__ = [
    "GenerationError",
    "GenerationProvider",
    "ProviderConfigurationError",
    "generate_sql",
    "generate_candidates",
    "repair_sql",
    "get_generator",
]
