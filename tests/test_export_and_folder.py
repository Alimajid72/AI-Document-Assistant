import io
import random
import subprocess
import sys
from datetime import date
from decimal import Decimal

from make_samples import make_invoice
from openpyxl import load_workbook

from conftest import ROOT
from docassistant import export
from docassistant.models import Record


def record(**change):
    return Record(**(dict(file="a.pdf", document_type="invoice", supplier="Müller", invoice_number="1", invoice_date=date(2026, 1, 2),
                          currency="EUR", total=Decimal("-5.50")) | change))


def test_real_numbers_dates_and_harmless_text():
    book = load_workbook(io.BytesIO(export.to_excel([record(supplier='=HYPERLINK("http://bad")', invoice_number="+1\x01")])))
    head, row = list(book["Invoices"].iter_rows())
    cells = {h.value: c for h, c in zip(head, row)}
    assert cells["Supplier"].data_type == "s" and cells["Supplier"].value.startswith("=")
    assert cells["Total"].value == -5.5 and cells["Total"].data_type == "n" and cells["Invoice date"].is_date
    assert cells["Invoice number"].value == "+1"


def test_csv_is_safe_and_keeps_umlauts():
    text = export.to_csv([record(supplier="=1+1"), record()]).decode("utf-8-sig")
    assert "'=1+1" in text and "Müller" in text and "-5.50" in text and "'-5.50" not in text


def test_own_columns():
    book = load_workbook(io.BytesIO(export.to_excel([record()], columns=["total", "supplier"], names={"total": "Betrag"})))
    assert [c.value for c in next(book["Invoices"].iter_rows())] == ["Betrag", "Supplier"]


def test_only_accepted_invoices_are_summed():
    rows = [record(total=Decimal(10)), record(total=Decimal(99), issues=["x"]), record(document_type="credit_note", total=Decimal(4))]
    book = load_workbook(io.BytesIO(export.to_excel(rows)))
    assert {r[0]: r[1] for r in book["Summary"].iter_rows(values_only=True)}["Sum of accepted invoices, EUR"] == 6


def run(*args):
    return subprocess.run([sys.executable, "-m", "docassistant", *map(str, args), "--no-ai"], cwd=ROOT, capture_output=True, text=True, encoding="utf8", timeout=100)


def test_folder_can_be_continued_and_nothing_is_overwritten(tmp_path):
    source, out = tmp_path / "in", tmp_path / "in" / "out"
    (source / "sub").mkdir(parents=True)
    rng = random.Random(1)
    for i in range(3):
        (source / "sub" / f"Rechnung_ü{i}.pdf").write_bytes(make_invoice(rng, i + 1, i, True)[0])
    (source / "broken.pdf").write_bytes(b"%PDF-broken")
    before = {p: p.read_bytes() for p in source.rglob("*") if p.is_file()}
    first = run(source, out, "--sample", 2)
    assert "Accepted: 1" in first.stdout and "Not readable: 1" in first.stdout, first.stdout + first.stderr
    second = run(source, out)
    assert "1 files were read earlier" in second.stdout and "Accepted: 3" in second.stdout, second.stdout + second.stderr
    assert len(list(out.glob("*.xlsx"))) == 2
    assert all(p.read_bytes() == data for p, data in before.items())
