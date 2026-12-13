"""Settings read from environment variables (see .env.example)."""

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path


class ConfigError(ValueError):
    """Raised when a setting is invalid."""


@dataclass(frozen=True)
class Settings:
    ollama_base_url: str = "http://localhost:11434"
    embeddings_model: str = "nomic-embed-text"
    llm_model: str = "granite4.1:3b"
    llm_num_ctx: int = 8192
    llm_max_tokens: int = 700
    qdrant_path: Path = Path("data/qdrant")
    qdrant_collection: str = "eu_legislation"
    sparse_cache_dir: Path = Path("data/models")
    retriever_k: int = 6
    # Candidates taken from each of the dense and sparse searches before fusion.
    retriever_candidates: int = 30
    # Below this similarity with the closest passage, a question is off topic. Measured with
    # nomic-embed-text: at least 0.65 on 41 relevant questions, at most 0.61 on unrelated ones.
    min_similarity: float = 0.62
    # Local use only: the API has no authentication.
    api_host: str = "127.0.0.1"
    api_port: int = 8000

    def __post_init__(self) -> None:
        if not 0 < self.retriever_k <= self.retriever_candidates:
            raise ConfigError("RETRIEVER_K must be between 1 and RETRIEVER_CANDIDATES")


def load_settings(env: Mapping[str, str] = os.environ) -> Settings:
    """Build Settings, taking each field from the upper-case variable of the same name."""
    values: dict[str, object] = {}
    for name, default in vars(Settings()).items():
        raw = env.get(name.upper(), "").strip()
        if not raw:
            continue
        try:
            values[name] = type(default)(raw) if not isinstance(default, Path) else Path(raw)
        except ValueError as error:
            raise ConfigError(f"{name.upper()}: invalid value {raw!r}") from error
    return Settings(**values)
