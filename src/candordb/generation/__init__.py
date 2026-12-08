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


__all__ = [
    "GenerationError",
    "GenerationProvider",
    "ProviderConfigurationError",
    "generate_sql",
    "get_generator",
]
