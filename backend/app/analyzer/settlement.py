"""Settlement audit: check every deduction in an insurer's settlement against the bill and the policy.

The claim engine works out, line by line, what the policy allows to be cut (room-rent limit, proportionate
deduction, IRDAI List I-IV items, ICU limit, sub-limit, deductible, co-pay, cover left). Each deduction the
insurer listed is matched to the bill lines it is about and compared with that allowance:

- more than the policy allows  -> likely wrong (the excess)
- a reason the engine cannot check (reasonable and customary, "not related", tariff) -> the insurer must justify it
- no reason, or money missing from the listed deductions -> the insurer must explain it

This is guidance for asking the insurer to re-settle, not legal advice.
"""

import re
from dataclasses import dataclass, field

from app.analyzer.reasons import REASONS
from app.engine.calculator import ASSOCIATE, calculate_claim, rupees
from app.engine.classifier import normalize
from app.models import (
    AnalysisResult,
    BillCategory,
    ClaimResult,
    DeductionCheck,
    Finding,
    ItemResult,
    Note,
    ParsedSettlement,
    SettlementAudit,
    SettlementAuditInput,
    SettlementDeduction,
)
from app.precedents.store import search

# ---------------------------------------------------------------- reading the settlement letter

DATE = re.compile(r"\b\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}\b")
PERCENT = re.compile(r"\d+(?:\.\d+)?\s*(?:%|per\s*cent)", re.I)
NUMBERING = re.compile(r"^\s*(?:\(?\d{1,2}[.)]|[-*•])\s+")
AMOUNT = re.compile(
    r"(?<![\w/.-])(?:(?:rs\.?|inr|₹)\s*)?"
    r"(\d{1,3}(?:,\d{2,3})+(?:\.\d{1,2})?|\d{3,}(?:\.\d{1,2})?|\d+\.\d{1,2})"
    r"(?:\s*/-)?(?![\w/-])"
    r"|(?:rs\.?|inr|₹)\s*(\d+)\b",
    re.I,
)
CELL_AMOUNT = re.compile(r"^\s*(?:rs\.?|inr|₹)?\s*(\d[\d,]*(?:\.\d{1,2})?)\s*(?:/-)?\s*$", re.I)
CLAIMED = re.compile(r"\b(?:claimed|claim amount|amount claimed|bill(?:ed)? amount|total bill|gross (?:bill|amount)"
                     r"|amount billed|total claim)\b", re.I)
PAID = re.compile(r"\b(?:approved|settled|sanctioned|admitted|authori[sz]ed|paid|payable|net amount)\b", re.I)
NOT_PAID = re.compile(r"\b(?:advance|deposit|by (?:the )?patient|you (?:have )?paid|co-?pay|deduct|disallow)", re.I)
DEDUCTION_WORDS = re.compile(r"deduct|disallow|not payable|non[- ]?payable|inadmissible|not admissible|less:", re.I)
TOTAL = re.compile(r"\btotal\b", re.I)
CLAIM_NO = re.compile(r"\bclaim\s*(?:no|number|id)\.?\s*[:#-]?\s*([A-Z0-9][A-Z0-9/-]{3,})", re.I)
HEADER_WORDS = {
    "description": re.compile(r"particular|description|item|head|service|nature", re.I),
    "billed": re.compile(r"bill|claim(?:ed)?|gross|charged", re.I),
    "deducted": re.compile(r"deduct|disallow|not payable|non[- ]?payable|inadmissible", re.I),
    "reason": re.compile(r"reason|remark|comment|ground|why|basis", re.I),
}


def _amounts(line: str) -> list[float]:
    clean = PERCENT.sub(" ", DATE.sub(" ", NUMBERING.sub("", line)))
    out = []
    for m in AMOUNT.finditer(clean):
        value = float((m.group(1) or m.group(2)).replace(",", ""))
        if value > 0:
            out.append(value)
    return out


def _cells(line: str) -> list[str]:
    if "|" in line:
        cells = line.split("|")
    elif "\t" in line:
        cells = line.split("\t")
    else:
        cells = re.split(r"\s{2,}", line)
    return [c.strip() for c in cells if c.strip()]


