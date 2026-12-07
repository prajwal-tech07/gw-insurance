"""Can I claim? Every condition a health claim must meet, checked one by one.

Each condition passes, fails, or needs checking, with the rule behind it. If a bill
estimate is given, the payout is worked out too (by the claim calculator).
"""

from datetime import date, timedelta

from app.engine.calculator import calculate_claim
from app.engine.cover import pre_existing_for, resolve_patient, usable_cover
from app.engine.renewal import grace_days
from app.engine.text import matching_terms, significant_words
from app.engine.waiting import check_waiting
from app.extraction.parsing import inr
from app.models import BillCategory, BillItem, ClaimInput, Condition, EligibilityInput, EligibilityResult
from app.rules import rule_for

INSTALMENTS = ("half_yearly", "quarterly", "monthly")


def _fmt(d: date) -> str:
    return d.strftime("%d %b %Y")


def _ids(group: str, on: date) -> list[str]:
    rule = rule_for(group, on)
    return [rule.id] if rule else []


def _policy_in_force(inp: EligibilityInput) -> Condition:
    t, on = inp.terms, inp.admission_date
    name = "Policy in force on the admission date"
    if t.first_inception_date and on < t.first_inception_date:
        return Condition(name=name, status="fail",
                         explanation=f"Your cover started on {_fmt(t.first_inception_date)}, after this admission.")
    if t.period_end is None:
        return Condition(name=name, status="check",
                         explanation="Add the policy period (start and end dates) to check that the policy is active.")
    if on <= t.period_end:
        return Condition(name=name, status="pass", explanation=f"The policy runs until {_fmt(t.period_end)}.")
    grace_until = t.period_end + timedelta(days=grace_days(t.premium_mode))
    ids = _ids("health_grace", on)
    if on <= grace_until:
        if t.premium_mode in INSTALMENTS:
            return Condition(name=name, status="pass", rule_ids=ids, explanation=(
                f"The policy ended on {_fmt(t.period_end)}, but you pay in instalments, so cover continues in the grace "
                f"period (until {_fmt(grace_until)})."))
        return Condition(name=name, status="check", rule_ids=ids, explanation=(
            f"The policy ended on {_fmt(t.period_end)}. Renewing by {_fmt(grace_until)} keeps all your credits, but "
            "treatment during the gap is not guaranteed to be covered. Renew before admission."))
    return Condition(name=name, status="fail", rule_ids=ids, explanation=(
        f"The policy ended on {_fmt(t.period_end)} and the grace period ended on {_fmt(grace_until)}. "
        "Unless it was renewed, there is no cover."))


def _hospital_stay(inp: EligibilityInput) -> Condition:
    name = "Hospital stay of at least 24 hours (or day care)"
    ids = _ids("hospitalisation_definition", inp.admission_date)
    if inp.is_day_care:
        return Condition(name=name, status="pass", rule_ids=ids, explanation=(
            "Day-care treatment does not need a 24-hour stay, if it is on your policy's day-care list."))
    if inp.stay_hours is None:
        return Condition(name=name, status="check", rule_ids=ids, explanation=(
            "A hospital claim needs at least 24 hours as an in-patient, unless the treatment is on the day-care list. "
            "Enter the expected stay."))
    if inp.stay_hours >= 24:
        return Condition(name=name, status="pass", rule_ids=ids, explanation=f"A {inp.stay_hours}-hour stay meets the rule.")
    return Condition(name=name, status="fail", rule_ids=ids, explanation=(
        f"A {inp.stay_hours}-hour stay is not 'hospitalisation' under the standard definition unless the treatment is "
        "on the day-care list, or your policy covers out-patient care. Consumer courts have overturned some "
        "rejections where admission was medically necessary: keep the doctor's note."))


