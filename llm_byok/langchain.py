"""Optional LangChain chat model factory for django-llm-byok[langchain]."""
import logging
import os

logger = logging.getLogger(__name__)


from typing import Any


def get_llm(version, api_key: str, **kwargs: Any) -> Any:
    """Return a LangChain ``BaseChatModel`` for *version* and plaintext *api_key*."""
    provider_name = version.llm_model.provider.name.lower()

    if "google" in provider_name:
        from langchain_google_genai import ChatGoogleGenerativeAI

        if "GOOGLE_API_KEY" not in os.environ:
            os.environ["GOOGLE_API_KEY"] = api_key
        return ChatGoogleGenerativeAI(model=version.identifier, google_api_key=api_key, **kwargs)

    if "open ai" in provider_name or "openai" in provider_name:
        from langchain_openai import ChatOpenAI

        kwargs.setdefault("stream_usage", True)
        return ChatOpenAI(model=version.identifier, openai_api_key=api_key, **kwargs)

    if "mistral" in provider_name:
        from langchain_mistralai import ChatMistralAI

        return ChatMistralAI(model=version.identifier, mistral_api_key=api_key, **kwargs)

    if "anthropic" in provider_name:
        from langchain_anthropic import ChatAnthropic

        return ChatAnthropic(model=version.identifier, anthropic_api_key=api_key, **kwargs)

    raise ValueError(f"Provider {version.llm_model.provider.name!r} is not supported.")
