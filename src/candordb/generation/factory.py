import os

from candordb.generation.base import GenerationProvider, ProviderConfigurationError
from candordb.generation.providers.gemini import GeminiProvider


def get_generator(
    provider_name: str | None = None,
    model_name: str | None = None,
) -> GenerationProvider:
    selected_provider = provider_name if provider_name is not None else os.getenv("AI_PROVIDER", "gemini")
    selected_provider = selected_provider.strip().casefold()

    if selected_provider == "gemini":
        return GeminiProvider(model_name=model_name)

    raise ProviderConfigurationError(f"Unsupported AI_PROVIDER: {selected_provider or '<empty>'}")
