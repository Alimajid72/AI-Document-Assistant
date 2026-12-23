import pytest
from make_samples import CONTRACT, text_pdf

from docassistant import chat, reading


@pytest.fixture(scope="module")
def contract():
    return reading.read("contract.pdf", text_pdf(CONTRACT))


def quote(text, page=1, document="contract.pdf"):
    return {"document": document, "page": page, "text": text}


def test_answer_with_proof(contract, fake_ai):
    ai = fake_ai({"found": True, "answer": "GBP 1,480.00", "quotes": [quote("The monthly rent is GBP 1,480.00", 3)]})
    reply = chat.ask("How much is the rent?", [contract], ai, [("Hi", "Hello")])
    assert reply.sources[0].page == 1 and reply.warning is None  # wrong page number put right
    assert "User: Hi" in ai.calls[0][1] and "[Page 3]" in ai.calls[0][1]


def test_invented_quote_is_removed_and_reported(contract, fake_ai):
    reply = chat.ask("?", [contract], fake_ai({"found": True, "answer": "Yes", "quotes": [quote("The rent is free of charge")]}))
    assert reply.sources == [] and "check" in reply.warning


def test_not_in_the_documents(contract, fake_ai):
    reply = chat.ask("Who is the king?", [contract], fake_ai({"found": False, "answer": chat.NOT_FOUND}))
    assert not reply.found and reply.text == chat.NOT_FOUND


def test_program_does_the_sum(contract, fake_ai):
    answer = {"found": True, "answer": "Together {result}.", "quotes": [quote("monthly rent is GBP 1,480.00")],
              "calculation": {"operation": "sum", "values": ["1,480.00", "GBP 4,440.00"], "currency": "GBP"}}
    assert chat.ask("Rent and deposit?", [contract], fake_ai(answer)).text == "Together 5,920.00 GBP."


@pytest.mark.parametrize("value", ["999.00", "480.00", "1,480.0"])
def test_no_sum_with_amounts_that_are_not_there(value, contract, fake_ai):
    answer = {"found": True, "answer": "{result}", "calculation": {"operation": "sum", "values": [value]}}
    assert not chat.ask("?", [contract], fake_ai(answer)).found


@pytest.mark.parametrize("question, page", [("When is waste collected?", 3), ("monthly rent", 1), ("Are pets allowed?", 2)])
def test_search_without_ai(question, page, contract):
    assert chat.search(question, [contract]).sources[0].page == page


def test_search_finds_nothing(contract):
    assert not chat.search("zebra", [contract]).found


def test_long_documents_use_the_best_pages(contract, fake_ai, monkeypatch):
    monkeypatch.setattr(chat, "MAX_CHARACTERS", 400)
    ai = fake_ai({"found": True, "answer": "Tuesday", "quotes": [quote("Waste is collected every Tuesday", 3)]})
    reply = chat.ask("When is waste collected?", [contract], ai)
    assert "Waste is collected" in ai.calls[0][1] and "deposit" not in ai.calls[0][1] and "best matching" in reply.warning


def test_sum_over_different_notations(fake_ai):
    a, b = reading.read("a.txt", b"Gesamt 20.502,14 EUR und 10,00 EUR"), reading.read("b.txt", b"Total EUR 12,127.37 and 5.00")
    answer = {"found": True, "answer": "{result} EUR", "calculation": {"operation": "sum", "values": ["20502.14", "12,127.37"], "currency": "EUR"}}
    assert chat.ask("Total?", [a, b], fake_ai(answer)).text == "32,629.51 EUR"
    answer["calculation"]["values"] = ["20,502.14", "12.127,37"]
    assert chat.ask("Total?", [a, b], fake_ai(answer)).text == "32,629.51 EUR"
    answer["calculation"]["values"] = ["20502.15", "12,127.37"]
    assert not chat.ask("Total?", [a, b], fake_ai(answer)).found


def test_count_has_no_decimals(fake_ai):
    d = reading.read("a.csv", b"Item,Units\nLamp,2\nLamp,6\n")
    answer = {"found": True, "answer": "{result} lamps", "calculation": {"operation": "sum", "values": ["2", "6"]}}
    assert chat.ask("?", [d], fake_ai(answer)).text == "8 lamps"
