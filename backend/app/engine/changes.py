"""What happens if I change my policy? (raise or lower the cover, port, add-ons, limits...)

Compares the policy now with the policy after a change, term by term, says whether each
change helps or hurts and which rule applies, and shows what an example claim would be
paid on several dates with and without the change. Raising the sum insured adds a cover
layer whose waiting periods start on the change date (rule SI-ENHANCE); porting and
migration keep the credits earned (rule PORT-01).
"""

from datetime import date, timedelta

from app.engine.calculator import calculate_claim, per_day_limit
from app.engine.cover import cover_layers
from app.engine.dates import add_months
from app.extraction.parsing import inr
from app.models import (
    BillCategory,
    BillItem,
    ChangeInput,
    ChangeResult,
    ChangeScenario,
    ClaimInput,
    ClaimResult,
    Issue,
    LayerStatus,
    Note,
    PayoutPoint,
    PolicyChangeRecord,
    PolicyTerms,
    RoomLimit,
    SiIncrease,
    TermChange,
)
from app.rules import rule_for

VIA_LABEL = {"renewal": "at renewal", "port": "by porting to another insurer",
             "migration": "by moving to another policy of the same insurer", "mid_term": "during the policy year"}


def _fmt(d: date) -> str:
    return d.strftime("%d %b %Y")


def _ids(*groups: str, on: date) -> list[str]:
    out = []
    for g in groups:
        rule = rule_for(g, on)
        if rule:
            out.append(rule.id)
    return out


def room_text(limit: RoomLimit, si: float) -> str:
    if limit.kind == "none":
        return "No limit"
    if limit.kind == "category":
        return limit.category or "Room category"
    value = per_day_limit(limit, si)
    if limit.kind == "percent_of_si":
        return f"{limit.percent:g}% of sum insured ({inr(value)}/day)"
    return f"{inr(value)}/day"


def _room_value(limit: RoomLimit, si: float) -> float:
    if limit.kind == "none":
        return float("inf")
    value = per_day_limit(limit, si)
    return value if value is not None else -1.0


def copay_text(t: PolicyTerms) -> str:
    if t.copay_percent <= 0:
        return "None"
    return f"{t.copay_percent:g}%" + (f" from age {t.copay_min_age}" if t.copay_min_age is not None else " on every claim")


def _months(value: int | None) -> str:
    return "not set" if value is None else f"{value} months"


def apply_change(old: PolicyTerms, new: PolicyTerms, on: date) -> PolicyTerms:
    """The new terms with the cover layers carried over and a raise recorded as a new layer."""
    out = new.model_copy(deep=True)
    out.first_inception_date = old.first_inception_date  # credits carry over (renewal, port, migration)
    layers = [x.model_copy() for x in old.si_increases]
    diff = round(new.sum_insured - old.sum_insured, 2)
    if diff > 0:
        layers.append(SiIncrease(amount=diff, since=on, note="increase"))
    elif diff < 0:
        cut = -diff
        while cut > 0 and layers:  # a lower cover removes the newest additions first
            if layers[-1].amount <= cut:
                cut -= layers.pop().amount
            else:
                layers[-1].amount -= cut
                cut = 0
    out.si_increases = layers
    out.history = list(old.history)
    return out