def _cell_amount(cell: str) -> float | None:
    m = CELL_AMOUNT.match(cell)
    return float(m.group(1).replace(",", "")) if m else None


def _header_map(cells: list[str]) -> dict[str, int] | None:
    found: dict[str, int] = {}
    for i, c in enumerate(cells):
        for key, pattern in HEADER_WORDS.items():
            if key not in found and pattern.search(c):
                found[key] = i
                break
    return found if "deducted" in found and len(cells) >= 3 else None


def _row(line: str, header: dict[str, int] | None) -> SettlementDeduction | None:
    body = NUMBERING.sub("", line).strip()
    cells = _cells(body)
    if len(cells) >= 2:
        if header and len(cells) == max(header.values()) + 1:
            def cell(key: str) -> str:
                return cells[header[key]] if key in header else ""
            amount = _cell_amount(cell("deducted"))
            if amount:
                return SettlementDeduction(description=cell("description") or cells[0], billed=_cell_amount(cell("billed")),
                                           amount=amount, reason=cell("reason"))
        nums = [(i, _cell_amount(c)) for i, c in enumerate(cells)]
        amounts = [(i, v) for i, v in nums if v is not None]
        texts = [(i, c) for i, c in enumerate(cells) if _cell_amount(c) is None]
        if amounts and texts:
            desc = texts[0][1]
            last_amount = amounts[-1][0]
            reason = " ".join(c for i, c in texts[1:] if i > last_amount) or " ".join(c for _, c in texts[1:])
            values = [v for _, v in amounts]
            billed = None
            if len(values) == 1:
                amount = values[0]
            elif len(values) == 2:
                billed, amount = values
            else:
                billed = values[0]
                amount = values[-1] if abs(values[0] - values[1] - values[-1]) < 1 else values[1]
            if amount > 0:
                return SettlementDeduction(description=desc.rstrip(":- "), billed=billed, amount=amount, reason=reason)
    # Free text: "Non-payable items (gloves, admission kit): Rs. 2,200"
    m = None
    for m in AMOUNT.finditer(PERCENT.sub(" ", DATE.sub(" ", body))):
        break
    if not m:
        return None
    clean = PERCENT.sub(" ", DATE.sub(" ", body))
    desc = clean[: m.start()].strip(" :-–(") or body
    after = clean[m.end():].strip(" :-–)(.")
    amount = float((m.group(1) or m.group(2)).replace(",", ""))
    if amount <= 0 or not re.search(r"[A-Za-z]{3,}", desc + after):
        return None
    return SettlementDeduction(description=desc, amount=amount, reason=after or desc)


def parse_settlement(text: str) -> ParsedSettlement:
    """Claimed amount, amount paid and the deduction lines from a settlement letter or deduction sheet."""
    claimed = paid = None
    claim_no = ""
    deductions: list[SettlementDeduction] = []
    skipped: list[str] = []
    in_table = False
    header: dict[str, int] | None = None
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if not claim_no and (m := CLAIM_NO.search(line)):
            claim_no = m.group(1)
        amounts = _amounts(line)
        if not amounts:
            cells = _cells(line)
            if (h := _header_map(cells)) is not None:
                header, in_table = h, True
            elif DEDUCTION_WORDS.search(line):
                in_table = True
            continue
        is_deduction_line = bool(DEDUCTION_WORDS.search(line))
        if CLAIMED.search(line) and not is_deduction_line and len(_cells(line)) <= 2:
            claimed = amounts[-1]
            continue
        if PAID.search(line) and not NOT_PAID.search(line) and not is_deduction_line and len(_cells(line)) <= 2:
            paid = amounts[-1]
            continue
        if TOTAL.search(line):
            skipped.append(line)
            continue
        if in_table or is_deduction_line:
            row = _row(line, header)
            if row:
                deductions.append(row)
                continue
        skipped.append(line)
    warnings = []
    if not deductions:
        warnings.append("No deduction lines were found. Add them from the letter by hand: item, amount and reason.")
    if paid is None:
        warnings.append("The amount paid was not found. Enter it by hand.")
    return ParsedSettlement(claimed_amount=claimed, paid_amount=paid, claim_number=claim_no, deductions=deductions,
                            skipped=skipped, warnings=warnings)


