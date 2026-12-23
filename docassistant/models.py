"""The data that is read from a document."""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field

DocumentType = Literal[
    "invoice", "receipt", "credit_note", "bank_statement", "contract", "letter", "form", "table", "picture", "other"
]
MONEY_TYPES = {"invoice", "receipt", "credit_note"}


# What the AI must return. All values are copied as written, the program converts and checks them.
class AiDetail(BaseModel):
    name: str = Field(description="Short name of the detail, in English")
    value: str = Field(description="Value copied exactly as written in the document")
    page: int


class AiLineItem(BaseModel):
    description: str
    quantity: str | None = None
    unit_price: str | None = None
    amount: str | None = None


class AiTransaction(BaseModel):
    date: str
    description: str
    amount: str = Field(description="As written. Add a leading minus if it is money going out")
    balance: str | None = None


class AiPoint(BaseModel):
    kind: Literal["important", "deadline", "duty", "risk"]
    text: str = Field(description="One short sentence in plain English")
    quote: str = Field(description="The words of the document that prove it, copied exactly")


class AiCheck(BaseModel):
    item: str = Field(description="Something that a document of this type usually contains, in English")
    quote: str | None = Field(default=None, description="The words of the document that show it, copied exactly. Empty if the document does not contain it")


class AiExtraction(BaseModel):
    document_type: DocumentType
    language: str = Field(default="", description="Main language of the document, in English, such as German")
    summary: str = Field(description="Two or three plain English sentences about the document")
    details: list[AiDetail] = Field(description="Every other fact: names, addresses, dates, amounts, terms, contacts")
    key_points: list[AiPoint] = []
    checklist: list[AiCheck] = []
    supplier: str | None = None
    invoice_number: str | None = None
    invoice_date: str | None = None
    currency: str | None = Field(default=None, description="ISO code, such as EUR")
    net: str | None = None
    vat: str | None = None
    total: str | None = None
    line_items: list[AiLineItem] = []
    opening_balance: str | None = None
    closing_balance: str | None = None
    transactions: list[AiTransaction] = []


# What the program keeps.
class LineItem(BaseModel):
    description: str
    quantity: Decimal | None = None
    unit_price: Decimal | None = None
    amount: Decimal | None = None


class Transaction(BaseModel):
    date: date | None
    description: str
    amount: Decimal | None
    balance: Decimal | None = None


class VatLine(BaseModel):
    rate: Decimal
    amount: Decimal


class KeyPoint(BaseModel):
    kind: Literal["important", "deadline", "duty", "risk"]
    text: str
    page: int


class Check(BaseModel):
    item: str
    quote: str = ""  # empty: the document does not contain it
    page: int | None = None


class Record(BaseModel):
    file: str
    document_type: DocumentType = "other"
    method: Literal["ai", "rules"] = "rules"
    summary: str = ""
    pages: int = 0
    scanned: bool = False
    supplier: str | None = None
    invoice_number: str | None = None
    invoice_date: date | None = None
    currency: str | None = None
    net: Decimal | None = None
    vat: Decimal | None = None
    total: Decimal | None = None
    vat_lines: list[VatLine] = []
    line_items: list[LineItem] = []
    opening_balance: Decimal | None = None
    closing_balance: Decimal | None = None
    transactions: list[Transaction] = []
    details: list[AiDetail] = []
    key_points: list[KeyPoint] = []
    checklist: list[Check] = []
    source_pages: dict[str, int] = {}
    reading_problems: list[str] = []  # found while reading, stay until a person corrects the field
    problem_fields: dict[str, str] = {}  # field name -> problem, removed when that field is corrected
    corrected: list[str] = []
    confirmed: bool = False  # a person looked at the document and accepted it
    issues: list[str] = []
    fingerprint: str = ""

    @property
    def status(self) -> str:
        return "review" if self.issues else "accepted"
