"""Stable provider gateway shared by all AI-backed features."""

from core.executors.ai_providers import (
    BaseAIProvider,
    OpenAICompatibleProvider,
    ScreeningResult,
    get_provider,
)
from core.services.ai_models_config import DEFAULT_PROVIDER, get_model_config


def provider_is_configured(model_id: str) -> bool:
    """Return whether a model can be called with configured credentials."""
    config = get_model_config(model_id)
    return bool(config and config['api_key'])


__all__ = [
    'DEFAULT_PROVIDER',
    'BaseAIProvider', 'OpenAICompatibleProvider', 'ScreeningResult',
    'get_provider', 'provider_is_configured',
]
