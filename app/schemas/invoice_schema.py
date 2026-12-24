"""Schema for what the language model returns.

``ExtractedInvoice`` is deliberately lenient about *values* (a number may come
back as "1,200.00") but strict about *shape* (a dict where a number is
expected, a non-object answer, a list of the wrong type...). Shape problems
trigger the single retry. Value cleanup happens afterwards in
``app.extraction.normalize``. Unknown extra keys from the model are dropped.
"""
from __future__ import annotations

from typing import Any, Optional, Union

from pydantic import BaseModel, ConfigDict, Field, field_validator

# Top-level fields that get a confidence score and can be edited by a reviewer.
STRING_FIELDS = ("invoice_number", "vendor_name", "vendor_gstin", "bill_to", "payment_terms")
DATE_FIELDS = ("invoice_date", "due_date")
MONEY_FIELDS = ("subtotal", "tax_amount", "total_amount")
SCORED_FIELDS = (
    "invoice_number",
    "invoice_date",
    "due_date",
    "vendor_name",
    "vendor_gstin",
    "bill_to",
    "currency",
    "subtotal",
    "tax_amount",
    "total_amount",
    "payment_terms",
    "line_items",
)
EDITABLE_FIELDS = SCORED_FIELDS

AmountInput = Optional[Union[int, float, str]]


class LineItem(BaseModel):
    model_config = ConfigDict(extra="ignore", coerce_numbers_to_str=True)

    description: str = ""
    quantity: AmountInput = None
    unit_price: AmountInput = None
    total: AmountInput = None

    @field_validator("description", mode="before")
    @classmethod
    def _none_description(cls, value: Any) -> Any:
        return "" if value is None else value


class ExtractedInvoice(BaseModel):
    model_config = ConfigDict(extra="ignore", coerce_numbers_to_str=True)

    invoice_number: Optional[str] = None
    invoice_date: Optional[str] = None
    due_date: Optional[str] = None
    vendor_name: Optional[str] = None
    vendor_gstin: Optional[str] = None
    bill_to: Optional[str] = None
    currency: Optional[str] = None
    line_items: list[LineItem] = Field(default_factory=list)
    subtotal: AmountInput = None
    tax_amount: AmountInput = None
    total_amount: AmountInput = None
    payment_terms: Optional[str] = None
    confidence_scores: dict[str, Any] = Field(default_factory=dict)

    @field_validator("line_items", "confidence_scores", mode="before")
    @classmethod
    def _none_to_empty(cls, value: Any, info: Any) -> Any:
        if value is None:
            return [] if info.field_name == "line_items" else {}
        return value
