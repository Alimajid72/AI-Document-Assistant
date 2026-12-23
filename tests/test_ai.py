import threading
import time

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


def _models(gemini, behaviour):
    """behaviour: model -> list of (seconds, answer or error), one for each call"""
    from types import SimpleNamespace
    asked = []

    def answer(model, **_):
        asked.append(model)
        seconds, result = behaviour[model].pop(0)
        threading.Event().wait(seconds)
        if isinstance(result, Exception):
            raise result
        return SimpleNamespace(text=f'{{"found": true, "answer": "{result}"}}')
    gemini._client = SimpleNamespace(models=SimpleNamespace(generate_content=answer))
    return asked


def test_a_busy_or_slow_model_is_not_waited_for(monkeypatch):
    from google.genai import errors
    monkeypatch.setattr(ai, "PATIENCE_QUESTION", 0.2)
    busy = errors.ServerError(503, {"error": {"message": "high demand"}})
    for behaviour, wanted, calls in (
        ({"one": [(0, busy)], "two": [(0, "B")]}, "B", ["one", "two"]),  # busy: the other one at once
        ({"one": [(1.5, "A")], "two": [(0, "B")]}, "B", ["one", "two"]),  # slow: both, the first answer counts
        ({"one": [(0.4, "A")], "two": [(1.5, "B")]}, "A", ["one", "two"]),
        ({"one": [(0, "A")], "two": []}, "A", ["one"]),
        ({"one": [(0, busy), (0, "A")], "two": [(0, busy)]}, "A", ["one", "two", "one"]),
        ({"one": [(2, "A"), (0, "C")], "two": [(2, "B")]}, "C", ["one", "two", "one"]),  # both hang: a third request
    ):
        gemini = ai.Gemini("x" * 20, ["one", "two"])
        asked, started = _models(gemini, behaviour), time.monotonic()
        assert gemini.ask("", "", ChatAnswer).answer == wanted and asked == calls and time.monotonic() - started < 1.4
    gemini = ai.Gemini("x" * 20, ["one", "two"])
    asked = _models(gemini, {"one": [(0, busy)] * 2, "two": [(0, busy)]})
    with pytest.raises(ai.AiError, match="busy"):
        gemini.ask("", "", ChatAnswer)
    assert len(asked) == 3