def compare_terms(old: PolicyTerms, new: PolicyTerms, on: date, via: str) -> list[TermChange]:
    out: list[TermChange] = []

    def add(field: str, label: str, before: str, after: str, effect: str, explanation: str, rule_ids=None):
        out.append(TermChange(field=field, label=label, before=before, after=after, effect=effect,
                              explanation=explanation, rule_ids=rule_ids or []))

    if new.insurer != old.insurer and (new.insurer or old.insurer):
        add("insurer", "Insurer", old.insurer or "-", new.insurer or "-", "neutral",
            "Porting keeps the credits you earned up to your old sum insured." if via == "port" else
            "A different insurer: check that the policy is ported, not bought fresh, or your waiting periods restart.",
            _ids("portability_credits", on=on))

    diff = new.sum_insured - old.sum_insured
    if diff > 0:
        add("sum_insured", "Sum insured", inr(old.sum_insured), inr(new.sum_insured), "better",
            f"{inr(diff)} more cover. Waiting periods start again for the extra {inr(diff)} only, so a claim still inside "
            f"a waiting period can use just the {inr(old.sum_insured)} you had. The insurer may ask medical questions "
            "(underwrite) only about the increase.", _ids("si_enhancement", "health_renewal", on=on))
    elif diff < 0:
        add("sum_insured", "Sum insured", inr(old.sum_insured), inr(new.sum_insured), "worse",
            f"{inr(-diff)} less cover. The credits you earned stay for the cover you keep.", _ids("portability_credits", on=on))

    for field, label in (("room_rent", "Room rent limit"), ("icu_limit", "ICU limit")):
        a, b = getattr(old, field), getattr(new, field)
        if a != b or (field == "room_rent" and diff != 0 and a.kind == "percent_of_si"):
            va, vb = _room_value(a, old.sum_insured), _room_value(b, new.sum_insured)
            if va == vb:
                continue
            effect = "better" if vb > va else "worse"
            add(field, label, room_text(a, old.sum_insured), room_text(b, new.sum_insured), effect,
                ("A higher limit: you can take a better room without cuts." if effect == "better" else
                 "A lower limit: a room above it cuts doctor, nursing and OT charges in proportion, not just the rent.")
                if field == "room_rent" else
                ("More ICU cost is paid per day." if effect == "better" else "Less ICU cost is paid per day."),
                _ids("proportionate_scope", on=on) if field == "room_rent" else [])

    if (old.copay_percent, old.copay_min_age) != (new.copay_percent, new.copay_min_age):
        worse = new.copay_percent > old.copay_percent or (
            new.copay_percent > 0 and (new.copay_min_age or 0) < (old.copay_min_age or 0))
        add("copay", "Co-pay", copay_text(old), copay_text(new), "worse" if worse else "better",
            f"You pay {new.copay_percent:g}% of every admissible claim yourself." if new.copay_percent else
            "No co-pay: the insurer pays the whole admissible amount.")

    if new.deductible != old.deductible:
        worse = new.deductible > old.deductible
        add("deductible", "Deductible", inr(old.deductible), inr(new.deductible), "worse" if worse else "better",
            f"You bear the first {inr(new.deductible)} of a claim. The premium is usually lower." if worse else
            "You bear less of each claim yourself.")

    for field, label, what in (("consumables_cover", "Consumables add-on", "List I items such as gloves and masks"),
                               ("room_rent_waiver", "Room rent waiver add-on", "the room-rent limit")):
        a, b = getattr(old, field), getattr(new, field)
        if a != b:
            add(field, label, "Yes" if a else "No", "Yes" if b else "No", "better" if b else "worse",
                f"Covers {what}." if b else f"No longer covers {what}." if field == "consumables_cover" else
                (f"Removes {what}." if b else f"Brings back {what}."), _ids("standard_lists", on=on) if field == "consumables_cover" else [])

    w_old, w_new = old.waiting, new.waiting
    for field, label in (("initial_days", "Initial waiting period"), ("pre_existing_months", "Pre-existing disease waiting"),
                         ("specific_disease_months", "Specific disease waiting"), ("maternity_months", "Maternity waiting")):
        a, b = getattr(w_old, field), getattr(w_new, field)
        if a == b:
            continue
        fmt = (lambda v: f"{v} days") if field == "initial_days" else _months
        longer = (b or 0) > (a or 0)
        text = ("Longer waiting. Time already served still counts: credits carry over on renewal, porting and migration."
                if longer else "Shorter waiting: cover for these conditions starts sooner.")
        ids = _ids("portability_credits", on=on) if longer else []
        if field == "pre_existing_months" and b:
            cap = rule_for("ped_max_waiting", on)
            if cap and cap.months and b > cap.months:
                text += f" IRDAI caps this at {cap.months} months for policies from {_fmt(cap.effective_from)}."
                ids.append(cap.id)
        add(f"waiting.{field}", label, fmt(a), fmt(b), "worse" if longer else "better", text, ids)

    added_diseases = sorted(set(w_new.specific_diseases) - set(w_old.specific_diseases))
    removed_diseases = sorted(set(w_old.specific_diseases) - set(w_new.specific_diseases))
    if added_diseases or removed_diseases:
        add("waiting.specific_diseases", "Conditions with a specific waiting period",
            ", ".join(w_old.specific_diseases) or "-", ", ".join(w_new.specific_diseases) or "-",
            "worse" if added_diseases else "better",
            (f"Added: {', '.join(added_diseases)}. " if added_diseases else "")
            + (f"Removed: {', '.join(removed_diseases)}." if removed_diseases else ""))

    added_ex = [e for e in new.exclusions if e not in old.exclusions]
    removed_ex = [e for e in old.exclusions if e not in new.exclusions]
    if added_ex or removed_ex:
        text = (f"New exclusions: {'; '.join(added_ex)}. " if added_ex else "") + (
            f"Removed: {'; '.join(removed_ex)}." if removed_ex else "")
        ids = []
        if added_ex and via == "renewal" and diff <= 0:
            text += (" At renewal the insurer may not underwrite you again unless you ask for a higher sum insured: "
                     "ask in writing why these were added.")
            ids = _ids("health_renewal", on=on)
        add("exclusions", "Exclusions", f"{len(old.exclusions)} listed", f"{len(new.exclusions)} listed",
            "worse" if added_ex else "better", text.strip(), ids)

    subs_old = {s.name.lower(): s for s in old.sub_limits}
    subs_new = {s.name.lower(): s for s in new.sub_limits}
    for key in sorted(set(subs_old) | set(subs_new)):
        a, b = subs_old.get(key), subs_new.get(key)
        if a == b:
            continue

        def sub_text(s):
            if s is None:
                return "No sub-limit"
            parts = ([inr(s.amount)] if s.amount else []) + ([f"{s.percent_of_si:g}% of SI"] if s.percent_of_si else [])
            return " or ".join(parts) or "Sub-limit"

        worse = b is not None and (a is None or (b.amount or float("inf")) < (a.amount or float("inf")))
        add(f"sub_limits.{key}", f"Sub-limit: {(b or a).name}", sub_text(a), sub_text(b), "worse" if worse else "better",
            "This treatment is capped lower than the sum insured." if worse else "This treatment is capped less, or not at all.")

    if new.cumulative_bonus_amount != old.cumulative_bonus_amount:
        add("cumulative_bonus_amount", "Cumulative bonus", inr(old.cumulative_bonus_amount),
            inr(new.cumulative_bonus_amount), "better" if new.cumulative_bonus_amount > old.cumulative_bonus_amount else "worse",
            "Bonus cover is added to the sum insured. Porting and migration keep it.", _ids("portability_credits", on=on))

    if new.policy_kind != old.policy_kind:
        add("policy_kind", "Policy type", old.policy_kind.replace("_", " "), new.policy_kind.replace("_", " "), "neutral",
            "A different kind of policy: top-ups pay only above their deductible.")
    return out