# ---------------------------------------------------------------- judging each deduction

VAGUE = re.compile(r"^\W*(?:as per (?:the )?(?:policy )?(?:terms|t\s*&\s*c|conditions|norms|rules)(?: and conditions)?"
                   r"|not admissible|inadmissible|disallowed|deduct(?:ed|ion)?|others?|misc(?:ellaneous)?\.?|na|n/a|-)?\W*$",
                   re.I)
CODE_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("copay", re.compile(r"co-?pay", re.I)),
    ("deductible", re.compile(r"\bdeductible\b", re.I)),
    ("si_limit", re.compile(r"sum insured.*(?:exhaust|balance|limit|available)|(?:exhaust|balance).*sum insured", re.I)),
    ("sub_limit", REASONS["sub_limit"][1]),
    ("proportionate", re.compile(r"proportion", re.I)),
    ("icu", re.compile(r"\bicu (?:rent |charges? )?(?:limit|capp|eligib|exceed|above)", re.I)),
    ("room_rent", re.compile(r"room (?:rent|tariff|category|charges?).*(?:limit|exceed|above|excess|eligib|capp)"
                             r"|eligible room|excess room", re.I)),
    ("reasonable_customary", REASONS["reasonable_customary"][1]),
    ("tariff", re.compile(r"tariff|package|\bmou\b|agreed rate|ppn|network rate|excess (?:charg|billing|rate)", re.I)),
    ("not_related", re.compile(r"not related|unrelated|not pertaining|not relevant|not part of (?:the )?treatment", re.I)),
    ("non_payable", REASONS["non_payable"][1]),
    ("discount", re.compile(r"discount|concession", re.I)),
    ("documents", REASONS["documents"][1]),
    ("late_intimation", REASONS["late_intimation"][1]),
    ("waiting_period", REASONS["waiting_period"][1]),
    ("pre_existing_non_disclosure", REASONS["pre_existing_non_disclosure"][1]),
    ("not_requiring_hospitalisation", REASONS["not_requiring_hospitalisation"][1]),
    ("exclusion", REASONS["exclusion"][1]),
]
LABELS = {
    "copay": "Co-pay", "deductible": "Deductible", "si_limit": "Sum insured used up", "sub_limit": "Sub-limit",
    "icu": "ICU limit", "proportionate": "Proportionate deduction", "room_rent": "Room-rent limit",
    "reasonable_customary": "Reasonable and customary charges", "tariff": "Above the agreed tariff",
    "not_related": "Said to be unrelated to the treatment", "non_payable": "Non-payable item",
    "discount": "Hospital discount", "documents": "Documents", "late_intimation": "Late intimation",
    "waiting_period": "Waiting period", "pre_existing_non_disclosure": "Pre-existing disease",
    "not_requiring_hospitalisation": "Treatment did not need admission", "exclusion": "Policy exclusion",
    "no_reason": "No reason given", "unknown": "Reason not recognised",
}
# Line-level cuts the engine works out, by the reason text it records on each line.
ENGINE_KIND = [("list", "IRDAI List"), ("room_rent", "Room rent above"), ("proportionate", "Proportionate cut"),
               ("icu", "ICU limit")]
CODE_KIND = {"non_payable": "list", "room_rent": "room_rent", "proportionate": "proportionate", "icu": "icu"}
CLAIM_STEP = {"copay": "Co-pay", "deductible": "Deductible", "si_limit": "Sum insured limit", "sub_limit": "Sub-limit"}
EXEMPT = {BillCategory.pharmacy, BillCategory.diagnostics, BillCategory.implants, BillCategory.icu,
          BillCategory.consumables}
