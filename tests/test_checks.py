from datetime import date
from decimal import Decimal as D

from docassistant.checks import check, check_all
from docassistant.models import LineItem, Record, Transaction, VatLine

TODAY = date(2026, 12, 23)


def invoice(**change):
    data = dict(file="a.pdf", document_type="invoice", supplier="Muster GmbH", invoice_number="R1", invoice_date=date(2026, 5, 1),
                currency="EUR", net=D("100.00"), vat=D("19.00"), total=D("119.00"), vat_lines=[VatLine(rate=D(19), amount=D("19.00"))],
                line_items=[LineItem(description="x", quantity=D(2), unit_price=D("50.00"), amount=D("100.00"))])
    return Record(**(data | change))


def test_good_invoice():
    assert check(invoice(), TODAY) == []


def test_rounding_difference_is_fine_but_not_more():
    assert check(invoice(total=D("119.02")), TODAY) == []
    assert check(invoice(total=D("119.03")), TODAY)


def test_problems_are_found():
    assert "does not equal" in check(invoice(total=D("191.00")), TODAY)[0]
    assert any("VAT amount" in i for i in check(invoice(vat=D("7.00"), total=D("107.00")), TODAY))
    assert any("add up" in i for i in check(invoice(line_items=[LineItem(description="x", amount=D("90.00"))]), TODAY))
    assert any("Quantity" in i for i in check(invoice(line_items=[LineItem(description="x", quantity=D(3), unit_price=D(50), amount=D(100))]), TODAY))
    assert any("future" in i for i in check(invoice(invoice_date=date(2027, 5, 1)), TODAY))
    for field in ("supplier", "invoice_number", "invoice_date", "currency", "total", "net"):
        assert any("missing" in i for i in check(invoice(**{field: None}), TODAY)), field


def test_two_vat_rates():
    lines = [VatLine(rate=D(19), amount=D("19.00")), VatLine(rate=D(7), amount=D("3.50"))]
    good = invoice(net=D("150.00"), vat=D("22.50"), total=D("172.50"), vat_lines=lines, line_items=[])
    assert check(good, TODAY) == []
    assert check(good.model_copy(update={"net": D("160.00"), "total": D("182.50")}), TODAY)


def test_credit_note():
    values = dict(net=D(-100), vat=D(-19), total=D(-119), vat_lines=[], line_items=[])
    assert check(invoice(document_type="credit_note", **values), TODAY) == []
    assert check(invoice(**values), TODAY)


def test_duplicates():
    records = [invoice(), invoice(file="b.pdf"), invoice(file="c.pdf", invoice_number="R2")]
    check_all(records, TODAY)
    assert [r.status for r in records] == ["accepted", "review", "accepted"]
    assert "a.pdf" in records[1].issues[0]


def test_bank_statement():
    rows = [Transaction(date=TODAY, description="a", amount=D("-10"), balance=D("90")), Transaction(date=TODAY, description="b", amount=D("5"), balance=D("95"))]
    good = Record(file="s", document_type="bank_statement", opening_balance=D(100), closing_balance=D(95), transactions=rows)
    assert check(good, TODAY) == []
    assert check(good.model_copy(update={"closing_balance": D(96)}), TODAY)
    assert check(good.model_copy(update={"transactions": rows[1:]}), TODAY)


def test_corrected_field_clears_its_problem():
    record = invoice(problem_fields={"total": "unclear"})
    assert check(record, TODAY)
    record.corrected.append("total")
    assert check(record, TODAY) == []


def test_person_can_accept_a_document():
    record = invoice(total=D("191.00"), confirmed=True)
    check_all([record], TODAY)
    assert record.status == "accepted"
