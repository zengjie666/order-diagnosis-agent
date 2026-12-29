"""Model clients for DeepSeek and OpenAI compatible providers."""
from __future__ import annotations

from functools import lru_cache

from app.core.config import settings


def llm_available() -> bool:
    if settings.llm_provider == "openai_compatible":
        return bool(settings.openai_compatible_base_url and settings.openai_compatible_api_key
                    and settings.openai_compatible_model)
    return settings.llm_provider == "deepseek" and bool(settings.deepseek_api_key)


@lru_cache(maxsize=4)
def get_llm(temperature: float = 0.0):
    if not llm_available():
        raise RuntimeError("当前模型服务配置不完整")
    if settings.llm_provider == "openai_compatible":
        from langchain_openai import ChatOpenAI

        return ChatOpenAI(
            model=settings.openai_compatible_model,
            base_url=settings.openai_compatible_base_url,
            api_key=settings.openai_compatible_api_key,
            temperature=temperature,
            timeout=settings.llm_timeout_s,
            max_retries=0,
            use_responses_api=settings.openai_compatible_api_mode == "responses",
        )

    from langchain_deepseek import ChatDeepSeek

    return ChatDeepSeek(
        model=settings.deepseek_model,
        temperature=temperature,
        api_key=settings.deepseek_api_key,
        timeout=settings.llm_timeout_s,
        max_retries=0,
    )
