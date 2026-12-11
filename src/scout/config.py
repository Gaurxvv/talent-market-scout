"""Configuration, constants, and LLM factory for Talent Market Scout."""

from __future__ import annotations

import os
from dataclasses import dataclass
from dotenv import load_dotenv

# Graph routing and batching constants
MIN_POSTINGS = 15
MAX_RETRIES = 2
MAX_CLARIFY_ROUNDS = 2
BATCH_SIZE = 50
LARGE_RESULT_THRESHOLD = 200

# Supported Adzuna country codes (subset of major markets + common codes)
SUPPORTED_ADZUNA_COUNTRIES = {
    "at", "au", "be", "br", "ca", "ch", "de", "es", "fr", "gb",
    "in", "it", "mx", "nl", "nz", "pl", "sg", "us", "za",
}

PROVIDER_ENV_KEYS = {
    "anthropic": "ANTHROPIC_API_KEY",
    "openai": "OPENAI_API_KEY",
    "google": "GOOGLE_API_KEY",
}


class ConfigError(RuntimeError):
    """Raised when required environment configuration is missing or invalid."""


@dataclass(frozen=True)
class Settings:
    """Validated runtime settings loaded from environment variables."""

    llm_provider: str
    llm_model: str
    fallback_llm_model: str | None
    llm_api_key: str
    adzuna_app_id: str
    adzuna_app_key: str


def load_settings() -> Settings:
    """Load and validate required environment variables from .env / environment.

    Raises ConfigError with a concise one-line message on missing keys.
    """
    load_dotenv(override=False)

    provider = os.getenv("LLM_PROVIDER", "anthropic").strip().lower()
    if provider not in PROVIDER_ENV_KEYS:
        supported = ", ".join(sorted(PROVIDER_ENV_KEYS))
        raise ConfigError(
            f"Unsupported LLM_PROVIDER '{provider}'. Choose one of: {supported}."
        )

    model = os.getenv("LLM_MODEL", "claude-sonnet-4-5").strip()
    fallback_model = os.getenv("FALLBACK_LLM_MODEL", "").strip() or None

    provider_key_name = PROVIDER_ENV_KEYS[provider]
    missing: list[str] = []

    llm_api_key = os.getenv(provider_key_name, "").strip()
    if not llm_api_key:
        missing.append(provider_key_name)

    adzuna_app_id = os.getenv("ADZUNA_APP_ID", "").strip()
    if not adzuna_app_id:
        missing.append("ADZUNA_APP_ID")

    adzuna_app_key = os.getenv("ADZUNA_APP_KEY", "").strip()
    if not adzuna_app_key:
        missing.append("ADZUNA_APP_KEY")

    if missing:
        raise ConfigError(
            f"Missing required environment variable(s) in .env: {', '.join(missing)}. "
            "Copy .env.example to .env and fill in your API keys."
        )

    return Settings(
        llm_provider=provider,
        llm_model=model,
        fallback_llm_model=fallback_model,
        llm_api_key=llm_api_key,
        adzuna_app_id=adzuna_app_id,
        adzuna_app_key=adzuna_app_key,
    )


def get_llm(settings: Settings | None = None, model_override: str | None = None):
    """Instantiate a LangChain chat model for the configured provider."""
    cfg = settings or load_settings()
    model_name = model_override or cfg.llm_model

    if cfg.llm_provider == "anthropic":
        from langchain_anthropic import ChatAnthropic

        return ChatAnthropic(model=model_name, api_key=cfg.llm_api_key, temperature=0)

    if cfg.llm_provider == "openai":
        from langchain_openai import ChatOpenAI

        return ChatOpenAI(model=model_name, api_key=cfg.llm_api_key, temperature=0)

    if cfg.llm_provider == "google":
        from langchain_google_genai import ChatGoogleGenerativeAI

        return ChatGoogleGenerativeAI(
            model=model_name, google_api_key=cfg.llm_api_key, temperature=0
        )

    raise ConfigError(f"Unsupported LLM_PROVIDER '{cfg.llm_provider}'.")
