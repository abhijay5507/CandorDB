from typing import Protocol


class GenerationError(Exception):
    pass


class TransientGenerationError(GenerationError):
    pass


class ProviderConfigurationError(GenerationError):
    pass


class GenerationProvider(Protocol):
    def generate_sql(self, question: str, schema: str, dialect: str) -> str: ...
