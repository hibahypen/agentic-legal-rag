from pathlib import Path

import pytest

from legal_rag.config import ConfigError, Settings, load_settings


def test_defaults_and_overrides():
    assert load_settings({}) == Settings()
    settings = load_settings({"RETRIEVER_K": "4", "QDRANT_PATH": "elsewhere", "OTHER": "x"})
    assert settings.retriever_k == 4
    assert settings.qdrant_path == Path("elsewhere")


@pytest.mark.parametrize("env", [{"RETRIEVER_K": "many"}, {"RETRIEVER_K": "0"}])
def test_invalid_values_are_reported(env):
    with pytest.raises(ConfigError, match="RETRIEVER_K"):
        load_settings(env)


def test_env_example_matches_defaults():
    lines = Path(".env.example").read_text("utf-8").splitlines()
    env = dict(line.split("=", 1) for line in lines if line and not line.startswith("#"))
    assert set(env) == {name.upper() for name in vars(Settings())}
    assert load_settings(env) == Settings()
