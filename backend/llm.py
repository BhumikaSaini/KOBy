"""LLM factory — provider selected via LLM_PROVIDER env var.

Supported: groq, cerebras, openai, anthropic, ollama, gemini.
"""
from __future__ import annotations

from functools import lru_cache

from langchain_core.language_models.chat_models import BaseChatModel

from backend.config.settings import get_settings


@lru_cache(maxsize=2)
def get_llm(streaming: bool = False) -> BaseChatModel:
    """Return a cached LLM instance for the configured provider."""
    settings = get_settings()
    provider = settings.llm_provider.lower()

    if provider == "groq":
        from langchain_groq import ChatGroq
        return ChatGroq(
            model="llama-3.1-8b-instant",
            api_key=settings.llm_api_key,
            streaming=streaming,
            temperature=0,
        )
    elif provider == "cerebras":
        from langchain_openai import ChatOpenAI
        return ChatOpenAI(
            model="qwen-3-235b-a22b-instruct-2507",
            api_key=settings.llm_api_key,
            base_url="https://api.cerebras.ai/v1",
            streaming=streaming,
            temperature=0,
        )
    elif provider == "openai":
        from langchain_openai import ChatOpenAI
        return ChatOpenAI(
            model="gpt-4o-mini",
            api_key=settings.llm_api_key,
            streaming=streaming,
            temperature=0,
        )
    elif provider == "anthropic":
        from langchain_anthropic import ChatAnthropic
        return ChatAnthropic(
            model="claude-haiku-4-5-20251001",
            api_key=settings.llm_api_key,
            streaming=streaming,
            temperature=0,
        )
    elif provider == "ollama":
        from langchain_ollama import ChatOllama
        return ChatOllama(
            model="qwen2.5:3b",
            base_url="http://host.docker.internal:11434",
            streaming=streaming,
            temperature=0,
            num_ctx=4096,
        )
    elif provider == "gemini":
        import asyncio
        import logging
        from langchain_google_genai import ChatGoogleGenerativeAI

        class RetryingChatGoogleGenerativeAI(ChatGoogleGenerativeAI):
            def _is_rate_limit(self, e: Exception) -> bool:
                return "429" in str(e) or "quota" in str(e).lower() or "rate" in str(e).lower()

            async def _agenerate(self, *args, **kwargs):
                for attempt in range(15):
                    try:
                        return await super()._agenerate(*args, **kwargs)
                    except Exception as e:
                        if self._is_rate_limit(e):
                            wait = min(30 * (attempt + 1), 120)
                            logging.getLogger(__name__).warning(
                                f"Gemini 429 on _agenerate, waiting {wait}s (attempt {attempt+1}/15)"
                            )
                            await asyncio.sleep(wait)
                        else:
                            raise
                return await super()._agenerate(*args, **kwargs)

            async def _astream(self, *args, **kwargs):
                for attempt in range(15):
                    try:
                        async for chunk in super()._astream(*args, **kwargs):
                            yield chunk
                        return
                    except Exception as e:
                        if self._is_rate_limit(e):
                            wait = min(30 * (attempt + 1), 120)
                            logging.getLogger(__name__).warning(
                                f"Gemini 429 on _astream, waiting {wait}s (attempt {attempt+1}/15)"
                            )
                            await asyncio.sleep(wait)
                        else:
                            raise

        return RetryingChatGoogleGenerativeAI(
            model=model,
            google_api_key=settings.llm_api_key,
            streaming=streaming,
            temperature=0,
        )
    else:
        raise ValueError(
            f"Unknown LLM_PROVIDER: {provider!r}. "
            "Must be one of: groq, cerebras, openai, anthropic, ollama, gemini."
        )

@lru_cache(maxsize=8)
def get_llm_for_agent(agent_name: str, streaming: bool = False) -> BaseChatModel:
    """Spread quota by mapping agents to different Gemini model slots."""
    settings = get_settings()
    
    if settings.llm_provider.lower() != "gemini":
        return get_llm(streaming=streaming)
    
    from langchain_google_genai import ChatGoogleGenerativeAI

    # Map agents to different models (each has its own quota pool)
    model_map = {
        "cluster_inspector":      "gemini-2.5-flash-lite",
        "diagnosis_supervisor":   "gemini-2.5-flash-lite",
        "rag_agent":              "gemini-2.5-flash-lite",
        "web_search_agent":       "gemini-2.5-flash-lite",
        "patch_supervisor":       "gemini-2.5-flash-lite",
        "patch_executor":         "gemini-2.5-flash-lite",
        "patch_validator":        "gemini-2.5-flash-lite",
        "orchestrator":           "gemini-2.5-flash-lite",
    }
    
    model = model_map.get(agent_name, "gemini-2.5-flash-lite")
    
    return ChatGoogleGenerativeAI(
        model=model,
        google_api_key=settings.llm_api_key,
        streaming=streaming,
        temperature=0,
    )