TO_REASON = {"proportionate": "proportionate_deduction", "room_rent": "proportionate_deduction",
             "non_payable": "non_payable", "reasonable_customary": "reasonable_customary", "sub_limit": "sub_limit",
             "documents": "documents", "late_intimation": "late_intimation", "waiting_period": "waiting_period",
             "pre_existing_non_disclosure": "pre_existing_non_disclosure", "exclusion": "exclusion",
             "not_requiring_hospitalisation": "not_requiring_hospitalisation"}


def classify(text: str) -> str:
    if VAGUE.match(text):
        return "no_reason"
    for code, pattern in CODE_PATTERNS:
        if pattern.search(text):
            return code
    return "unknown"


FILLER = {"the", "and", "of", "for", "on", "in", "rs", "inr", "per", "day", "days", "items", "item", "as", "to", "an",
          "is", "at", "by", "with", "not", "all", "including", "due", "deduction", "deducted", "amount", "bill", "billed",
          "total", "charges", "charge", "charged", "other", "towards", "under", "than", "more", "less", "was", "were"}


def _words(text: str) -> set[str]:
    return {w for w in normalize(text).split() if len(w) >= 2 and w not in FILLER and not w.isdigit()}


def match_lines(text: str, items: list[ItemResult], whole_row: bool) -> list[int]:
    """Bill lines a deduction is about. A table row names one line; free text may name several."""
    low = normalize(text)
    for i, it in enumerate(items):
        if normalize(it.description) == low:
            return [i]
    words = _words(text)
    if not words:
        return []
    scored = []
    for i, it in enumerate(items):
        item_words = _words(it.description)
        hits = len(words & item_words)
        if item_words and hits:
            scored.append((hits / len(item_words), hits / len(words), i))
    if whole_row:
        # The row's description is mostly the name of one bill line.
        best = max(scored, default=(0.0, 0.0, -1))
        return [best[2]] if best[0] >= 0.5 and best[1] >= 0.5 else []
    return [i for item_share, _, i in scored if item_share >= 0.5]


def _engine_kind(item: ItemResult) -> str | None:
    for kind, prefix in ENGINE_KIND:
        if any(r.startswith(prefix) for r in item.reasons):
            return kind
    return None


@dataclass
class _Pool:
    """What the policy allows to be cut, still unclaimed by the insurer's listed deductions."""

    lines: list[dict[str, float]]
    claim: dict[str, float] = field(default_factory=dict)

    @classmethod
    def from_result(cls, r: ClaimResult) -> "_Pool":
        lines = []
        for it in r.items:
            kind = _engine_kind(it)
            lines.append({kind: it.deducted} if kind and it.deducted > 0 else {})
        claim = {code: sum(s.deducted for s in r.steps if s.name.startswith(name)) for code, name in CLAIM_STEP.items()}
        return cls(lines=lines, claim=claim)

    def take_lines(self, kinds: tuple[str, ...], idx: list[int], amount: float) -> float:
        """Use up to `amount` of the allowance on these lines; returns how much the policy allows."""
        allowed = 0.0
        for i in idx:
            for k in kinds:
                take = min(self.lines[i].get(k, 0.0), amount - allowed)
                if take > 0:
                    self.lines[i][k] -= take
                    allowed += take
        return allowed

    def take_claim(self, code: str, amount: float) -> float:
        take = min(self.claim.get(code, 0.0), amount)
        self.claim[code] = self.claim.get(code, 0.0) - take
        return take


def _tolerance(amount: float) -> float:
    return max(10.0, amount * 0.01)


@dataclass
class _Ctx:
    inp: SettlementAuditInput
    result: ClaimResult
    pool: _Pool
    copay_factor: float


