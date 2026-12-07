"""Parse hospital bills / estimates (text, CSV, PDF, photo) into bill lines."""

import csv
import io
import re
from typing import NamedTuple

from app.extraction.documents import file_text
from app.models import BillCategory, BillItem

AMOUNT_AT_END = re.compile(
    r"(?<![\d.])(\d{1,3}(?:,\d{2,3})+(?:\.\d{1,2})?|\d+(?:\.\d{1,2})?)\s*(?:/-)?\s*\)?\s*$")
TRAILING_NUMBERS = re.compile(r"(?:\s+[\d,]+(?:\.\d+)?)+$")
SKIP = re.compile(
    r"\b(total|sub ?total|grand total|net (amount|payable|bill)|amount (payable|due|in words)|balance|advance"
    r"|deposit|paid|refund|round(ed)? ?off|bill (no|date)|invoice|uhid|ip ?no|mr ?no|reg(n|istration)? no"
    r"|patient name|age|gstin|phone|mobile|tel|telephone|fax|e-?mail|website|www|cin|helpline|toll ?free"
    r"|contact|page \d+|date)\b",
    re.I,
)
ENDS_WITH_NO = re.compile(r"\b(no|number)\s*[:.]?$", re.I)
# Header lines: "Baner Road, Pune - 411045" ends in a PIN code, not an amount.
ADDRESS = re.compile(
    r"\b(road|rd|marg|street|lane|nagar|sector|colony|layout|chowk|bazaa?r|society|apartments?|complex|building"
    r"|bldg|floor|near|opp|opposite|pin|pincode|pin code|district|dist|taluka?|tehsil|village|highway|plot)\b",
    re.I,
)
PIN_CODE = re.compile(r"[1-9]\d{5}")
DISCOUNT = re.compile(r"\b(discount|disc|concession|rebate)\b", re.I)
NOT_DISCOUNT = re.compile(r"\b(total|net|payable|balance|after|advance|deposit|paid|refund|received|insurer|tpa)\b",
                          re.I)


class BillLines(NamedTuple):
    items: list[BillItem]
    skipped: list[str]  # totals, headers, addresses, phone numbers
    discount: float  # total of discount lines (not counted as items)
    warnings: list[str]


def _not_an_amount(number: str, desc: str) -> bool:
    """A PIN code, phone or account number at the end of a header line."""
    if "," in number or "." in number:
        return False
    if len(number) > 1 and number.startswith("0"):
        return True  # 020..., 0044...: phone numbers
    if len(number) >= 9:
        return True  # Rs 10 crore or more on one line: a phone or account number
    return bool(PIN_CODE.fullmatch(number)) and (bool(ADDRESS.search(desc)) or desc.count(",") >= 2)


def _is_discount(desc: str) -> bool:
    return bool(DISCOUNT.search(desc)) and not NOT_DISCOUNT.search(desc)


def parse_bill_text(text: str) -> BillLines:
    """Each line ending in an amount becomes a bill line; discount lines are added up separately."""
    items: list[BillItem] = []
    skipped: list[str] = []
    discount = 0.0
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        m = AMOUNT_AT_END.search(line)
        if not m:
            continue
        desc = line[: m.start()]
        desc = re.sub(r"(₹|\brs\.?|\binr)\s*$", "", desc, flags=re.I).strip(" \t:-|(")
        numbers = TRAILING_NUMBERS.search(desc)
        if numbers and len(numbers.group(0).split()) >= 2:  # qty and rate columns
            desc = desc[: numbers.start()].strip(" \t:-|(")
        if not re.search(r"[A-Za-z]{2,}", desc):
            continue
        amount = float(m.group(1).replace(",", ""))
        if _is_discount(desc):
            discount += amount
            continue
        if SKIP.search(desc) or ENDS_WITH_NO.search(desc) or _not_an_amount(m.group(1), desc):
            skipped.append(line)
            continue
        if amount > 0:
            items.append(BillItem(description=desc, amount=amount))
    return BillLines(items, skipped, round(discount, 2), [])


def _category(value: str) -> BillCategory | None:
    value = value.strip().lower().replace(" ", "_")
    try:
        return BillCategory(value) if value else None
    except ValueError:
        return None


def parse_bill_csv(text: str) -> BillLines:
    rows = [r for r in csv.reader(io.StringIO(text)) if any(c.strip() for c in r)]
    if not rows:
        return BillLines([], [], 0.0, [])
    header = [c.strip().lower() for c in rows[0]]
    desc_col = next((i for i, h in enumerate(header) if h in ("description", "item", "particulars", "service", "name")), None)
    amt_col = next((i for i, h in enumerate(header) if h in ("amount", "total", "net", "net amount", "value", "rs", "inr")), None)
    cat_col = next((i for i, h in enumerate(header) if h == "category"), None)
    body = rows[1:] if desc_col is not None or amt_col is not None else rows
    desc_col = 0 if desc_col is None else desc_col
    items, skipped = [], []
    discount = 0.0
    for row in body:
        try:
            amount_cell = row[amt_col] if amt_col is not None else row[-1]
            amount = float(re.sub(r"[^\d.]", "", amount_cell) or "0")
            desc = row[desc_col].strip()
        except (IndexError, ValueError):
            skipped.append(",".join(row))
            continue
        if desc and amount > 0 and _is_discount(desc):
            discount += amount
            continue
        if not desc or amount <= 0 or SKIP.search(desc):
            skipped.append(",".join(row))
            continue
        category = _category(row[cat_col]) if cat_col is not None and cat_col < len(row) else None
        items.append(BillItem(description=desc, amount=amount, category=category))
    return BillLines(items, skipped, round(discount, 2), [])


def parse_bill_file(filename: str, data: bytes) -> BillLines:
    if filename.lower().endswith(".csv"):
        return parse_bill_csv(data.decode("utf-8-sig"))
    pages, warnings = file_text(filename, data)
    lines = parse_bill_text("\n".join(pages))
    return lines._replace(warnings=warnings)
