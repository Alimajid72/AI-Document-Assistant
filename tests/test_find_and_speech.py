import io
import wave

import numpy as np
import pytest

from docassistant import chat, finder, reading, speech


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
    ("break clause", [("a.txt", 1)]), ("rent", [("a.txt", 1)]), ("150.00", []), ("1,150.00", [("a.txt", 1)]), ("1,150", []), ("كرايہ", [("b.txt", 1)]), ("zebra", []), ("?", []),
])
def test_words(documents, request_, expected):
    assert [(p.document, p.page) for p in finder.words(request_, documents)] == expected


def test_words_that_the_answer_left_out_are_added(documents):
    reply = chat.Reply(text="Not found", found=False)
    finder.add(reply, "break clause", documents)
    assert [(s.document, s.page) for s in reply.sources] == [("a.txt", 1)] and "hold the words" in reply.warning
    finder.add(reply, "break clause", documents)
    assert len(reply.sources) == 1  # never twice
    question = chat.Reply(text="")
    finder.add(question, "is the rent in this contract too high", documents)
    assert not question.sources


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
