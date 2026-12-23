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
    assert "Waste is collected" in ai.calls[-1][1] and "deposit" not in ai.calls[-1][1] and "best matching" in reply.warning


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


def test_advice_is_kept_apart(contract, fake_ai):
    answer = {"found": True, "answer": "The deposit is GBP 4,440.00.", "quotes": [quote("deposit of GBP 4,440.00")], "advice": "Ask for a lower deposit."}
    reply = chat.ask("Is the deposit fair?", [contract], fake_ai(answer))
    assert reply.advice == "Ask for a lower deposit." and "lower" not in reply.text
    reply = chat.ask("How do I negotiate?", [contract], fake_ai({"found": False, "answer": "Not in the document.", "advice": "Compare offers."}))
    assert reply.advice == "Compare offers." and not reply.found


def test_background_from_wikipedia_is_checked_and_kept_apart(contract, fake_ai, monkeypatch):
    asked = []
    monkeypatch.setenv("WIKIPEDIA_CONTACT", "https://example.org")
    monkeypatch.setattr(chat.lookup, "search", lambda p: asked.append(p) or [chat.lookup.Article("Lease", "https://en.wikipedia.org/wiki/Lease", "A lease is a contract about use.")])
    ai = fake_ai({"found": False, "answer": "Not in the document.", "background": ["lease"]})
    first = ai.ask
    ai.ask = lambda i, p, schema: schema.model_validate({"found": True, "answer": "It is a contract.", "quotes": [
        {"document": "Lease", "page": 1, "text": "A lease is a contract"}, {"document": "Lease", "page": 1, "text": "invented words"}]}) if schema is chat.WebAnswer else first(i, p, schema)
    reply = chat.ask("What is a lease?", [contract], ai, web=True)
    assert not reply.found and reply.sources == [] and [s.text for s in reply.web.sources] == ["A lease is a contract"]
    assert chat.ask("What is a lease?", [contract], ai).web is None and len(asked) == 1  # switched off


@pytest.mark.parametrize("phrase, fine", [("break clause lease", True), ("VAT rates 2026", True), ("DE00 0000", False), ("a@b.com", False),
                                          ("0117 496 0001", False), ("x" * 90, False), ("rent 1480", False)])
def test_no_private_numbers_go_to_wikipedia(phrase, fine):
    assert chat.lookup.harmless(phrase) is fine


def test_no_internet(contract, fake_ai, monkeypatch):
    def broken(*_, **__):
        raise chat.lookup.httpx2.ConnectError("offline")
    monkeypatch.setattr(chat.lookup.httpx2.Client, "get", broken)
    monkeypatch.setenv("WIKIPEDIA_CONTACT", "")
    assert chat.ask("What is a lease?", [contract], fake_ai({"found": False, "answer": "No.", "background": ["lease law"]}), web=True).web is None
    monkeypatch.setenv("WIKIPEDIA_CONTACT", "https://example.org")
    reply = chat.ask("What is a lease?", [contract], fake_ai({"found": False, "answer": "No.", "background": ["lease law"]}), web=True)
    assert "cannot be reached" in reply.web.text and not reply.web.sources


def test_each_document_gets_its_own_paragraph():
    a, b = reading.read("a.txt", b"One"), reading.read("b.txt", b"Two")
    assert chat._apart("a.txt: 5.00 EUR. b.txt: See a.txt, page 1. Fine.", [a, b]) == "a.txt: 5.00 EUR.\n\nb.txt: See a.txt, page 1. Fine."


@pytest.mark.parametrize("question, latin", [("Kab shuru hogi?", True), ("Wie hoch ist die Kündigungsfrist?", False), ("کب شروع ہوگی؟", False), ("कब शुरू होगी?", False)])
def test_the_answer_keeps_the_alphabet(question, latin, contract, fake_ai):
    ai = fake_ai({"found": False, "answer": "No."})
    chat.ask(question, [contract], ai)
    assert ("Latin letters too" in ai.calls[0][1]) is latin


def test_long_document_in_another_language(fake_ai, monkeypatch):
    monkeypatch.setattr(chat, "MAX_CHARACTERS", 300)
    pages = [chat.Page(i, "Der Vertrag und die Person " * 5, "text") for i in range(1, 30)]
    pages[20].text = "Die Kündigungsfrist beträgt sieben Wochen."
    ai = fake_ai({"words": ["Kündigungsfrist"], "found": True, "answer": "Seven weeks", "quotes": [quote("Kündigungsfrist beträgt sieben Wochen", 21, "a.pdf")]})
    assert chat.ask("notice period?", [chat.Document("a.pdf", b"", "pdf", pages, "")], ai).sources[0].page == 21 and "sieben Wochen" in ai.calls[1][1]


@pytest.mark.parametrize("step, day", [
    ({"start": "10.12.2026", "count": 14, "unit": "days"}, "24 December 2026"), ({"start": "31.01.2027", "count": 1, "unit": "months"}, "28 February 2027"),
    ({"start": "10.12.2026", "count": -2, "unit": "weeks"}, "26 November 2026"), ({"start": "29.02.2028", "count": 1, "unit": "years"}, "28 February 2029")])
