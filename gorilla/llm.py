"""Thin multi-provider LLM layer: Anthropic SDK for Claude, OpenAI SDK for everything OpenAI-compatible
(OpenAI, DeepSeek, Kimi, Gemini, OpenRouter, Ollama, ...)."""
from __future__ import annotations

import re

from .config import Settings

# NB: the anthropic/openai SDKs are imported lazily — importing them takes 3–15 s and would block app start.


class LLMError(Exception):
    pass


class FatalLLMError(LLMError):
    """Retrying other fragments is pointless (bad key, unknown model, wrong URL)."""


# Claude models that accept output_config.effort / server-side refusal fallbacks
_EFFORT_MODELS = re.compile(r"^claude-(opus|sonnet|haiku|fable|mythos)-5")
_FALLBACK_MODELS = re.compile(r"^claude-(opus-5-5|opus-5$|sonnet-5-5|fable-5-[12]|mythos-5-[12])")


def complete(settings: Settings, system: str, user: str) -> str:
    """Send one system+user prompt, return the raw text answer."""
    if not settings.api_key and "localhost" not in settings.base_url:
        raise FatalLLMError(f"Не задан API-ключ для «{settings.provider}». Открой Настройки.")
    if settings.preset["kind"] == "anthropic":
        return _anthropic(settings, system, user)
    return _openai_compat(settings, system, user)


def preload() -> None:
    """Import the heavy SDKs in a background thread right after the window shows."""
    import anthropic
    import openai

    del anthropic, openai


def _anthropic(s: Settings, system: str, user: str) -> str:
    import anthropic

    client = anthropic.Anthropic(api_key=s.api_key, max_retries=3, timeout=900)
    model = s.model
    kwargs: dict = dict(
        model=model,
        max_tokens=s.preset.get("max_tokens") or 32000,
        system=system,
        messages=[{"role": "user", "content": user}],
    )
    if _EFFORT_MODELS.match(model):
        kwargs["output_config"] = {"effort": "low"}  # plain extraction — no need for deep thinking
    if _FALLBACK_MODELS.match(model):
        kwargs["betas"] = ["server-side-fallback-2026-07-01"]
        kwargs["fallbacks"] = "default"
    try:
        stream_fn = client.beta.messages.stream if "betas" in kwargs else client.messages.stream
        with stream_fn(**kwargs) as stream:
            msg = stream.get_final_message()
    except anthropic.AuthenticationError as e:
        raise FatalLLMError("Anthropic: неверный API-ключ.") from e
    except anthropic.NotFoundError as e:
        raise FatalLLMError(f"Anthropic: модель «{model}» не найдена.") from e
    except anthropic.RateLimitError as e:
        raise LLMError("Anthropic: превышен лимит запросов, уменьши параллельность в настройках.") from e
    except anthropic.APIStatusError as e:
        raise LLMError(f"Anthropic API {e.status_code}: {e.message}") from e
    except anthropic.APIConnectionError as e:
        raise FatalLLMError(f"Anthropic: нет соединения ({e}).") from e
    if msg.stop_reason == "refusal":
        raise LLMError("Модель отказалась обрабатывать этот фрагмент.")
    return "".join(b.text for b in msg.content if b.type == "text")


def _openai_compat(s: Settings, system: str, user: str) -> str:
    import openai

    client = openai.OpenAI(api_key=s.api_key or "none", base_url=s.base_url or None, max_retries=3, timeout=900)
    kwargs: dict = dict(
        model=s.model,
        messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
    )
    if s.preset.get("max_tokens"):
        kwargs["max_tokens"] = s.preset["max_tokens"]
    extra = s.preset.get("extra") or {}
    try:
        try:
            r = client.chat.completions.create(response_format={"type": "json_object"}, **extra, **kwargs)
        except openai.BadRequestError:
            # some models/providers don't support JSON mode or the extra params — the prompt asks for JSON anyway
            r = client.chat.completions.create(**kwargs)
    except openai.AuthenticationError as e:
        raise FatalLLMError(f"{s.provider}: неверный API-ключ.") from e
    except openai.NotFoundError as e:
        raise FatalLLMError(f"{s.provider}: модель «{s.model}» не найдена (или неверный base URL).") from e
    except openai.RateLimitError as e:
        raise LLMError(f"{s.provider}: лимит запросов / нет денег на балансе. Уменьши параллельность.") from e
    except openai.APIStatusError as e:
        raise LLMError(f"{s.provider} API {e.status_code}: {e.message}") from e
    except openai.APIConnectionError as e:
        raise FatalLLMError(f"{s.provider}: нет соединения с {s.base_url}.") from e
    if not r.choices:
        raise LLMError(f"{s.provider}: пустой ответ.")
    return r.choices[0].message.content or ""


def ping(settings: Settings) -> str:
    """Quick connectivity check for the Settings dialog."""
    txt = complete(settings, "Reply with a JSON object only.", 'Return {"ok": true}')
    return txt.strip()[:200]
