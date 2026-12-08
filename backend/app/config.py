from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


_BACKEND_ROOT = Path(__file__).resolve().parents[1]
_REPO_ROOT = _BACKEND_ROOT.parent
# Monorepo checkout has docker-compose.yml at repo root; the Docker image uses /app only.
ROOT = _REPO_ROOT if (_REPO_ROOT / "docker-compose.yml").exists() else _BACKEND_ROOT


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(ROOT / ".env", _BACKEND_ROOT / ".env", Path(".env")),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    aws_access_key_id: str | None = None
    aws_secret_access_key: str | None = None
    aws_session_token: str | None = None
    aws_region: str = "us-east-1"

    # Nova 2.5 Sonic — override via NOVA_SONIC_MODEL_ID if your account differs
    nova_sonic_model_id: str = "amazon.nova-2-5-sonic"
    nova_voice_id: str = "matthew"

    # Text chat POC (Bedrock Converse) — Nova Lite is fast/cheap for RAG demos
    chat_model_id: str = "amazon.nova-lite-v1:0"

    embedding_model_id: str = "amazon.titan-embed-text-v2:0"
    embedding_dimensions: int = 1024

    qdrant_url: str = "http://localhost:6333"
    qdrant_collection: str = "wiley_kb"
    redis_url: str = "redis://localhost:6379/0"
    database_url: str = "postgresql+asyncpg://wiley:wiley@localhost:5432/wiley_voice_desk"

    redis_embedding_ttl: int = 3600
    redis_search_ttl: int = 600

    backend_host: str = "0.0.0.0"
    backend_port: int = 8000
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    kb_top_k: int = 3
    # Cosine similarity floor for KB hits; below it the agent is told no approved
    # guidance matched. Calibrate with scripts/eval_retrieval.py.
    kb_min_score: float = 0.25
    # Upper bound on KB notes (chars) returned to the LLM per kb_search call.
    kb_context_max_chars: int = 1500
    kb_dir: Path = ROOT / "data" / "kb"

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    def has_aws_credentials(self) -> bool:
        return bool(self.aws_access_key_id and self.aws_secret_access_key)


@lru_cache
def get_settings() -> Settings:
    return Settings()
