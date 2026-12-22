"""Measure accuracy on the invented invoices.

    python evaluation/measure.py              the 40 invoices used while building
    python evaluation/measure.py --held-back  the 20 invoices kept aside
    python evaluation/measure.py --ai         with the AI from the .env file
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from docassistant import ai, checks, extraction, reading  # noqa: E402

FIELDS = ["supplier", "invoice_number", "date", "currency", "net", "vat", "total", "items"]


def one(job: tuple[str, dict, bool]) -> dict:
    name, truth, use_ai = job
    start = time.perf_counter()
    document = reading.read_file(ROOT / "samples" / "documents" / name)
    record = extraction.extract(document, ai.connect() if use_ai else None)
    checks.check_all([record])
    seconds = time.perf_counter() - start
    got = {
        "supplier": record.supplier, "invoice_number": record.invoice_number,
        "date": record.invoice_date and record.invoice_date.isoformat(), "currency": record.currency,
        "net": record.net, "vat": record.vat, "total": record.total,
        "items": [[i.quantity, i.unit_price, i.amount] for i in record.line_items],
    }
    expected = {f: truth[f] for f in FIELDS} | {f: Decimal(truth[f]) for f in ("net", "vat", "total")}
    expected["items"] = [[Decimal(x) for x in row[1:]] for row in truth["items"]]
    wrong = {f: [str(got[f]), str(expected[f])] for f in FIELDS if got[f] != expected[f]}
    return {"file": name, "scanned": truth["scanned"], "status": record.status, "issues": record.issues, "wrong": wrong,
            "seconds": round(seconds, 1)}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--held-back", action="store_true")
    parser.add_argument("--ai", action="store_true")
    args = parser.parse_args()
    if args.ai and not ai.connect():
        sys.exit("No GEMINI_API_KEY in the .env file.")
    answers = json.loads((ROOT / "samples" / "answers.json").read_text(encoding="utf8"))
    jobs = [(n, t, args.ai) for n, t in answers.items() if t["type"] == "invoice" and t["held_back"] == args.held_back]
    with ProcessPoolExecutor(1 if args.ai else 3) as pool:
        results = list(pool.map(one, jobs))
    lines = [f"Set: {'held back' if args.held_back else 'building'}   Reading: {'AI' if args.ai else 'rules, without AI'}"]
    for label, group in (("Digital", [r for r in results if not r["scanned"]]), ("Scanned", [r for r in results if r["scanned"]])):
        fields = len(group) * len(FIELDS)
        right = fields - sum(len(r["wrong"]) for r in group)
        lines.append(f"{label}: {len(group)} invoices, {right} of {fields} fields correct ({right / fields:.1%}), "
                     f"{sum(r['seconds'] for r in group) / len(group):.1f} s per document")
    accepted = [r for r in results if r["status"] == "accepted"]
    review = [r for r in results if r["status"] == "review"]
    lines.append(f"Accepted: {len(accepted)}, of these with a mistake: {sum(bool(r['wrong']) for r in accepted)}")
    lines.append(f"Sent to review: {len(review)}, of these with a mistake: {sum(bool(r['wrong']) for r in review)}")
    print("\n".join(lines))
    for r in results:
        if r["wrong"] or r["issues"]:
            print(" ", r["file"], r["status"], r["wrong"], r["issues"])
    name = f"report_{'held_back' if args.held_back else 'building'}{'_ai' if args.ai else ''}"
    (ROOT / "evaluation" / f"{name}.txt").write_text(
        "\n".join(lines) + "\n\nThe invoices are invented. Real documents can give different results.\n", encoding="utf8")


if __name__ == "__main__":
    main()