def layer_statuses(terms: PolicyTerms) -> list[LayerStatus]:
    w = terms.waiting
    out = []
    for layer in cover_layers(terms):
        s = layer.since
        out.append(LayerStatus(
            label=layer.label, amount=round(layer.amount, 2), since=s,
            initial_until=s + timedelta(days=w.initial_days) if s else None,
            specific_until=add_months(s, w.specific_disease_months) if s and w.specific_disease_months else None,
            ped_until=add_months(s, w.pre_existing_months) if s and w.pre_existing_months else None))
    return out


def _split_bill(sc: ChangeScenario) -> list[BillItem]:
    """The sample bill as lines the calculator can apply limits to: room rent, medicines and tests
    (never cut in proportion), and the rest as doctor, nursing and OT charges (cut if the room is over the limit)."""
    if not (sc.room_days and sc.room_rent_per_day) and not sc.medicines_and_tests:
        return [BillItem(description="Hospital bill (estimate)", amount=sc.bill_amount, category=BillCategory.other)]
    room = min(sc.bill_amount, sc.room_rent_per_day * sc.room_days)
    medicines = min(sc.medicines_and_tests, sc.bill_amount - room)
    rest = sc.bill_amount - room - medicines
    items = [BillItem(description="Room rent", amount=room, category=BillCategory.room_rent),
             BillItem(description="Medicines and tests", amount=medicines, category=BillCategory.pharmacy),
             BillItem(description="Doctor, nursing and OT charges", amount=rest, category=BillCategory.professional_fees)]
    return [i for i in items if i.amount > 0]


def _claim(inp: ChangeInput, admission: date) -> ClaimInput:
    sc = inp.scenario
    items = sc.items or _split_bill(sc)
    return ClaimInput(admission_date=admission, patient_age=sc.patient_age, diagnosis=sc.diagnosis,
                      is_accident=sc.is_accident, is_pre_existing=sc.is_pre_existing, condition_since=sc.condition_since,
                      room_days=sc.room_days, items=items)


def _not_insured(result: ClaimResult) -> ClaimResult:
    result.insurer_pays = 0.0
    result.payable_if_covered = 0.0
    result.you_pay = round(result.total_billed - result.hospital_discount, 2)
    result.blocked = True
    result.steps = []
    result.issues = [Issue(level="block", code="not_insured", message="This person is not on the policy before the change.")]
    return result


