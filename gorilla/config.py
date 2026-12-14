"""Settings, provider presets, app paths."""
from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path

APP_NAME = "Gorilla"
APP_DIR = Path(os.environ.get("APPDATA", Path.home())) / APP_NAME
APP_DIR.mkdir(parents=True, exist_ok=True)
SETTINGS_PATH = APP_DIR / "settings.json"
DB_PATH = APP_DIR / "gorilla.db"

CEFR_LEVELS = ["A1", "A2", "B1", "B2", "C1", "C2"]

# kind: "anthropic" uses the Anthropic SDK, everything else is OpenAI-compatible.
# models: (id, tag, note, $ per 1M input, $ per 1M output) — recommended first. Prices as of Dec 2026.
# extra: provider-specific kwargs for chat.completions.create (dropped automatically if the model rejects them).
# Providers are listed in order of recommendation for this task (cheap structured extraction + translation).
PROVIDERS: dict[str, dict] = {
    "OpenAI": {
        "kind": "openai",
        "base_url": "https://api.openai.com/v1",
        "site": "https://platform.openai.com/api-keys",
        "models": [
            ("gpt-6-luna", "★ дешёвая", "быстрая, качество отличное для этой задачи", 0.10, 0.50),
            ("gpt-6.1-terra", "★ качество", "точнее идиомы и пометки", 1.00, 5.00),
            ("gpt-5.4-nano", "", "предыдущее поколение", 0.20, 1.25),
            ("gpt-6.2-sol", "", "избыточно для словаря", 2.00, 10.00),
        ],
        "max_tokens": None,
        "extra": {"reasoning_effort": "low"},
    },
    "DeepSeek": {
        "kind": "openai",
        "base_url": "https://api.deepseek.com",
        "site": "https://platform.deepseek.com/api_keys",
        "models": [
            ("deepseek-flash", "★ дешёвая", "ночью (UTC) ещё вдвое дешевле", 0.30, 1.20),
            ("deepseek-v4-pro", "★ качество", "", 1.32, 3.96),
        ],
        "max_tokens": 16384,
        "extra": {"extra_body": {"thinking": {"type": "disabled"}}},
    },
    "Gemini": {
        "kind": "openai",
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai/",
        "site": "https://aistudio.google.com/apikey",
        "models": [
            ("gemini-3.1-flash-lite", "★ дешёвая", "", 0.25, 1.50),
            ("gemini-3.8-flash", "★ качество", "", 0.75, 3.75),
            ("gemini-2.5-flash-lite", "", "самая дешёвая, но устаревшая", 0.10, 0.40),
        ],
        "max_tokens": None,
        "extra": {"reasoning_effort": "low"},
    },
    "Anthropic": {
        "kind": "anthropic",
        "base_url": "",
        "site": "https://console.anthropic.com/settings/keys",
        "models": [
            ("claude-haiku-5-5", "★ дешёвая", "", 0.10, 0.50),
            ("claude-sonnet-5-5", "★ качество", "отличные переводы и пометки", 2.00, 10.00),
            ("claude-opus-5-5", "", "максимум качества", 4.00, 20.00),
        ],
        "max_tokens": 32000,
    },
    "OpenRouter": {
        "kind": "openai",
        "base_url": "https://openrouter.ai/api/v1",
        "site": "https://openrouter.ai/keys",
        "models": [
            ("deepseek/deepseek-v4.1-flash", "★ дешёвая", "один ключ — сотни моделей", 0.05, 0.48),
            ("qwen/qwen3.7-flash", "", "очень дёшево", 0.03, 0.13),
            ("openai/gpt-6-luna", "", "", 0.10, 0.50),
            ("google/gemini-3.1-flash-lite", "", "", 0.25, 1.50),
        ],
        "max_tokens": 16384,
    },
    "Qwen (Alibaba)": {
        "kind": "openai",
        "base_url": "https://dashscope-intl.aliyuncs.com/compatible-mode/v1",
        "site": "https://modelstudio.console.alibabacloud.com/",
        "models": [
            ("qwen3.8-flash", "★ дешёвая", "", 0.15, 0.47),
            ("qwen3.7-plus", "", "", 0.32, 1.28),
        ],
        "max_tokens": 16384,
        "extra": {"extra_body": {"enable_thinking": False}},
    },
    "Kimi (Moonshot)": {
        "kind": "openai",
        "base_url": "https://api.moonshot.ai/v1",
        "site": "https://platform.kimi.ai/",
        "models": [
            ("kimi-k3", "", "всегда «думает» — дорого для этой задачи", 1.50, 7.50),
        ],
        "max_tokens": 32768,
        "extra": {"reasoning_effort": "low"},
    },
    "Ollama (локально)": {
        "kind": "openai",
        "base_url": "http://localhost:11434/v1",
        "site": "https://ollama.com/download",
        "models": [
            ("gemma4:12b", "★ рекомендую", "нужно ~8 ГБ видеопамяти", 0, 0),
            ("gemma4:e4b", "", "для слабых машин", 0, 0),
        ],
        "max_tokens": None,
    },
    "Свой (OpenAI-совместимый)": {
        "kind": "openai",
        "base_url": "",
        "site": "",
        "models": [],
        "max_tokens": None,
    },
}

