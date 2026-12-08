"""Plain-text policy documents (schedule, endorsement, renewal) and the before/after comparisons they show.

Values are shown the way the customer entered them: money in rupees, choices by their label, dates as 01 Dec 2026.
"""

from datetime import date
from typing import Any

from app.models import CustomerPolicy, FieldChange, FieldSpec, Pricing, Product, SumLine
from app.money import inr

# Details that are not on the proposal form but are recorded when a change is made.
EXTRA_LABELS = {
    "vacant_days": "Days the house is empty (declared)",
    "business_equipment": "Business equipment",
    "clients_visit": "Clients visit the house",
    "monthly_rent": "Monthly rent",
    "hobby": "Hazardous activity",
    "country": "Country of residence",
    "cng_kit_endorsed": "Kit recorded on the RC",
}
HIDDEN = {"vehicle"}
MONEY_EXTRAS = {"business_equipment", "monthly_rent"}


def _fields(product: Product) -> dict[str, FieldSpec]:
    return {f.key: f for f in product.risk_fields}


def show(spec: FieldSpec | None, key: str, value: Any) -> str:
    """A detail as the customer would read it."""
    if value is None or value == "":
        return "-"
    kind = spec.kind if spec else ("money" if key in MONEY_EXTRAS else None)
    if isinstance(value, bool) or kind == "bool":
        return "Yes" if value else "No"
    if kind == "money":
        return inr(float(value))
    if kind == "select" and spec:
        return next((o.label for o in spec.options if o.value == str(value)), str(value))
    if kind == "date" or isinstance(value, date):
        d = value if isinstance(value, date) else date.fromisoformat(str(value))
        return f"{d:%d %b %Y}"
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    if key.startswith("year"):
        return str(value)
    if isinstance(value, (int, float)):
        return f"{value:,}"
    return str(value)


def label_of(product: Product, key: str) -> str:
    spec = _fields(product).get(key)
    return spec.label if spec else EXTRA_LABELS.get(key, key.replace("_", " ").capitalize())


def amount(line: SumLine) -> str:
    if line.unit == "usd":
        return f"USD {line.amount:,.0f}"
    if line.unit == "days":
        return f"{line.amount:,.0f} days"
    return inr(line.amount)


def addon_names(product: Product, keys: list[str]) -> str:
    names = [a.name for a in product.addons if a.key in keys]
    return ", ".join(names) if names else "none"


def risk_changes(before_product: Product, before: dict, after_product: Product, after: dict) -> list[FieldChange]:
    out = []
    specs = {**_fields(before_product), **_fields(after_product)}
    asked = set(_fields(before_product)) | set(EXTRA_LABELS)  # a default the customer never gave is shown as "-"
    order = [f.key for f in after_product.risk_fields] + [k for k in {**before, **after} if k not in specs]
    for key in dict.fromkeys(order):
        if key in HIDDEN:
            continue
        old, new = (before.get(key) if key in asked else None), after.get(key)
        if _same(old, new):
            continue
        spec = specs.get(key)
        out.append(FieldChange(label=spec.label if spec else EXTRA_LABELS.get(key, key.replace("_", " ").capitalize()),
                               before=show(spec, key, old), after=show(spec, key, new)))
    return out


def _same(a: Any, b: Any) -> bool:
    if a in (None, "", 0, False) and b in (None, "", 0, False):
        return True
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return abs(a - b) < 0.005
    return a == b


def cover_changes(before_product: Product, before: Pricing, after_product: Product, after: Pricing) -> list[FieldChange]:
    out = []
    old = {s.label: s for s in before.sums}
    new = {s.label: s for s in after.sums}
    for label in dict.fromkeys([*new, *old]):
        a, b = old.get(label), new.get(label)
        if a and b and abs(a.amount - b.amount) < 0.5:
            continue
        out.append(FieldChange(label=label, before=amount(a) if a else "not covered",
                               after=amount(b) if b else "not covered"))
    a_add = before.cover.get("addons", [])
    b_add = after.cover.get("addons", [])
    if sorted(a_add) != sorted(b_add) or before_product.id != after_product.id:
        out.append(FieldChange(label="Add-ons", before=addon_names(before_product, a_add),
                               after=addon_names(after_product, b_add)))
    return out


