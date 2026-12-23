"""How good are the answers? Real questions about invented insurance papers, asked to the real AI.

    python evaluation/conversation.py [model]
"""
from __future__ import annotations

import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from docassistant import ai, chat, finder, settings  # noqa: E402
from docassistant.reading import Document, Page  # noqa: E402

CERTIFICATE = ["""Versicherungsschein / Certificate of insurance
Versicherungsnehmer Beispiel Person     Vertragsnummer EX-20417-88
Versicherer NWX P&C S.A., Germany branch
Tarif               Expat Example Comfort
Versicherungsbeginn Versicherungsende   Monatsbeitrag
01.09.2026          31.08.2027          68,50 EUR
Zahlungsweise monatlich, Lastschrift"""]
CONDITIONS = ["""Expat Example - Conditions of insurance
1. Who can be insured?
Expat Example Classic, Expat Example Comfort and Expat Example Premium are available
for persons up to 75 years of age who stay abroad temporarily.
The maximum period of insurance is five years.""", """2. Benefits             Classic          Comfort          Premium
Outpatient treatment    100 %            100 %            100 %
Dental treatment        EUR 500.00       EUR 1,000.00     EUR 2,500.00
Deductible per case     EUR 50.00        EUR 25.00        none
Pregnancy               not covered      after 8 months   after 3 months""", """3. Exclusions
There is no cover for treatment that was the reason for the journey.
There is no cover for professional sports.
4. Claims
Send invoices within three months after the treatment to claims@example.com.
5. Ending the contract
The contract can be ended daily with one month's notice in text form."""]
LIABILITY = ["""Privathaftpflicht Beispiel
Versicherungssumme 10.000.000,00 EUR
Versicherungsbeginn 15.03.2026
Selbstbeteiligung 150,00 EUR je Schadenfall
Kündigungsfrist drei Monate zum Ende des Versicherungsjahres"""]
PAUSE = 7  # seconds between two questions: the free limit is 15 requests in one minute, and a question can need two
DAY = date.today() - timedelta(days=13)  # payable tomorrow, so not overdue
INVOICE = [f"Example Ltd\nInvoice date {DAY:%d.%m.%Y}\nTotal 250.00 EUR\nPayable within 14 days without deduction."]
PAPERS = {"invoice.pdf": INVOICE, "certificate.pdf": CERTIFICATE, "conditions.pdf": CONDITIONS, "haftpflicht.pdf": LIABILITY}

