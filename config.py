import logging
import os
from dataclasses import dataclass


def _required_env(name: str) -> str:
    value = os.getenv(name)
    if not value:
        raise RuntimeError(f"Missing required environment variable: {name}")
    return value


@dataclass(frozen=True)
class Settings:
    telegram_bot_token: str
    authorized_telegram_user_id: int
    ollama_url: str
    ollama_model: str
    gmail_credentials_file: str
    gmail_token_file: str
    vault_index_file: str
    confirmation_timeout_seconds: int = 300
    llm_max_retries: int = 2
    log_level: str = "INFO"

    @classmethod
    def from_env(cls) -> "Settings":
        authorized_user_id = os.getenv("AUTHORIZED_USER_ID") or _required_env(
            "AUTHORIZED_TELEGRAM_USER_ID"
        )
        return cls(
            telegram_bot_token=_required_env("TELEGRAM_BOT_TOKEN"),
            authorized_telegram_user_id=int(authorized_user_id),
            ollama_url=os.getenv("OLLAMA_URL", "http://127.0.0.1:11434/api/generate"),
            ollama_model=os.getenv("OLLAMA_MODEL", "mistral"),
            gmail_credentials_file=os.getenv(
                "GMAIL_CREDENTIALS_FILE", "credentials.json"
            ),
            gmail_token_file=os.getenv("GMAIL_TOKEN_FILE", "token.json"),
            vault_index_file=os.getenv("VAULT_INDEX_FILE", "vault_index.json"),
            confirmation_timeout_seconds=int(
                os.getenv("CONFIRMATION_TIMEOUT_SECONDS", "300")
            ),
            llm_max_retries=int(os.getenv("LLM_MAX_RETRIES", "2")),
            log_level=os.getenv("LOG_LEVEL", "INFO"),
        )


def configure_logging(level: str) -> None:
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