def check_eligibility(inp: EligibilityInput) -> EligibilityResult:
    on = inp.admission_date
    conditions = [_policy_in_force(inp)]
    t, member, ped_any, since, age = resolve_patient(inp.terms, on, inp.member, inp.diagnosis, inp.is_pre_existing,
                                                     inp.condition_since, inp.patient_age)
    if inp.member:
        if member is None:
            conditions.append(Condition(name="Patient is covered by the policy", status="fail", explanation=(
                f"{inp.member} is not listed as a member of this policy. Add them by endorsement first.")))
        else:
            joined = member.since and inp.terms.first_inception_date and member.since > inp.terms.first_inception_date
            conditions.append(Condition(
                name="Patient is covered by the policy", status="fail" if member.since and on < member.since else "pass",
                explanation=(f"{member.name} joined on {_fmt(member.since)}; every waiting period counts from that day."
                             if joined else f"{member.name} has been covered since the policy began.")))
    ped = pre_existing_for(t.first_inception_date, ped_any, since)

    if t.sum_insured <= 0:
        conditions.append(Condition(name="Sum insured", status="fail",
                                    explanation="The sum insured is missing. Add it to the policy terms."))

    statuses = check_waiting(t, on, inp.diagnosis, inp.is_accident, ped)
    for s in statuses:
        if s.name.startswith("Moratorium"):
            if s.status == "ok":
                conditions.append(Condition(name=s.name, status="pass", explanation=s.explanation, rule_ids=s.rule_ids))
            elif ped is not False:
                conditions.append(Condition(name=s.name, status="check", rule_ids=s.rule_ids, explanation=(
                    s.explanation + " Make sure every illness you had before the policy was declared in the proposal form.")))
            continue
        status = {"ok": "pass", "not_applicable": "pass", "blocked": "fail", "unknown": "check"}[s.status]
        conditions.append(Condition(name=f"{s.name} ({s.period})", status=status, explanation=s.explanation,
                                    rule_ids=s.rule_ids))

    usable, cover_issues = usable_cover(t, on, inp.diagnosis, inp.is_accident, ped_any, since)
    if t.si_increases:
        waiting = [i for i in cover_issues if i.code in ("si_increase_waiting", "si_increase_unsure")]
        conditions.append(Condition(
            name="Cover added later (sum insured increases)", status="check" if waiting else "pass",
            rule_ids=_ids("si_enhancement", on),
            explanation=" ".join(i.message for i in cover_issues) if cover_issues else
            "All of your sum insured can be used for this claim: the waiting periods on later increases are over."))

    conditions.append(_hospital_stay(inp))

    if inp.diagnosis:
        hits = [e for e in t.exclusions if (w := significant_words(e)) and matching_terms(inp.diagnosis, w)]
        conditions.append(Condition(
            name="Not a policy exclusion", status="check" if hits else "pass",
            explanation=(f"The diagnosis may fall under the exclusion '{hits[0]}'. Read that clause; a rejection must "
                         "quote it." if hits else "The diagnosis does not match any exclusion saved for this policy.")))
    else:
        conditions.append(Condition(name="Not a policy exclusion", status="check",
                                    explanation="Enter the diagnosis to check it against the policy's exclusions."))

    cover_left = max(0.0, usable + t.cumulative_bonus_amount - inp.si_already_used)
    if t.sum_insured > 0:
        conditions.append(Condition(
            name="Cover left this year", status="pass" if cover_left > 0 else "fail",
            explanation=(f"{inr(cover_left)} can be used for this claim." if cover_left > 0 else
                         "No cover is left this policy year for this claim.")))

    payout = None
    if inp.estimated_bill:
        claim = ClaimInput(admission_date=on, patient_age=age, diagnosis=inp.diagnosis, member=inp.member,
                           is_accident=inp.is_accident, is_pre_existing=ped_any, condition_since=since, room_days=0,
                           si_already_used=inp.si_already_used,
                           items=[BillItem(description="Hospital bill (estimate)", amount=inp.estimated_bill,
                                           category=BillCategory.other)])
        payout = calculate_claim(inp.terms, claim)

    states = {c.status for c in conditions}
    if "fail" in states:
        verdict = "not_eligible"
        failed = [c.name for c in conditions if c.status == "fail"]
        headline = f"This claim is not payable as things stand: {', '.join(failed).lower()}."
    elif "check" in states:
        verdict = "check"
        headline = "This claim can be made, but check the points marked below first."
    else:
        verdict = "eligible"
        headline = "This claim meets every condition checked."
    if payout and verdict != "not_eligible":
        headline += f" Estimated payout: {inr(payout.insurer_pays)}; you pay {inr(payout.you_pay)}."
    return EligibilityResult(verdict=verdict, headline=headline, conditions=conditions, cover_usable=round(cover_left, 2),
                             payout=payout)
