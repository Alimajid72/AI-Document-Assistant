import random
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "samples")]

import make_samples  # noqa: E402


@pytest.fixture(scope="session")
def invoice():
    """One German invoice with its correct answers."""
    return make_samples.make_invoice(random.Random(5), 77, 0, True)


@pytest.fixture(scope="session")
def picture(invoice):
    return make_samples.as_picture(invoice[0], 200)


class FakeAi:
    """Stands in for the real AI, so the tests need no key and no internet."""

    def __init__(self, answer):
        self.answer, self.calls = answer, []

    def ask(self, instructions, prompt, schema, pictures=()):
        self.calls.append((instructions, prompt, list(pictures)))
        if isinstance(self.answer, Exception):
            raise self.answer
        return schema.model_validate(self.answer)


@pytest.fixture
def fake_ai():
    return FakeAi


@pytest.fixture(autouse=True)
def no_real_settings(tmp_path_factory, monkeypatch):
    """Tests never read the key or the contact of the owner."""
    from docassistant import settings
    monkeypatch.setattr(settings, "ENV_FILE", tmp_path_factory.mktemp("settings") / ".env")
    for name in ("GEMINI_API_KEY", "WIKIPEDIA_CONTACT"):
        monkeypatch.delenv(name, raising=False)
