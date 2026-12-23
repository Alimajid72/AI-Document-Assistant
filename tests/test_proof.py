import pytest

from docassistant import chat, proof
from docassistant.reading import Document, Page

TABLE = """Certificate EX-20417-88
Start of cover   End of cover   Monthly fee
01.09.2026       31.08.2027     68,50 EUR
Classic 500.00   Comfort 1,000.00   Premium 2,500.00
Pregnancy is not covered in the first eight months."""


@pytest.fixture
def papers():
    return [Document("a.pdf", b"", "pdf", [Page(1, "Nothing here", "text"), Page(2, TABLE, "text")], ""),
            Document("b.pdf", b"", "pdf", [Page(1, "The ﬁrst start of cover is 15.03.2026.", "text")], "")]


@pytest.mark.parametrize("quote, place", [
    ("The first start of cover", ("b.pdf", 1)),  # a joined letter in the PDF
    ("Start of cover: 01.09.2026", ("a.pdf", 2)),  # the value stands below its name
    ("Premium EUR 2,500.00", ("a.pdf", 2)),
    ("The cover is free of charge", None), ("Comfort 2,500.01", None), ("Premium Classic", None)])
def test_quotes_from_tables(papers, quote, place):
    source = proof.prove(proof.Quote(document="a.pdf", page=1, text=quote), papers)
    assert (source and (source.document, source.page)) == place


def test_a_left_out_word_is_shown(papers):
    source = proof.prove(proof.Quote(document="a.pdf", page=2, text="Pregnancy is covered in the first eight months"), papers)
    assert "not covered" in source.text  # the user sees the real sentence


@pytest.mark.parametrize("answer, missing", [
    ("It started on 01-09-2026 and costs 68.50 EUR.", []), ("From 1 September 2026, a.pdf, contract 20417", []), ("Up to EUR 1.000 in 2027", []),
    ("It started on 1 October 2026.", ["1 October 2026"]), ("It costs 86.50 EUR", ["86.50"]), ("Two parts, page 12", [])])
def test_wrong_dates_and_amounts_are_noticed(papers, answer, missing):
    assert proof.unknown(answer, papers) == missing


def test_answer_without_quotes_is_proven_by_the_program(papers, fake_ai):
    ai = fake_ai({"found": True, "answer": "The insurance cover started on 01-09-2026."})
    reply = chat.ask("when does the cover start", papers, ai)
    assert (reply.sources[0].document, reply.sources[0].page) == ("a.pdf", 2) and "Start of cover" in reply.sources[0].text
    assert reply.warning is None and len(ai.calls) == 1


def test_a_wrong_answer_gets_a_second_try_and_is_never_shown(papers, fake_ai):
    ai = fake_ai({"found": True, "answer": "It costs 99.99 EUR."})
    reply = chat.ask("price?", papers, ai)
    assert not reply.found and "99.99" not in reply.text and len(ai.calls) == 2 and "99.99 does not stand" in ai.calls[1][1]
    answers = [{"found": True, "answer": "99.99 EUR"}, {"found": True, "answer": "68.50 EUR"}]
    ai.ask = lambda i, p, schema: schema.model_validate(answers.pop(0))
    assert chat.ask("price?", papers, ai).text == "68.50 EUR"


def test_general_knowledge_is_shown_apart(papers, fake_ai):
    reply = chat.ask("P&C?", papers, fake_ai({"found": False, "answer": "Your documents do not explain it.", "general": "Property and Casualty", "advice": "Ask them."}))
    assert reply.advice == "Property and Casualty\n\nAsk them." and "Property" not in reply.text