def _check(d: SettlementDeduction, ctx: _Ctx) -> DeductionCheck:
    terms, claim, items = ctx.inp.terms, ctx.inp.claim, ctx.result.items
    text = f"{d.reason} {d.description}".strip()
    code = classify(d.reason) if d.reason.strip() else "no_reason"
    if code in ("no_reason", "unknown") and d.reason.strip() and classify(d.description) not in ("no_reason", "unknown"):
        code = classify(d.description)
    whole_row = bool(d.description) and bool(match_lines(d.description, items, True))
    idx = match_lines(d.description, items, True) if whole_row else match_lines(text, items, False)
    names = [items[i].description for i in idx]
    label = LABELS[code]

    def out(verdict: str, explanation: str, what: str, rule_ids: list[str], allowed: float | None = None,
            at_stake: float = 0.0, line_level: bool = True) -> DeductionCheck:
        factor = ctx.copay_factor if line_level else 1.0
        return DeductionCheck(description=d.description or label, reason=d.reason, amount=d.amount, lines=names,
                              code=code, label=label, verdict=verdict, allowed=allowed,
                              at_stake=round(at_stake * factor, 2) if verdict in ("likely_wrong", "questionable") else 0,
                              explanation=explanation, what_to_do=what, rule_ids=rule_ids)

    if code in CODE_KIND:
        # Insurers mix up "room rent" and "proportionate" wording, so either allowance counts for either.
        kinds = ("room_rent", "proportionate") if code in ("proportionate", "room_rent") else (CODE_KIND[code],)
        if whole_row:
            scope = idx
        elif code in ("proportionate", "room_rent") or not idx:
            scope = list(range(len(items)))  # "proportionate deduction on all charges": compare with the whole cut
        else:
            scope = idx
        allowed = ctx.pool.take_lines(kinds, scope, d.amount)
        excess = d.amount - allowed
        if excess <= _tolerance(d.amount):
            return out("valid", _valid_text(code, idx, items, terms), _valid_action(code, idx, items), _ids(code), allowed)
        return out("likely_wrong", _wrong_text(code, idx, items, terms, claim, allowed, excess, whole_row),
                   _wrong_action(code), _ids(code, idx, items), allowed, excess)

    if code in CLAIM_STEP:
        allowed = ctx.pool.take_claim(code, d.amount)
        excess = d.amount - allowed
        if excess <= _tolerance(d.amount):
            return out("valid", f"Matches your policy's {label.lower()} on this claim ({rupees(allowed)}).",
                       "Nothing to challenge here.", [], allowed, line_level=False)
        reason = {
            "copay": (f"Your policy's co-pay works out to {rupees(allowed)} on this claim."
                      if terms.copay_percent else "Your policy terms show no co-pay."),
            "deductible": (f"Your policy's deductible left is {rupees(allowed)}." if terms.deductible
                           else "Your policy terms show no deductible."),
            "sub_limit": (f"Your policy's sub-limit allows a cut of {rupees(allowed)} here." if allowed
                          else "Your policy terms show no sub-limit for this treatment."),
            "si_limit": (f"By the cover you entered, only {rupees(allowed)} should be cut for cover used up." if allowed
                         else "By the cover you entered, enough sum insured was left for this claim."),
        }[code]
        verdict = "likely_wrong" if code in ("copay", "deductible") else "questionable"
        return out(verdict, f"{reason} The insurer cut {rupees(d.amount)}, {rupees(excess)} more.",
                   "Ask the insurer to show the calculation and the policy clause, and to pay the difference.",
                   ["REASONS-01"], allowed, excess, line_level=False)

    if code == "reasonable_customary":
        return out("questionable",
                   "IRDAI's standard definition makes reasonable and customary charges the hospital's own standard "
                   "charges, in line with what is usual in the area. A cut needs evidence: the insurer has to show "
                   "what comparable hospitals charge.",
                   "Ask in writing for the comparison data (hospitals, dates and rates) behind the cut. If the hospital "
                   "is in the insurer's network, its agreed tariff already sets the rates: ask why it is not used.",
                   ["RC-DEF", "REASONS-01"], None, d.amount)
    if code == "tariff":
        return out("questionable",
                   "The cut says the hospital charged above its agreed (network) tariff. That is a matter between the "
                   "insurer and the hospital, which agreed the rates.",
                   "Ask the hospital to waive the excess, since it agreed the tariff with the insurer, and ask the "
                   "insurer for the tariff it applied.", ["REASONS-01"], None, d.amount)
    if code == "not_related":
        return out("questionable",
                   "The insurer says this item was not part of the treatment. The treating doctor is best placed to "
                   "say why it was needed.",
                   "Get a short note from the treating doctor explaining why the item was needed, and ask the insurer "
                   "for its medical opinion in writing.", ["REASONS-01"], None, d.amount)
    if code == "documents":
        return out("likely_wrong",
                   "IRDAI's rules say no claim, or part of one, may be refused for want of documents; insurers and "
                   "TPAs should get them from the hospital.",
                   "Reply listing the documents already given and ask the insurer to collect anything else from the "
                   "hospital.", ["DOCS-01"], None, d.amount)
    if code == "late_intimation":
        return out("likely_wrong", "Genuine claims must not be cut only because they were reported late.",
                   "Explain the reason for the delay and ask for this amount to be paid on merit.", ["DELAY-01"], None,
                   d.amount)
    if code == "discount":
        given = claim.hospital_discount
        if given and abs(d.amount - given) <= _tolerance(d.amount):
            return out("valid", "This is the hospital's own discount: neither you nor the insurer pays it.",
                       "Nothing to challenge here.", [], given, line_level=False)
        return out("questionable",
                   f"The bill you entered shows a hospital discount of {rupees(given)}, not {rupees(d.amount)}.",
                   "Check the final bill and ask the insurer which discount it took off.", [], given,
                   max(0.0, d.amount - given), line_level=False)
    if code in ("waiting_period", "pre_existing_non_disclosure", "exclusion", "not_requiring_hospitalisation"):
        return out("not_sure",
                   f"This cut relies on '{label.lower()}'. It depends on the illness and dates, not on the bill.",
                   "Check it in Policy rules (Can I claim?) and in the Claim rejected tab, which judges these reasons.",
                   [], None, 0)
    if code == "no_reason":
        return out("questionable",
                   "No specific reason or policy clause is given for this deduction. The insurer must say why and "
                   "name the policy condition it relies on.",
                   "Ask for the reason and the clause in writing, and for the amount back if none is given.",
                   ["REASONS-01"], None, d.amount)
    return out("questionable", f"The reason given ('{d.reason or d.description}') could not be checked against your "
               "policy. The insurer must name the policy condition it relies on.",
               "Ask for the clause and the calculation in writing.", ["REASONS-01"], None, d.amount)