def test_the_program_counts_dates(step, day, fake_ai):
    d = reading.read("i.txt", b"Invoice of 10.12.2026, payable in 14 days. Other days 31.01.2027 and 29.02.2028")
    reply = chat.ask("Until when must I pay?", [d], fake_ai({"found": True, "answer": "Until {date}.", "deadline": step, "quotes": [quote("Invoice of 10.12.2026", 1, "i.txt")]}))
    assert reply.text == f"Until {day}." and reply.warning is None
    step = {**step, "start": "11.12.2026"}
    assert not chat.ask("When?", [d], fake_ai({"found": True, "answer": "{date}", "deadline": step})).found


def test_a_second_model_checks_the_answer(contract, fake_ai):
    ai = fake_ai({"found": True, "answer": "The rent is free.", "quotes": [quote("monthly rent is GBP 1,480.00")]})
    ai.helper = fake_ai({"comparison": "rent", "agrees": False, "problem": "The rent is GBP 1,480.00."})
    reply = chat.ask("How much is the rent?", [contract], ai)
    assert "not sure" in reply.warning and "The rent is GBP 1,480.00." in ai.calls[1][1] and len(ai.helper.calls) == 2
    ai.helper = fake_ai({"comparison": "rent", "agrees": True})
    assert chat.ask("How much is the rent?", [contract], ai).warning is None
    ai.helper = fake_ai(chat.AiError("Busy"))
    ai.answer |= {"comparison": "rent", "agrees": True}
    assert chat.ask("How much is the rent?", [contract], ai).warning is None  # the first model compares instead
    del ai.answer["agrees"]

    class Silent(fake_ai):
        def ask(self, instructions, *a, **k):
            if instructions == chat.CHECK:
                raise chat.AiError("Busy")
            return super().ask(instructions, *a, **k)
    silent = Silent(ai.answer)
    silent.helper = ai.helper
    assert chat.ask("How much is the rent?", [contract], silent).warning == chat.UNCHECKED  # and if nobody compares, it says so


def test_it_looks_a_second_time_before_it_says_not_found(contract, fake_ai):
    class Second(fake_ai):
        def ask(self, *a, **k):
            self.answer = {"found": False, "answer": ""} if not self.calls else {"found": True, "answer": "GBP 1,480.00", "quotes": [quote("monthly rent is GBP 1,480.00")]}
            return super().ask(*a, **k)
    ai = Second(None)
    assert chat.ask("What is the lease price?", [contract], ai).found and "another word" in ai.calls[1][1]
    ai = fake_ai({"found": False, "answer": ""})
    reply = chat.ask("What is my blood group?", [contract], ai)
    assert not reply.found and reply.warning is None and len(ai.calls) == 2


def test_every_short_form_is_explained(contract, fake_ai):
    ai = fake_ai({"found": True, "answer": "The tenant.", "general": "S.A. = Société Anonyme", "quotes": [quote("monthly rent is GBP 1,480.00")]})
    chat.ask("P&C S.A what does it full form", [contract], ai)
    assert len(ai.calls) == 2 and "what P&C stands for" in ai.calls[1][1]
    ai = fake_ai({"found": True, "answer": "The rent.", "quotes": [quote("monthly rent is GBP 1,480.00")]})
    chat.ask("How much is the rent for P&C?", [contract], ai)
    assert len(ai.calls) == 1


def test_the_program_decides_whether_a_date_is_over(fake_ai):
    from datetime import date, timedelta
    for age, wanted in ((13, "No, until"), (14, "No, until"), (15, "Yes, since")):
        d = reading.read("i.txt", f"Invoice of {date.today() - timedelta(days=age):%d.%m.%Y}, payable in 14 days".encode())
        step = {"start": d.text[11:21], "count": 14, "unit": "days", "answer_if_past": "Yes, since {date}.", "answer_if_not_past": "No, until {date}."}
        reply = chat.ask("Is it overdue?", [d], fake_ai({"found": True, "answer": "Yes {date}", "deadline": step, "quotes": [quote("payable in 14 days", 1, "i.txt")]}))
        assert reply.text.startswith(wanted) and reply.warning is None


def test_a_slow_check_is_not_waited_for(contract, fake_ai, monkeypatch):
    import time
    monkeypatch.setattr(chat, "CHECK_PATIENCE", 0.1)

    class Slow(fake_ai):
        def ask(self, *a, **k):
            time.sleep(1.5)
            return super().ask(*a, **k)
    ai = fake_ai({"found": True, "answer": "The rent is GBP 1,480.00.", "quotes": [quote("monthly rent is GBP 1,480.00")], "comparison": "rent", "agrees": True})
    ai.helper, started = Slow({"comparison": "rent", "agrees": True}), time.monotonic()
    assert chat.ask("How much is the rent?", [contract], ai).warning is None and time.monotonic() - started < 1
