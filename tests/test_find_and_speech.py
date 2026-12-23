import io
import wave

import numpy as np
import pytest

from docassistant import finder, reading, speech
from docassistant.ai import AiError


def sound(seconds=1.0, voice=True, noise=0.0):
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(16000)
        t = np.arange(int(16000 * seconds)) / 16000
        wave_ = 0.2 * np.sin(1400 * t) * (np.sin(12 * t) > 0) * voice + np.random.default_rng(1).normal(0, 1, len(t)) * noise
        w.writeframes((wave_ * 32767).astype("<i2").tobytes())
    return out.getvalue()


@pytest.fixture
def documents():
    return [reading.read("a.txt", "The Break\nClause ends the different rental. Rent is 1,150.00. RENT again.".encode()),
            reading.read("b.txt", "کرایہ نامہ: کرایہ ہر مہینے\nNotice of six months".encode())]


@pytest.mark.parametrize("request_, expected", [
    ("break clause", [("a.txt", 1)]), ("rent", [("a.txt", 2 + 1)]), ("150.00", []), ("1,150.00", [("a.txt", 1)]), ("1,150", []), ("كرايہ", [("b.txt", 2)]), ("zebra", []), ("?", []),
])
def test_words(documents, request_, expected):
    assert [(p.document, p.count) for p in finder.words(request_, documents)] == expected


def test_ai_adds_subjects_but_only_proven_ones(documents, fake_ai):
    ai = fake_ai({"spots": [{"document": "b.txt", "page": 9, "text": "Notice of six months", "why": "Notice period"},
                            {"document": "a.txt", "page": 1, "text": "The rent is free", "why": "Invented"}]})
    found = finder.find("cancel", documents, ai)
    assert [(p.document, p.page, p.why) for p in found.places] == [("b.txt", 1, "Notice period")] and found.without == ["a.txt"]


def test_search_goes_on_without_ai(documents, fake_ai):
    found = finder.find("break clause", documents, fake_ai(AiError("Busy.")))
    assert len(found.places) == 1 and "Busy" in found.warning
    assert finder.find("clause that ends", documents).places[0].document == "a.txt"
    assert not finder.find("zebra", documents).places


def test_speech(fake_ai):
    ai = fake_ai({"speech": True, "text": " کرایہ  کتنا ہے؟ "})
    assert speech.write_down(sound(), ai) == "کرایہ کتنا ہے؟" and isinstance(ai.calls[0][2][0], bytes)
    assert speech.write_down(sound(), fake_ai({"speech": False, "text": "Thank you."})) == ""
    for wrong in (b"no sound", sound(0.1), sound(70)):
        with pytest.raises(ValueError):
            speech.write_down(wrong, ai)


@pytest.mark.parametrize("noise", [0, 0.001, 0.05])
def test_silence_and_noise_never_reach_the_ai(fake_ai, noise):
    ai = fake_ai({"speech": True, "text": "I am going to the store."})
    assert speech.write_down(sound(3, voice=False, noise=noise), ai) == "" and not ai.calls
