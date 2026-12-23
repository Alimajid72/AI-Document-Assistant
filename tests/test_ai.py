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


def test_a_recording_without_clear_words_ends_at_once():
    from types import SimpleNamespace

    from docassistant import ai, speech
    gemini, calls = ai.Gemini("x" * 20, ["one", "two"]), []

    def endless(**request):
        calls.append(request["config"].max_output_tokens)
        return SimpleNamespace(text='{"speech": true, "text": "No, no, no,')
    gemini._client = SimpleNamespace(models=SimpleNamespace(generate_content=endless))
    with pytest.raises(ai.AiError, match="could not be understood"):
        gemini.ask("", "", speech.Heard, [b"sound"])
    assert calls == [2000]


def test_a_used_up_model_rests(monkeypatch):
    from types import SimpleNamespace

    from google.genai import errors
    gemini, asked = ai.Gemini("x" * 20, ["one", "two"]), []

    def answer(model, **_):
        asked.append(model)
        if model == "one" or len(asked) > 3:
            raise errors.ClientError(429, {"error": {"message": "limit", "details": [{"retryDelay": "20939s"}]}})
        return SimpleNamespace(text='{"found": true, "answer": "Yes"}')
    gemini._client = SimpleNamespace(models=SimpleNamespace(generate_content=answer))
    assert [gemini.ask("", "", ChatAnswer).answer for _ in range(2)] == ["Yes", "Yes"] and asked == ["one", "two", "two"]
    for _ in range(2):
        with pytest.raises(ai.AiError, match="about 6 hours"):
            gemini.ask("", "", ChatAnswer)
    assert len(asked) == 4