def _ids(code: str, idx: list[int] | None = None, items: list[ItemResult] | None = None) -> list[str]:
    if code == "non_payable":
        return ["LIST-01"]
    if code in ("proportionate", "room_rent"):
        ids = ["PROP-01"]
        if idx and items and any(items[i].category == BillCategory.icu for i in idx):
            ids.append("PROP-02")
        return ids
    if code == "icu":
        return ["PROP-02"]
    return []


def _valid_text(code: str, idx: list[int], items: list[ItemResult], terms) -> str:
    if code == "non_payable" and idx:
        optional = [items[i].description for i in idx if items[i].irdai_list == "I"]
        inside = [items[i].description for i in idx if items[i].irdai_list in ("II", "III", "IV")]
        parts = []
        if optional:
            parts.append(f"{', '.join(optional)}: optional items on IRDAI List I, not covered without a consumables add-on.")
        if inside:
            parts.append(f"{', '.join(inside)}: IRDAI Lists II-IV say these belong inside room, procedure or treatment "
                         "charges, so the insurer does not pay them separately.")
        return " ".join(parts) or "Matches the items IRDAI's lists allow insurers to leave out."
    if code == "non_payable":
        return "Matches the items IRDAI's lists allow insurers to leave out."
    if code == "room_rent":
        return "Matches your policy's room-rent limit."
    if code == "proportionate":
        return ("Matches the proportionate deduction your policy allows: only nursing, doctor and OT charges, at the "
                "ratio of your room limit to the room you chose.")
    return "Matches your policy's ICU limit."


def _valid_action(code: str, idx: list[int], items: list[ItemResult]) -> str:
    if code == "non_payable" and any(items[i].irdai_list in ("II", "III", "IV") for i in idx):
        return "The hospital should not bill these separately. Ask the hospital to remove them from your bill."
    return "Nothing to challenge here."