def simulate_change(inp: ChangeInput) -> ChangeResult:
    on, sc = inp.on, inp.scenario
    old = inp.terms
    new = apply_change(old, inp.new_terms, on)
    changes = compare_terms(old, new, on, inp.via)

    # Who the example claim is for: an existing member, or a person who joins on the change date.
    after_terms = new
    if sc.for_new_member:
        after_terms = new.model_copy(update={"first_inception_date": on, "si_increases": []})

    def pays(terms: PolicyTerms | None, admission: date) -> ClaimResult:
        if terms is None:
            return _not_insured(calculate_claim(old, _claim(inp, admission)))
        return calculate_claim(terms, _claim(inp, admission))

    before_terms = None if sc.for_new_member else old
    admission = sc.admission_date or add_months(on, 3)
    before, after = pays(before_terms, admission), pays(after_terms, admission)

    # Payouts over time: fixed points, plus the dates the new layer's waiting periods end.
    points: dict[date, str] = {}
    for months, label in ((1, "1 month after the change"), (6, "6 months after"), (12, "1 year after"),
                          (24, "2 years after"), (36, "3 years after"), (48, "4 years after")):
        points[add_months(on, months)] = label
    layers = layer_statuses(after_terms)
    newest = layers[-1] if (len(layers) > 1 or sc.for_new_member) else None
    if newest and (newest.since == on):
        for d, what in ((newest.specific_until, "specific-disease"), (newest.ped_until, "pre-existing disease")):
            if d:
                points.setdefault(d, f"When the {what} waiting on the new cover ends")
    timeline = []
    for d in sorted(points)[:8]:
        b, a = pays(before_terms, d), pays(after_terms, d)
        note = next((i.message for i in a.issues if i.code == "si_increase_waiting"), "")
        if a.blocked and not note:
            note = next((i.message for i in a.issues if i.level == "block"), "")
        timeline.append(PayoutPoint(admission_date=d, label=points[d], before=b.insurer_pays, after=a.insurer_pays,
                                    after_blocked=a.blocked, note=note))

    notes: list[Note] = []
    via = inp.via
    if via in ("port", "migration"):
        notes.append(Note(level="good", rule_ids=_ids("portability_credits", on=on), text=(
            "Credits move with you: waiting periods served, no-claim bonus and moratorium months, up to your old sum "
            "insured. Ask for porting, not a fresh policy, or every waiting period starts again.")))
    if via == "port":
        notes.append(Note(level="info", rule_ids=_ids("free_look", on=on), text=(
            "Apply before your renewal date. You get 30 days after receiving the new policy document to review it "
            "(free look) and cancel if the terms are not what you were told.")))
    if via == "renewal":
        notes.append(Note(level="info", rule_ids=_ids("health_renewal", "health_grace", on=on), text=(
            "Renewal cannot be refused because you claimed, and the insurer cannot underwrite you again unless you raise "
            "the sum insured. Renew by the due date or within the grace period to keep every credit.")))
    if via == "mid_term" and new.sum_insured > old.sum_insured:
        notes.append(Note(level="warn", text=(
            "Most insurers allow a higher sum insured only at renewal. Ask your insurer whether it can be done now.")))
    if sc.for_new_member:
        notes.append(Note(level="warn", text=(
            "A person added to the policy serves every waiting period from the day they join, even if the policy is old.")))
    if new.sum_insured > old.sum_insured and sc.is_pre_existing is not False and not sc.for_new_member:
        extra = new.sum_insured - old.sum_insured
        ped = layers[-1].ped_until if layers and layers[-1].since == on else None
        if ped:
            notes.append(Note(level="warn", rule_ids=_ids("si_enhancement", on=on), text=(
                f"Planning treatment for a condition you already have? The extra {inr(extra)} is usable for it only from "
                f"{_fmt(ped)}. Until then the claim can use {inr(old.sum_insured)} plus any bonus.")))

    better = sum(c.effect == "better" for c in changes)
    worse = sum(c.effect == "worse" for c in changes)
    what = sc.diagnosis or "the example illness"
    summary = (f"{len(changes)} term(s) change {VIA_LABEL[via]}: {better} in your favour, {worse} against you. "
               f"For {what} with a {inr(after.total_billed)} bill on {_fmt(admission)}, the insurer would pay "
               f"{inr(after.insurer_pays)} after the change, against {inr(before.insurer_pays)} without it.")
    if not changes:
        summary = "Nothing in the policy terms changes. " + summary.split(": ", 1)[1].split(". ", 1)[1]

    new.history.append(PolicyChangeRecord(on=on, via=via, summary=[f"{c.label}: {c.before} -> {c.after}" for c in changes]))
    return ChangeResult(summary=summary, new_terms=new, changes=changes, layers=layer_statuses(new), timeline=timeline,
                        before=before, after=after, notes=notes)
