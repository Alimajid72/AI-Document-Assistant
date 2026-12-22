import pytest

from docassistant import ai, settings
from docassistant.chat import ChatAnswer


def test_no_key_means_no_ai(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "ENV_FILE", tmp_path / ".env")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    assert ai.connect() is None
    (tmp_path / ".env").write_text("GEMINI_API_KEY=abc\n")
    assert ai.connect() is not None


def test_no_internet_gives_a_clear_message(monkeypatch):
    monkeypatch.setenv("GOOGLE_GEMINI_BASE_URL", "http://127.0.0.1:9")
    monkeypatch.setattr(ai.time, "sleep", lambda _: None)
    with pytest.raises(ai.AiError, match="internet"):
        ai.Gemini("abc", ["some-model"]).ask("x", "Hello", ChatAnswer)