def _wrong_text(code: str, idx: list[int], items: list[ItemResult], terms, claim, allowed: float, excess: float,
                whole_row: bool) -> str:
    head = (f"Your policy allows {rupees(allowed)} to be cut here; the insurer cut {rupees(allowed + excess)}." if allowed
            else f"Your policy allows no cut here; the insurer cut {rupees(excess)}.")
    if code in ("proportionate", "room_rent"):
        if terms.room_rent_waiver:
            return f"{head} You have a room-rent waiver, so there is no room-rent limit and no proportionate cut."
        if terms.room_rent.kind == "none":
            return f"{head} Your policy has no room-rent limit, so no proportionate cut applies."
        exempt = [items[i].description for i in idx if items[i].category in EXEMPT]
        if exempt:
            return (f"{head} The cut includes {', '.join(exempt)}. IRDAI's norms allow the proportionate cut only on "
                    "associate expenses (nursing, doctor and OT charges), never on medicines, tests, implants, "
                    "consumables or ICU.")
        if code == "proportionate" and not claim.hospital_differential_billing:
            return (f"{head} You said the hospital does not charge differently by room category; then no proportionate "
                    "cut applies.")
        if not whole_row:
            return (f"{head} The proportionate cut seems to be applied to more than the nursing, doctor and OT "
                    "charges it is allowed on.")
        return head
    if code == "non_payable":
        named = [items[i] for i in idx]
        payable = [it.description for it in named if it.irdai_list is None]
        if payable:
            return (f"{head} {', '.join(payable)} is not on IRDAI's lists of items insurers may leave out. Medicines, "
                    "implants and consumables used in the treatment are payable unless the policy excludes them by name.")
        if terms.consumables_cover and any(it.irdai_list == "I" for it in named):
            return f"{head} Your consumables add-on covers IRDAI List I items."
        return f"{head} More was cut than the items IRDAI's lists allow insurers to leave out."
    return head


def _wrong_action(code: str) -> str:
    if code in ("proportionate", "room_rent"):
        return "Ask for the line-by-line calculation and for the excess cut to be paid back."
    if code == "non_payable":
        return "Ask the insurer to name the exclusion that covers these items, or pay them."
    return "Ask the insurer for its calculation and the policy clause, and for the difference to be paid."


