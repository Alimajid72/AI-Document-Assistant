from datetime import date
from decimal import Decimal as D

import pytest

from docassistant.numbers import find_currency, find_date_order, find_decimal_mark, parse_amount, parse_date


@pytest.mark.parametrize("text, value", [
    ("1.234,56 €", "1234.56"), ("1,234.56", "1234.56"), ("€ 99,90", "99.90"), ("12.345.678,90", "12345678.90"), ("1'234.50", "1234.50"),
    ("-50,00", "-50.00"), ("50,00-", "-50.00"), ("(75.10)", "-75.10"), ("\u221212,30", "-12.30"), ("7", "7"), ("0,5", "0.5"), ("1.234.567", "1234567"),
])
def test_amounts(text, value):
    assert parse_amount(text) == (D(value), False)


def test_three_digits_are_unclear_without_context():
    assert parse_amount("1.234")[1] is True
    assert parse_amount("1.234", ",") == (D(1234), False)
    assert parse_amount("1.234", ".") == (D("1.234"), False)


@pytest.mark.parametrize("text", ["", None, "abc", "€"])
def test_no_amount(text):
    assert parse_amount(text) == (None, False)


@pytest.mark.parametrize("text, value", [
    ("31.12.2026", (2026, 12, 31)), ("2026-02-03", (2026, 2, 3)), ("5. März 2026", (2026, 3, 5)), ("March 5, 2026", (2026, 3, 5)),
    ("5 March 2026", (2026, 3, 5)), ("25/12/2026", (2026, 12, 25)), ("12/25/2026", (2026, 12, 25)), ("01.02.26", (2026, 2, 1)), ("1st May 2026", (2026, 5, 1)),
])
def test_dates(text, value):
    assert parse_date(text) == (date(*value), False)


def test_unclear_and_impossible_dates():
    assert parse_date("03/04/2026")[1] is True
    assert parse_date("03/04/2026", "mdy") == (date(2026, 3, 4), False)
    assert parse_date("31.02.2026") == (None, False)
    assert find_date_order("03/04/2026 and 25/12/2026") == "dmy"


def test_context():
    assert find_decimal_mark("1.200,50 und 3,20") == ","
    assert find_decimal_mark("1,200.50 and 3.20") == "."
    assert find_currency("Total £5.00") == "GBP"
