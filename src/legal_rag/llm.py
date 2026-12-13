"""Local chat model that returns validated JSON."""

import logging
from typing import Protocol

from langchain_ollama import ChatOllama
from pydantic import BaseModel, ValidationError

from legal_rag.config import Settings

logger = logging.getLogger(__name__)


class JsonModel(Protocol):
    """Anything that answers a prompt with text following a JSON schema."""

    def generate(self, prompt: str, schema: dict) -> str: ...


class TextModel(Protocol):
    """Anything that answers a prompt with free text."""

    def write(self, prompt: str) -> str: ...


class OllamaJsonModel:
    """Chat model served by Ollama; a schema, if given, constrains the generated tokens."""

    def __init__(self, settings: Settings) -> None:
        self._chat = ChatOllama(
            model=settings.llm_model,
            base_url=settings.ollama_base_url,
            num_ctx=settings.llm_num_ctx,
            num_predict=settings.llm_max_tokens,
            temperature=0,
            seed=42,
        )

    def generate(self, prompt: str, schema: dict) -> str:
        return str(self._chat.invoke(prompt, format=schema).content)

    def write(self, prompt: str) -> str:
        return str(self._chat.invoke(prompt).content)


def ask[Output: BaseModel](model: JsonModel, prompt: str, output: type[Output]) -> Output | None:
    """Return the validated answer, or None when the model output is unusable."""
    raw = model.generate(prompt, output.model_json_schema())
    try:
        return output.model_validate_json(raw)
    except ValidationError:
        logger.warning("unusable %s output: %.200s", output.__name__, raw)
        return None
