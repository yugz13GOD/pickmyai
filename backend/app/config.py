"""Runtime settings, read from environment variables (12-factor)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field


def _bool(name: str, default: bool) -> bool:
    v = os.getenv(name)
    return default if v is None else v.strip().lower() in {"1", "true", "yes", "on"}


@dataclass
class Settings:
    database_url: str = field(default_factory=lambda: os.getenv("DATABASE_URL", "sqlite:///./pickmyai.db"))
    admin_token: str = field(default_factory=lambda: os.getenv("ADMIN_TOKEN", "dev-admin-token"))
    # LLM: the agents use Claude when credentials exist, and fall back to deterministic
    # heuristics otherwise, so the whole pipeline also runs offline and in CI.
    llm_enabled: bool = field(default_factory=lambda: _bool("LLM_ENABLED", True))
    llm_model: str = field(default_factory=lambda: os.getenv("LLM_MODEL", "claude-opus-5-5"))
    llm_effort: str = field(default_factory=lambda: os.getenv("LLM_EFFORT", "medium"))
    fetch_timeout: float = field(default_factory=lambda: float(os.getenv("FETCH_TIMEOUT", "20")))
    user_agent: str = field(default_factory=lambda: os.getenv(
        "FETCH_USER_AGENT", "PickMyAI-ResearchBot/0.2 (+https://github.com/pickmyai)"))
    scheduler_enabled: bool = field(default_factory=lambda: _bool("SCHEDULER_ENABLED", False))
    scheduler_tick_seconds: int = field(default_factory=lambda: int(os.getenv("SCHEDULER_TICK_SECONDS", "300")))
    auto_apply_confidence: float = field(default_factory=lambda: float(os.getenv("AUTO_APPLY_CONFIDENCE", "0.75")))
    review_confidence: float = field(default_factory=lambda: float(os.getenv("REVIEW_CONFIDENCE", "0.5")))
    notify_webhook_url: str | None = field(default_factory=lambda: os.getenv("NOTIFY_WEBHOOK_URL") or None)
    seed_on_startup: bool = field(default_factory=lambda: _bool("SEED_ON_STARTUP", True))


settings = Settings()


def reload_settings() -> Settings:
    global settings
    settings = Settings()
    return settings