# rough token budget of one feature film (input incl. prompts / output) — for cost hints in the UI
FILM_TOKENS_IN, FILM_TOKENS_OUT = 20_000, 45_000


def model_label(m: tuple) -> str:
    """'gpt-6-luna   ★ дешёвая · $0.10/$0.50 · фильм ≈ $0.02' — the id is always the first word."""
    mid, tag, note, pin, pout = m
    parts = [tag] if tag else []
    if pin or pout:
        film = (FILM_TOKENS_IN * pin + FILM_TOKENS_OUT * pout) / 1e6
        parts.append(f"${pin:.2f}/${pout:.2f} за 1M · фильм ≈ ${film:.2f}")
    else:
        parts.append("бесплатно, на своём ПК")
    if note:
        parts.append(note)
    return f"{mid}   " + " · ".join(parts)


@dataclass
class Settings:
    provider: str = "OpenAI"
    # per-provider values, so switching providers doesn't lose keys
    api_keys: dict[str, str] = field(default_factory=dict)
    models: dict[str, str] = field(default_factory=dict)
    base_urls: dict[str, str] = field(default_factory=dict)
    native_language: str = "Russian"
    source_language: str = "auto"  # film language: auto | en | fr | de | es | it | pt
    min_level: str = "B1"
    chunk_chars: int = 6000
    parallel: int = 4
    hide_known: bool = True
    detail_width: int = 370  # right panel in the word list, px (user-resizable)
    theme: str = "system"  # system | light | dark
    check_updates: bool = True  # look for a new GitHub release at start (at most every 12 h)
    skip_version: str = ""  # "skip this version" in the update dialog
    last_update_check: float = 0.0

    # convenience accessors for the active provider
    @property
    def preset(self) -> dict:
        return PROVIDERS.get(self.provider, PROVIDERS["Свой (OpenAI-совместимый)"])

    @property
    def api_key(self) -> str:
        return self.api_keys.get(self.provider, "")

    @property
    def model(self) -> str:
        models = self.preset["models"]
        return self.models.get(self.provider) or (models[0][0] if models else "")

    @property
    def base_url(self) -> str:
        return self.base_urls.get(self.provider) or self.preset["base_url"]

    def save(self) -> None:
        SETTINGS_PATH.write_text(json.dumps(asdict(self), ensure_ascii=False, indent=2), "utf-8")

    @classmethod
    def load(cls) -> "Settings":
        try:
            data = json.loads(SETTINGS_PATH.read_text("utf-8"))
            known = {f for f in cls.__dataclass_fields__}
            return cls(**{k: v for k, v in data.items() if k in known})
        except Exception:
            return cls()