def audit_settlement(inp: SettlementAuditInput) -> SettlementAudit:
    result = calculate_claim(inp.terms, inp.claim)
    copay_factor = 1.0
    if any(s.name == "Co-pay" for s in result.steps) and inp.terms.copay_percent:
        copay_factor = 1 - inp.terms.copay_percent / 100
    ctx = _Ctx(inp=inp, result=result, pool=_Pool.from_result(result), copay_factor=copay_factor)
    checks = [_check(d, ctx) for d in inp.deductions if d.amount > 0]

    billed = result.total_billed
    claimed = inp.claimed_amount if inp.claimed_amount is not None else billed
    paid = inp.paid_amount
    listed = round(sum(c.amount for c in checks), 2)
    unexplained = round(claimed - result.hospital_discount - paid - listed, 2)
    notes: list[Note] = []
    gap_tolerance = max(50.0, claimed * 0.002)
    if unexplained > gap_tolerance:
        leftover = sum(max(0.0, v) for v in ctx.pool.claim.values())
        not_listed = max(0.0, unexplained - leftover)
        if not_listed > gap_tolerance:
            checks.append(DeductionCheck(
                description="Deductions not explained", reason="", amount=unexplained, lines=[], code="unexplained",
                label="Not explained", verdict="questionable", allowed=round(leftover, 2), at_stake=round(not_listed, 2),
                explanation=(f"Claimed {rupees(claimed)}"
                             + (f", less the hospital's discount of {rupees(result.hospital_discount)}" if result.hospital_discount else "")
                             + f", less the listed deductions of {rupees(listed)}, leaves {rupees(claimed - result.hospital_discount - listed)}; "
                             f"the insurer paid {rupees(paid)}. {rupees(unexplained)} is not explained"
                             + (f" (your policy's co-pay, deductible or limits account for {rupees(leftover)})" if leftover else "")
                             + "."),
                what_to_do="Ask for the full item-wise deduction sheet with a reason for every rupee.",
                rule_ids=["REASONS-01"]))
        else:
            notes.append(Note(level="info", text=(
                f"{rupees(unexplained)} was deducted without a listed line; it matches your policy's co-pay, deductible or "
                "limits for this claim.")))
    elif unexplained < -gap_tolerance:
        notes.append(Note(level="warn", text=(
            f"The listed deductions ({rupees(listed)}) add up to more than the difference between the amount claimed "
            f"and the amount paid ({rupees(claimed - paid)}). Check the amounts you entered.")))
    if inp.claimed_amount is not None and abs(inp.claimed_amount - billed) > _tolerance(billed):
        notes.append(Note(level="warn", text=(
            f"The claimed amount ({rupees(inp.claimed_amount)}) differs from the bill lines entered ({rupees(billed)}). "
            "Add any missing bill lines so every deduction can be checked.")))
    if result.blocked:
        notes.append(Note(level="warn", text=(
            "By the policy terms and dates you entered, this claim would be blocked by a waiting period or missing cover. "
            "Check the policy dates and the illness details.")))
    if copay_factor < 1:
        notes.append(Note(level="info", text=(
            f"Amounts to ask back are after your {inp.terms.copay_percent:g}% co-pay, which also applies to anything "
            "paid back.")))

    likely = round(sum(c.at_stake for c in checks if c.verdict == "likely_wrong"), 2)
    questionable = round(sum(c.at_stake for c in checks if c.verdict == "questionable"), 2)
    expected = result.insurer_pays
    shortfall = round(max(0.0, expected - paid), 2)
    wrong_n = sum(c.verdict == "likely_wrong" for c in checks)
    ask_n = sum(c.verdict == "questionable" for c in checks)
    summary = f"By your policy, about {rupees(expected)} should be paid; the insurer paid {rupees(paid)}."
    if wrong_n or ask_n:
        parts = []
        if wrong_n:
            parts.append(f"{wrong_n} deduction(s) look wrong ({rupees(likely)})")
        if ask_n:
            parts.append(f"{ask_n} need the insurer to justify them ({rupees(questionable)})")
        summary += " " + " and ".join(parts) + "."
    elif paid + _tolerance(expected) >= expected:
        summary += " Every deduction matches your policy."

    analysis = _analysis(checks, summary)
    return SettlementAudit(expected=result, claimed=round(claimed, 2), paid=paid, shortfall=shortfall, listed=listed,
                           unexplained=max(0.0, unexplained), likely_wrong=likely, questionable=questionable,
                           checks=checks, notes=notes, summary=summary, analysis=analysis)


def _analysis(checks: list[DeductionCheck], summary: str) -> AnalysisResult:
    """The audit as findings the complaint drafter understands."""
    findings = []
    for c in checks:
        what = c.description if c.description == c.label else f"{c.description} ({c.label.lower()})"
        explanation = c.explanation
        if c.at_stake:
            explanation += f" Amount to pay back: {rupees(c.at_stake)}."
        findings.append(Finding(reason_code=TO_REASON.get(c.code, c.code), reason_label=f"{what}: {rupees(c.amount)} deducted",
                                evidence=c.reason, verdict=c.verdict, explanation=explanation, what_to_do=c.what_to_do,
                                rule_ids=c.rule_ids))
    verdicts = {c.verdict for c in checks}
    strength = ("strong" if "likely_wrong" in verdicts else "moderate" if "questionable" in verdicts
                else "weak" if verdicts == {"valid"} else "unclear")
    codes = sorted({TO_REASON[c.code] for c in checks if c.code in TO_REASON and c.verdict != "valid"})
    query = " ".join(f"{c.label} {c.reason}" for c in checks if c.verdict != "valid") or "partial settlement deduction"
    return AnalysisResult(findings=findings, amounts_found=[c.amount for c in checks], clause_cited=False,
                          case_strength=strength, summary=summary, precedents=search(query, codes))