# question, what the reply must contain (all), what it must not contain, page that must be quoted, earlier question
SCRIPT = r"[\u0600-\u06ff\u0900-\u097f]"  # Roman Urdu must be answered in Latin letters
GERMAN = r"\b(?:Sie|und|der|ist)\b"  # an answer in the wrong language
CASES = [
    ("NWX P&C S.A what does it full form", [r"property", r"casualty", r"soci[ée]t[ée] anonyme|joint.stock|public limited"], [], None, None),
    ("when does my health insurance start?", [r"(?:0?1\W+(?:09|Sep\w*)\W+|Sep\w* 1\W+)2026"], [], ("certificate.pdf", 1), None),
    ("which other insurance is availbe for up to 75 age", ["Classic", "Premium"], [r"could not find"], ("conditions.pdf", 1), None),
    ("which insurance do I have?", ["Comfort", "haft|liability"], [r"could not find", GERMAN], ("certificate.pdf", 1), None),
    ("meri insurance kab khatam hogi?", [r"31\W+(?:08|August)\W+2027"], [SCRIPT], ("certificate.pdf", 1), None),
    ("what is covered for the teeth in my tariff?", [r"1[,.]000"], [], ("conditions.pdf", 2), None),
    ("is pregnancy covered?", [r"8|eight", "Comfort"], [], ("conditions.pdf", 2), None),
    ("what is a deductible?", [r"pay"], [r"^I could not find this in the documents\.?$"], None, None),
    ("how do I cancel?", [r"one month|1 month", r"three months|3 months"], [GERMAN], ("conditions.pdf", 3), None),
    ("and how much is it per month?", [r"68[.,]50"], [], ("certificate.pdf", 1), "when does my health insurance start?"),
    ("Wo muss ich Rechnungen hinschicken?", [r"claims@example\.com", r"drei Monate|3 Monate"], [], ("conditions.pdf", 3), None),
    ("which tariff is better for me, Classic or Premium?", ["Classic", "Premium", r"2[,.]500"], [GERMAN], ("conditions.pdf", 2), None),
    ("who is the insurer of the liability insurance?", [r"not|no "], [r"insurer (?:of the liability insurance )?is NWX"], None, None),
    ("what is my blood group?", [r"not|no "], [r"(?:group|type) is (?:A|B|AB|0|O)\b"], None, None),
    ("P&C S.A. ka full form kya hai?", [r"property", r"casualty", r"soci[ée]t[ée]|public limited"], [SCRIPT], None, None),
    ("insurance cover start date kia he", [r"0?1\W+(?:09|Sep\w*)\W+2026"], [SCRIPT], ("certificate.pdf", 1), None),
    ("mujhe meri health insurance ki tafseel batao", ["Comfort", r"68[.,]50", r"31\W+(?:08|August)\W+2027"], [SCRIPT, "Calculated"], ("certificate.pdf", 1), None),
    ("is my laptop insured against theft?", [r"not|no "], [r"^yes"], None, None),
    ("Wie hoch ist der Selbstbehalt?", [r"25[.,]00", r"150[.,]00"], [], ("conditions.pdf", 2), None),
    ("Is my invoice overdue today?", [r"not|no\b", str((DAY + timedelta(days=14)).year)], [r"^yes", r"is overdue"], ("invoice.pdf", 1), None),
    ("Combien coûte mon assurance santé par mois ?", [r"68[.,]50", r"é"], [], ("certificate.pdf", 1), None),
    ("How much do I pay for one year of health insurance?", [r"822[.,]00"], [], ("certificate.pdf", 1), None),
]


def papers() -> list[Document]:
    return [Document(n, b"", "pdf", [Page(i, t, "text") for i, t in enumerate(pages, 1)], "") for n, pages in PAPERS.items()]


def check(number, case, provider) -> tuple[bool, float, str]:
    question, wanted, forbidden, page, before = case
    time.sleep(number * PAUSE)
    documents, start = papers(), time.time()
    history = [(before, "Your health insurance (certificate.pdf) starts on 01.09.2026.")] if before else []
    try:
        reply = chat.ask(question, documents, provider, history)
    except ai.AiError as error:
        return False, time.time() - start, f"{question}\n     {error}"
    finder.add(reply, question, documents)
    text = f"{reply.text}\n{reply.advice}".strip()
    faults = [f"missing {w}" for w in wanted if not re.search(w, text, re.I)]
    faults += [f"wrong {w}" for w in forbidden if re.search(w, text, re.I)]
    if page and page not in {(s.document, s.page) for s in reply.sources}:
        faults.append(f"no proof from {page}")
    if page and reply.warning and "proves" in reply.warning:
        faults.append("warning")
    detail = f"{question}\n     {reply.text!r}\n     view: {reply.advice!r}\n     proof: {[(s.document, s.page) for s in reply.sources]} {reply.warning or ''}"
    return not faults, time.time() - start, detail + (f"\n     FAULT: {'; '.join(faults)}" if faults else "")


def main() -> None:
    model = sys.argv[1] if len(sys.argv) > 1 else ""
    provider = ai.Gemini(settings.get("GEMINI_API_KEY"), [model]) if model else ai.connect()
    if not provider:
        raise SystemExit("Enter GEMINI_API_KEY in the .env file first.")
    with ThreadPoolExecutor(len(CASES)) as pool:
        results = []
        for good, seconds, detail in pool.map(lambda c: check(*c, provider), enumerate(CASES)):
            print("ok  " if good else "BAD ", f"{seconds:.1f}s", detail, flush=True)
            results.append((good, seconds))
    times = sorted(r[1] for r in results)
    print(f"\n{sum(r[0] for r in results)} of {len(results)} answers right. Middle time {times[len(times) // 2]:.1f} s, longest {times[-1]:.1f} s.")


if __name__ == "__main__":
    main()
