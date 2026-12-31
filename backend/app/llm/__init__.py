"""Optional LLM interpretation layer with strict validation and fallback."""

from .client import LLMClient, get_llm_client

__all__ = ["LLMClient", "get_llm_client"]