# ---------------------------------------------------------------- documents

FOOTER = "This is a demonstration document from a fictional insurer. It is not an insurance contract."


def _details(product: Product, risk: dict) -> list[str]:
    lines = []
    for spec in product.risk_fields:
        value = risk.get(spec.key)
        if spec.optional and value in (None, "", 0):
            continue
        lines.append(f"  {spec.label}: {show(spec, spec.key, value)}")
    for key, label in EXTRA_LABELS.items():
        if key in risk and key not in _fields(product) and risk[key] not in (None, "", 0, False) \
                and key != "cng_kit_endorsed":
            lines.append(f"  {label}: {show(None, key, risk[key])}")
    return lines


def _premium(pricing: Pricing) -> list[str]:
    lines = [f"  {s.name}: {inr(s.amount)} so far ({s.detail})" if s.detail else f"  {s.name}: {inr(s.amount)} so far"
             for s in pricing.steps]
    lines.append(f"  Total for the period: {inr(pricing.total)}"
                 + (f" (premium {inr(pricing.net)} + GST {inr(pricing.gst)})" if pricing.gst else " (no GST)"))
    return lines


def schedule(product: Product, policy: CustomerPolicy, pricing: Pricing, title: str = "POLICY SCHEDULE",
             extra: list[str] | None = None) -> str:
    lines = [product.insurer.upper(), title, "",
             f"Policy number   : {policy.number}",
             f"Product         : {product.name}",
             f"Policyholder    : {policy.holder}",
             f"Period          : {pricing.period_start:%d %b %Y} to {pricing.period_end:%d %b %Y} (both days included)",
             f"Customer since  : {policy.inception:%d %b %Y}", "",
             "WHAT IS COVERED"]
    lines += [f"  {s.label}: {amount(s)}" + (f" ({s.note})" if s.note else "") for s in pricing.sums]
    lines += ["", "ADD-ONS"]
    keys = pricing.cover.get("addons", [])
    lines += [f"  {a.name}: {a.what}" for a in product.addons if a.key in keys] or ["  none"]
    lines += ["", "DETAILS YOU GAVE US"] + _details(product, policy.risk)
    lines += ["", "PREMIUM"] + _premium(pricing)
    if extra:
        lines += [""] + extra
    if policy.conditions:
        lines += ["", "CONDITIONS"] + [f"  - {c}" for c in policy.conditions]
    if product.exclusions:
        lines += ["", "MAIN EXCLUSIONS"] + [f"  - {e}" for e in product.exclusions]
    if product.events:
        lines += ["", "Tell us when your life changes, for example: "
                  + "; ".join(e.title.lower() for e in product.events[:4]) + "."]
    return "\n".join(lines + ["", FOOTER])


def endorsement(product: Product, policy: CustomerPolicy, number: str, title: str, on: date,
                details: list[FieldChange], cover: list[FieldChange], before: Pricing, after: Pricing,
                payable_note: str, decision: str, conditions: list[str], new_holder: str, new_product: Product) -> str:
    lines = [product.insurer.upper(), f"ENDORSEMENT {number}", "",
             f"Policy          : {policy.number} ({product.name})",
             f"Policyholder    : {policy.holder}" + (f", transferred to {new_holder}" if new_holder != policy.holder
                                                     else ""),
             f"Change          : {title}",
             f"Takes effect on : {on:%d %b %Y}"]
    if new_product.id != product.id:
        lines.append(f"Converted to    : {new_product.name}")
    if details:
        lines += ["", "WHAT CHANGED IN THE DETAILS"] + [f"  {c.label}: {c.before} -> {c.after}" for c in details]
    if cover:
        lines += ["", "WHAT CHANGED IN THE COVER"] + [f"  {c.label}: {c.before} -> {c.after}" for c in cover]
    lines += ["", "PREMIUM", f"  For the whole period: {inr(before.total)} -> {inr(after.total)}", f"  {payable_note}",
              "", "DECISION", f"  {decision}"]
    if conditions:
        lines += ["", "CONDITIONS ADDED"] + [f"  - {c}" for c in conditions]
    lines += ["", "All other terms of the policy are unchanged.", "", FOOTER]
    return "\n".join(lines)
